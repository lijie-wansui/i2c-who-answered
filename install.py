"""Install just this skill in a chosen skill root. No network or global settings."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "skills/i2c-who-answered"


def files(root: Path):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}


def install(parent: Path):
    target = parent.expanduser().resolve() / SOURCE.name
    if SOURCE.resolve() in target.parents or target.is_symlink():
        raise ValueError("请使用独立的 skills 目录")
    if target.exists():
        if files(target) == files(SOURCE):
            return target
        raise FileExistsError(f"{target} 已存在不同版本。请先备份或换一个 --dest 目录。")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".install-") as scratch:
        staged = Path(scratch) / SOURCE.name
        shutil.copytree(SOURCE, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if files(staged) != files(SOURCE):
            raise OSError("复制后文件校验未通过")
        subprocess.run([sys.executable, "-B", str(staged / "scripts/who.py"), "--version"], check=True)
        staged.rename(target)
    return target


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = argparse.ArgumentParser(description=__doc__)
    default = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills"
    args.add_argument("--dest", type=Path, default=default, help="技能父目录，默认使用当前用户的 Codex skills")
    try:
        print("Skill:", install(args.parse_args().dest))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        args.error(str(error))
