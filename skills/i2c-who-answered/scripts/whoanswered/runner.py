"""Compile trusted, single-file acquisition C and replay synchronous HAL calls.

Only the caller knows the board. The native program pauses at each HAL call
until the supplied exchange function computes a response from the current
bus state. A fresh process gives each sequence its own C static variables.

Time and I/O limits catch mistakes. Running native code is *not* sandboxing.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_HAL = Path(__file__).resolve().parents[2] / "assets" / "hal"
_READS = {"rx", "mem_read"}
_EXE = "replay.exe" if os.name == "nt" else "replay"
Exchange = Callable[[dict], dict]


class RunnerError(RuntimeError):
    """Build, replay or HAL transport failure, distinct from HAL_ERROR."""


@contextmanager
def _child(args: list[str], work: Path, timeout: float, phase: str):
    # No inherited secrets or package-specific compiler switches are needed.
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "PATHEXT",
                                      "COMSPEC", "SystemDrive") if k in os.environ}
    env.update(TEMP=str(work), TMP=str(work), TMPDIR=str(work), LC_ALL="C")
    try:
        child = subprocess.Popen(
            args, cwd=work, env=env, shell=False, stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise RunnerError(f"{phase} launch failed: {exc}") from exc

    # Blocking pipe reads cannot be polled with select() on Windows.
    expired = threading.Event()

    def terminate():
        if child.poll() is None:
            expired.set()
            child.kill()

    timer = threading.Timer(timeout, terminate)
    with child:
        timer.start()
        try:
            yield child
            code = child.wait()
            if code:
                raise RunnerError(f"{phase} exited with code {code}")
        except OSError as exc:
            raise RunnerError(f"{phase} I/O failed: {exc}") from exc
        finally:
            timer.cancel()
            timer.join()
            if child.poll() is None:
                child.kill()
            if expired.is_set():
                raise RunnerError(f"{phase} timeout after {timeout:g}s")


def _event(fields: list[str], step: int, name: str) -> dict:
    try:
        _, pos, op, address, reg, width, size, file, line, func, hexdata = fields
        width, size = int(width), int(size)
        data = list(bytes.fromhex(hexdata))
        if (int(pos) != step or file != "candidate.c" or int(line) < 1
                or op not in ("tx", "rx", "mem_read", "mem_write")
                or not 1 <= size <= 256 or not 0 <= int(address) <= 65535
                or width not in ((1, 2) if op.startswith("mem_") else (0,))
                or len(data) != (0 if op in _READS else size)):
            raise ValueError
        return {
            "step": step, "op": op, "address": int(address),
            "reg": int(reg) if width else None, "reg_size": width,
            "size": size, "data": data, "file": name, "line": int(line), "func": func,
        }
    except ValueError as exc:
        raise RunnerError("Invalid HAL event or source location") from exc


def _reply(event: dict, exchange: Exchange) -> bytes:
    reading, size = event["op"] in _READS, event["size"]
    try:
        response = exchange(event)
    except Exception as exc:
        raise RunnerError(f"HAL callback failed at {event['file']}:{event['line']}: {exc}") from exc
    if not isinstance(response, dict):
        raise RunnerError("HAL reply must be a dict")
    status, data = response.get("status"), response.get("data", [])
    if type(status) is not int or status not in range(4):
        raise RunnerError("HAL status must be an integer from 0 to 3")
    expected = size if reading and status == 0 else 0
    if (not isinstance(data, (list, tuple, bytes, bytearray)) or len(data) != expected
            or any(type(b) is not int or not 0 <= b <= 255 for b in data)):
        raise RunnerError(f"HAL reply expected {expected} bytes for {event['op']}")
    return (" ".join(map(str, [status, *data])) + "\n").encode("ascii")


@dataclass(frozen=True)
class _Firmware:
    work: Path
    name: str
    timeout: float

    def run(self, sequence: list[int], exchange: Exchange) -> list[dict]:
        """Launch one fresh process, preserving firmware state within sequence."""
        if (not isinstance(sequence, (list, tuple)) or not 1 <= len(sequence) <= 256
                or any(type(side) is not int or side not in (0, 1) for side in sequence)):
            raise RunnerError("Expected a sequence of 1 to 256 integer sides, each 0 or 1")
        if not callable(exchange):
            raise RunnerError("A HAL exchange callback is required")
        sides = "".join(map(str, sequence))
        results = []
        count = 0
        with _child([str(self.work / _EXE), sides], self.work, self.timeout, "C replay") as p:
            while line := p.stderr.readline(2049):
                if len(line) > 2048:
                    raise RunnerError("C replay output line exceeds 2048 bytes")
                fields = line.decode("ascii", "replace").rstrip("\r\n").split("\t")
                step = len(results)
                if step >= len(sides):
                    raise RunnerError("Unexpected output after final result")
                if fields[0] == "HAL":
                    count += 1
                    if count > 4096:
                        raise RunnerError("C replay exceeded 4096 HAL operations")
                    event = _event(fields, step, self.name)
                    p.stdin.write(_reply(event, exchange))
                    p.stdin.flush()
                elif fields[0] == "DONE":
                    try:
                        pos, status, raw = map(int, fields[1:])
                        if pos != step or status not in range(4) or not -32768 <= raw <= 32767:
                            raise ValueError
                    except ValueError as exc:
                        raise RunnerError("Invalid acquisition result") from exc
                    results.append({"status": status, "raw": raw})
                else:
                    raise RunnerError(f"C replay: {' '.join(fields)[:240]}")
        if len(results) != len(sides):
            raise RunnerError("Firmware exited before completing the sequence")
        return results


@contextmanager
def compiled(source: Path, entry: str, *, cc="gcc", timeout=5.0) -> Iterator[_Firmware]:
    """Stage a single .c file, compile once and remove all build files on exit."""
    if not isinstance(entry, str) or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,127}", entry):
        raise RunnerError("Entry must be a C identifier")
    if (type(timeout) not in (float, int) or not 0 < timeout <= 300
            or not math.isfinite(timeout)):
        raise RunnerError("Timeout must be in (0, 300] seconds")
    compiler = shutil.which(cc)
    if not compiler or (os.name == "nt" and Path(compiler).suffix.lower() != ".exe"):
        raise RunnerError(f"Host C compiler not found: {cc}")
    source = Path(source)
    try:
        if not source.is_file() or source.suffix.lower() != ".c":
            raise RunnerError("A single .c source file is required")
        if source.stat().st_size > 2 * 1024 * 1024:
            raise RunnerError("C source exceeds 2 MiB")
        with tempfile.TemporaryDirectory(prefix="wa-") as folder:
            work = Path(folder).resolve()
            shutil.copyfile(source, work / "candidate.c")
            for asset in ("replay.c", "stm32f1xx_hal.h"):
                shutil.copyfile(_HAL / asset, work / asset)
            cmd = [str(Path(compiler).resolve()), "-std=c11", "-Wall", "-Wextra",
                   "-Werror=implicit-function-declaration", "-Werror=incompatible-pointer-types",
                   "-DWA_ENTRY=" + entry, "replay.c", "-o", _EXE]
            with _child(cmd, work, timeout, "C build") as p:
                diagnostics = p.stderr.read(16385)
                if len(diagnostics) > 16384:
                    raise RunnerError("Compiler diagnostic output exceeds 16 KiB")
                if p.wait():
                    detail = diagnostics.decode("utf-8", "replace").replace("candidate.c", source.name)
                    raise RunnerError(f"C build failed:\n{detail.strip()}")
            yield _Firmware(work, source.name, timeout)
    except OSError as exc:
        raise RunnerError(f"C staging failed: {exc}") from exc


def run(source: Path, entry: str, sequence: list[int], exchange: Exchange,
        *, cc="gcc", timeout=5.0) -> list[dict]:
    """Convenience form for a single replay. Use compiled() for a test matrix."""
    with compiled(source, entry, cc=cc, timeout=timeout) as firmware:
        return firmware.run(sequence, exchange)
