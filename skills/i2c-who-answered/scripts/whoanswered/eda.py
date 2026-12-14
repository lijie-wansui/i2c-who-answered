"""Extract a JLCEDA netlist from a disposable copy of a folder project.

The CLI is launched without a shell. No existing editor session is attached,
no run-mode changes are made, and the input folder is never opened for editing.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from .topology import load_netlist


class EdaError(RuntimeError):
    pass


def locate(explicit=None) -> str:
    options = [explicit or os.environ.get("LCEDA_CLI")] if explicit or os.environ.get("LCEDA_CLI") else [
        "lceda-pro", "easyeda-pro",
    ]
    if os.name == "nt" and not explicit and not os.environ.get("LCEDA_CLI"):
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall") as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, i)) as app:
                                name = winreg.QueryValueEx(app, "DisplayName")[0]
                                if "嘉立创EDA" in name or "EasyEDA" in name:
                                    folder = winreg.QueryValueEx(app, "InstallLocation")[0]
                                    options.extend([str(Path(folder) / exe) for exe in
                                                    ("lceda-pro.exe", "easyeda-pro.exe")])
                        except OSError:
                            continue
            except OSError:
                continue
    for candidate in options:
        path = shutil.which(candidate)
        if path:
            return str(Path(path).resolve())
    raise EdaError("未找到嘉立创 EDA 专业版，请设置 LCEDA_CLI 或指定 --cli 可执行文件路径")


def _call(exe: str, *args: str, timeout=80):
    try:
        proc = subprocess.run([exe, *args], capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EdaError(f"嘉立创 CLI {args[0]} 无法启动或超时") from exc
    try:
        envelope = json.loads(proc.stdout)
    except (ValueError, UnicodeError) as exc:
        raise EdaError(f"CLI {args[0]} 没有返回 JSON，请检查桌面客户端版本和启动状态") from exc
    if proc.returncode or not envelope.get("ok"):
        error = envelope.get("error", {})
        raise EdaError(f"CLI {args[0]} 失败 ({error.get('code')}): {error.get('message')}")
    return envelope.get("value")


def _snapshot(project: Path, dest: Path) -> Path:
    if not project.is_file() or project.suffix.lower() != ".eprj3" or project.is_symlink():
        raise EdaError("请选择工程目录内的 .eprj3 索引文件")
    root = project.parent.resolve()
    if not (root / "sch").is_dir():
        raise EdaError("索引旁没有 sch 文件夹，请保留完整的嘉立创工程目录")
    paths = [project]
    for name in ("sch", "pcb", "panel"):
        tree = root / name
        if tree.is_symlink():
            raise EdaError("不跟随工程目录链接")
        for item in tree.rglob("*"):
            if item.is_symlink() or not item.resolve().is_relative_to(root):
                raise EdaError("工程含外部链接，请先另存为独立工程")
            if item.is_file() and item.suffix.lower() in {".esch2", ".ecfg", ".evar", ".epcb2", ".epan2"}:
                paths.append(item)
    if not any(p.suffix.lower() == ".esch2" for p in paths):
        raise EdaError("工程目录内没有 .esch2 原理图图页")
    for item in paths:
        target = dest / item.resolve().relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(item, target)
    return dest / project.name


# A ready project can briefly have no page array during the async tree refresh.
# Never assume an empty response means an empty board. Fail closed on ambiguity.
_EXPORT = """
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project || !await eda.dmt_Project.waitForReady(project.uuid, 8000))
    return {retry:true};
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (!pages || !pages.length) return {retry:true};
const all = new Set(pages.map(p=>p.parentSchematicUuid));
if (all.size !== 1) throw Error('Expected exactly one schematic. Export the desired .enet manually.');
const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab)) throw Error('Page not ready');
const stable = await eda.sch_Document.waitForAllDocsConsistent();
if (!stable || !stable.ok || stable.timeout) throw Error('Canvas is not consistent');
const file = await eda.sch_ManufactureData.getNetlistFile('who-answered','JLCEDA');
if (!file || !file.size) throw Error('Netlist unavailable');
return {text:await file.text(),pages:pages.length};
"""


@contextmanager
def _session(exe: str, project: Path):
    response = _call(exe, "open", "--headless", "--path", str(project))
    sid = response.get("sessionId")
    if not sid or not response.get("headless") or Path(response.get("path", "")).resolve() != project.resolve():
        raise EdaError("未获得预期临时工程的无头会话，停止读取")
    try:
        yield str(sid)
    finally:
        _call(exe, "session", "close", "--session", str(sid), "--destroy")


def export(project: Path, cli=None) -> tuple[bytes, dict]:
    exe = locate(cli)
    doctor = _call(exe, "doctor")
    if not doctor.get("connected") or not doctor.get("versionMatch"):
        raise EdaError("请先打开同版本嘉立创 EDA 专业版客户端，再执行导出。可用 doctor 检查连接。")
    mode = _call(exe, "mode", "query").get("mode")
    if mode not in ("HALF_OFFLINE", "OFFLINE"):
        raise EdaError("本地工程需要半离线或离线客户端。当前模式未改变。")
    with tempfile.TemporaryDirectory(prefix="who-eda-", ignore_cleanup_errors=True) as tmp:
        index = _snapshot(project, Path(tmp))
        with _session(exe, index) as sid:
            for attempt in range(8):
                result = _call(exe, "invoke", "--session", sid, "--code", _EXPORT)
                if not result.get("retry"):
                    break
                time.sleep(0.35 * (attempt + 1))
            else:
                raise EdaError("原理图树未准备好")
            raw = result["text"].encode("utf-8")
            doc = load_netlist(raw)
            if not doc["components"]:
                raise EdaError("导出网表为空")
            return raw, {"version": doctor["bridgeVersion"], "mode": mode,
                         "pages": result["pages"], "components": len(doc["components"])}
