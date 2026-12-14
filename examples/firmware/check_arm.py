"""Optional target check. Compile against an installed STM32CubeF1, without host stubs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree as ET


HERE = Path(__file__).resolve().parent
SAMPLES = ("acquire.c", "correct.c", "both.c", "off.c")
INCLUDES = (
    "Projects/STM32F103RB-Nucleo/Templates/Inc",
    "Drivers/STM32F1xx_HAL_Driver/Inc",
    "Drivers/CMSIS/Device/ST/STM32F1xx/Include",
    "Drivers/CMSIS/Include",
)


def find_cube(root: Path | None) -> Path:
    if root is not None:
        found = root.expanduser().resolve()
    else:
        repository = Path.home() / "STM32Cube" / "Repository"
        versions = [p for p in repository.glob("STM32Cube_FW_F1_V*")
                    if all(n.isdigit() for n in p.name.split("_V")[-1].split("."))]
        if not versions:
            raise ValueError("Pass --cube PATH to an installed STM32Cube_FW_F1_Vx.y.z directory")
        found = max(versions, key=lambda p: tuple(map(int, p.name.split("_V")[-1].split("."))))
    for inc in INCLUDES:
        if not (found / inc).is_dir():
            raise ValueError(f"Incomplete STM32CubeF1, missing {inc}")
    return found


def check(cube: Path, sources: list[Path]) -> dict:
    desc = ET.parse(cube / "package.xml").find("PackDescription")
    if desc is None:
        raise ValueError("Expected STM32CubeF1 package metadata")
    gcc, nm = "arm-none-eabi-gcc", "arm-none-eabi-nm"
    flags = ["-std=c11", "-mcpu=cortex-m3", "-mthumb", "-DUSE_HAL_DRIVER",
             "-DSTM32F103xB", "-O2", "-Wall", "-Wextra", "-Werror"]
    checks = []
    with tempfile.TemporaryDirectory(prefix="wa-arm-") as work:
        env = dict(os.environ, TMPDIR=work, TEMP=work, TMP=work, LC_ALL="C")

        def output(*command: str) -> str:
            proc = subprocess.run(command, cwd=work, env=env, capture_output=True,
                                  encoding="utf-8", errors="replace", timeout=30)
            if proc.returncode:
                raise ValueError(f"{command[0]} failed\n{proc.stderr[:4096]}")
            return proc.stdout

        version = output(gcc, "--version").splitlines()[0]
        for source in sources:
            if source.suffix.lower() != ".c" or not source.is_file():
                raise ValueError(f"Expected a C source file: {source}")
            data = source.read_bytes()
            # A local mock header next to the input must never mask the SDK.
            Path(work, "sample.c").write_bytes(data)
            output(gcc, *flags, *("-I" + str(cube / p) for p in INCLUDES),
                   "-MMD", "-MF", "deps.d", "-c", "sample.c", "-o", "sample.o")
            deps = Path(work, "deps.d").read_bytes()
            if any(h not in deps for h in (b"stm32f1xx_hal_i2c.h", b"stm32f103xb.h")):
                raise ValueError(f"{source.name} did not include F103xB and HAL I2C headers")
            refs = sorted(line.split()[-1] for line in output(nm, "-u", "sample.o").splitlines()
                          if line.strip())
            if "hi2c1" not in refs or not any(r.startswith("HAL_I2C_") for r in refs):
                raise ValueError(f"{source.name} has no live references to hi2c1 and HAL I2C")
            checks.append({"file": source.name, "sha256": hashlib.sha256(data).hexdigest(),
                           "undefined_symbols": refs})
    return {"target": "STM32F103xB", "stage": "compile only", "compiler": version,
            "cube": desc.get("Patch") or desc.get("Release"), "flags": flags, "files": checks}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cube", type=Path, help="STM32CubeF1 SDK root with package.xml")
    parser.add_argument("--source", type=Path, action="append", help="A trusted .c file (repeatable)")
    args = parser.parse_args()
    try:
        result = check(find_cube(args.cube), args.source or [HERE / p for p in SAMPLES])
    except (OSError, ET.ParseError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
