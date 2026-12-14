#!/usr/bin/env python3
"""Command line entry point for the i2c-who-answered Agent Skill."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from whoanswered import __version__, audit, eda
from whoanswered.bus import exhaustive
from whoanswered.decisions import Clarify, Plan, Rejected
from whoanswered.model import Codex, Mailbox, ModelError, Pending, digest, write_json
from whoanswered.runner import RunnerError
from whoanswered.topology import extract, load_netlist


def parse_args(argv):
    parser = argparse.ArgumentParser(description="谁在应答？追踪嘉立创网表与 STM32 HAL 访问路径。")
    parser.add_argument("--version", action="version", version=__version__)
    cmds = parser.add_subparsers(dest="command", required=True)
    for name, description in [
        ("export", "在临时副本导出 .eprj3 原理图网表"),
        ("inspect", "只读检查总线拓扑，不运行 C 或模型"),
        ("check", "在本机编译并执行可信 C 代码，按指定映射校验"),
        ("agent", "请模型读代码、设计测试并诊断，按需在副本验证修复"),
    ]:
        cmd = cmds.add_parser(name, help=description, description=description)
        src = cmd.add_mutually_exclusive_group(required=True)
        src.add_argument("--project", type=Path, help="已保存的 .eprj3 索引")
        if name != "export":
            src.add_argument("--netlist", type=Path, help="JLCEDA JSON 网表 .enet")
        cmd.add_argument("--cli", help="嘉立创 EDA 专业版可执行文件")
        if name == "export":
            cmd.add_argument("--dest", required=True, type=Path, help="新网表的 .enet 路径")
        if name in ("inspect", "export"):
            continue
        cmd.add_argument("--source", type=Path, required=True, help="可信的单文件采集 C 代码，将在主机编译运行")
        cmd.add_argument("--cc", default="gcc", help="主机 C 编译器，默认 gcc")
        cmd.add_argument("--out", type=Path, default=Path("out/run"), help="输出目录，已存在时自动加序号")
        if name == "check":
            cmd.add_argument("--entry", required=True, help="实际 C 入口函数名")
            cmd.add_argument("--targets", nargs=2, required=True, metavar=("LEFT", "RIGHT"), help="左右位号")
            cmd.add_argument("--candidate", type=Path, help="另外编译验证可信的人工修复副本")
            cmd.add_argument("--depth", type=int, choices=range(1, 7), help="穷举从 1 到该长度的左右序列")
            cmd.add_argument("--raw", nargs=2, type=int, metavar=("LEFT", "RIGHT"),
                             help="左右模拟温度，单位 1/16 ℃，范围 -2048 至 2047")
        else:
            cmd.add_argument("--intent", required=True, help="明确的测点约定和症状")
            cmd.add_argument("--repair", action="store_true", help="若有异常，提议并编译运行小范围表达式补丁副本")
            provider = cmd.add_mutually_exclusive_group()
            provider.add_argument("--mailbox", type=Path, help="使用文件交换代替 Codex CLI")
            provider.add_argument("--model", help="指定 Codex 模型，默认由 CLI 选择")
    return parser.parse_args(argv)


def new_folder(path: Path) -> Path:
    # Reserve even empty output names atomically for concurrent runs.
    if not path.name or path.name == "..":
        raise ValueError("请为输出选择独立的新目录名")
    for index in range(1000):
        dest = path if not index else path.with_name(f"{path.name}-{index}")
        try:
            dest.mkdir(parents=True)
        except FileExistsError:
            continue
        return dest
    raise ValueError("输出目录同名文件过多，请指定新目录")


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def operate(args):
    meta = None
    if args.project:
        payload, meta = eda.export(args.project, args.cli)
        if args.command == "export":
            if args.dest.suffix.lower() != ".enet":
                raise ValueError("--dest 应指定未使用的 .enet 路径")
            args.dest.parent.mkdir(parents=True, exist_ok=True)
            with args.dest.open("xb") as f:
                f.write(payload)
            emit({**meta, "netlist": str(args.dest), "sha256": digest(payload)})
            return 0
    else:
        if args.netlist.stat().st_size > 64 * 1024 * 1024:
            raise ValueError("网表上限 64 MiB")
        payload = args.netlist.read_bytes()
    if args.command == "inspect":
        emit({"topology": extract(load_netlist(payload)), "sha256": digest(payload), "eda": meta})
        return 0
    out = new_folder(args.out)
    if args.project:
        netlist = out / "project.enet"
        netlist.write_bytes(payload)
    else:
        netlist = args.netlist
    report = audit.input_snapshot(netlist, args.source, getattr(args, "intent", ""))
    if args.project:
        report.update(board=args.project.stem, eda=meta)
    host = None
    if args.command == "check":
        if args.raw is not None:
            if any(not -2048 <= v <= 2047 for v in args.raw):
                raise ValueError("--raw 需为两个 -2048 至 2047 的有符号整数")
            report["stimulus_raw"] = args.raw
        plan = Plan(args.entry, args.targets, exhaustive(args.depth) if args.depth else audit.DEFAULT_TESTS,
                    "指定测点与入口，使用确定性测试")
        audit.baseline(report, plan, args.cc)
        if args.candidate:
            try:
                audit.verify(report, args.candidate.read_text(encoding="utf-8-sig"), plan, args.cc)
            except (OSError, ValueError, RunnerError) as exc:
                detail = str(exc).replace(report["source"] + ":", args.candidate.name + ":")
                report["error"] = f"候选 {args.candidate.name} 未能完成验证。{detail}"
                write_json(out / "decision.json", {"type": type(exc).__name__, "reason": report["error"]})
                audit.save(report, out)
                raise ValueError(f"{report['error']}\n原始回放已保留在 {out / 'report.html'}") from exc
    else:
        host = Mailbox(args.mailbox) if args.mailbox else Codex(args.model)
        try:
            audit.agent(report, host, args.repair, args.cc)
        except (Pending, Clarify, Rejected, ModelError, RunnerError) as exc:
            if host.history:
                write_json(out / "model.json", host.history)
            if "cases" in report["before"] and not isinstance(exc, Pending):
                report["error"] = str(exc)
                audit.save(report, out)
            elif "cases" in report["before"]:
                write_json(out / "awaiting-repair.json", audit.summary(report))
            write_json(out / "decision.json", {"type": type(exc).__name__, "reason": str(exc)})
            print(f"本轮记录 {out}", file=sys.stderr)
            raise
    audit.save(report, out, host.history if host else None)
    result = audit.summary(report)
    result["report"] = str((out / "report.html").resolve())
    if report["verified"]:
        result["verified_copy"] = str((out / "verified" / report["source"]).resolve())
        result["patch"] = str((out / "verified/repair.diff").resolve())
    emit(result)
    return 0 if result["verdict"] in {"PASS", "VERIFIED"} else 1


def main(argv=None):
    try:
        return operate(parse_args(argv))
    except (Pending, Clarify) as exc:
        print(f"{type(exc).__name__} · {exc}", file=sys.stderr)
        return 3
    except (OSError, ValueError, ModelError, RunnerError, eda.EdaError) as exc:
        print(f"{type(exc).__name__} · {exc}", file=sys.stderr)
        return 2


def utf8_console():
    """Keep piped paths, diagnostics and JSON readable on legacy Windows code pages."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


if __name__ == "__main__":
    utf8_console()
    raise SystemExit(main())
