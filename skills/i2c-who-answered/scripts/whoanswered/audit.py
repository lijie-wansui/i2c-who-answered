"""Orchestrate an immutable input snapshot, native replays and a copy-only repair."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import tempfile

from .bus import Conditions, exhaustive, replay
from .decisions import Plan, Rejected, check_edit, check_plan, unified
from .model import digest, write_json
from .runner import compiled
from .topology import extract, load_netlist

DEFAULT_TESTS = [[0, 1], [0], [1], [1, 0], [0, 0, 1, 1], [1, 1, 0, 0]]


def input_snapshot(netlist: Path, source: Path, intent: str) -> dict:
    if source.suffix.lower() != ".c" or not source.is_file():
        raise ValueError("请选择单个 .c 文件")
    if source.stat().st_size > 2 * 1024 * 1024 or netlist.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("单个 C 文件上限 2 MiB，网表上限 64 MiB")
    raw = netlist.read_bytes()
    program = source.read_bytes()
    code = program.decode("utf-8-sig").replace("\r\n", "\n")
    if "\x00" in code:
        raise ValueError("C 文本不应包含空字节")
    return {
        "schema": 1, "title": "谁在应答？", "board": netlist.stem,
        "netlist_sha256": digest(raw), "source": source.name, "source_sha256": digest(program),
        "intent": intent, "topology": extract(load_netlist(raw)), "model": "",
        "before": {"code": code}, "after": None, "verified": False, "patch": "",
        "verification": None, "analysis": "", "stimulus_raw": list(Conditions().raw),
    }


def record_case(fw, report, plan):
    return replay(fw, report["topology"], plan.targets, plan.sequences,
                  Conditions(raw=tuple(report["stimulus_raw"])))


def failures(cases):
    return [case for case in cases if case["verdict"] != "PASS"]


def _additional_checks(fw, top, targets) -> dict:
    """Probe previously unseen orders, equal readings, signed raw and cache recovery."""
    cases = replay(fw, top, targets, exhaustive(4))
    checks = [{"test": c["name"], "verdict": c["verdict"]} for c in cases]
    for title, raw in [("同温异源", (352, 352)), ("带符号温度", (-1, -400))]:
        c = replay(fw, top, targets, [[0, 1, 0]], Conditions(raw=raw))[0]
        checks.append({"test": title, "verdict": c["verdict"]})
    # The fixture contract is fail-fast on a NACK and retry on the next call.
    # A switch status read before the failed write is legal. A sample read
    # *after* that failure could silently consume data from the old channel.
    def recovery(title, conditions, injection):
        case = replay(fw, top, targets, [[0, 1, 1]], conditions)[0]
        start, failed, retry = case["results"]
        events = [e for e in case["events"] if e["step"] == 1]
        pos = next((i for i, e in enumerate(events) if e["verdict"] == "NO_ACK"
                    and e.get("injected") == injection), None)
        recovered = (pos is not None and start["verdict"] == retry["verdict"] == "PASS"
                     and failed["verdict"] == "NO_ACK" and failed["status"] != 0
                     and not any(e["op"] in ("mem_read", "rx")
                                 and (e["address"] >> 1) != top["mux"]["address"]
                                 for e in events[pos + 1:]))
        checks.append({"test": title, "verdict": "PASS" if recovered else "RECOVERY_FAILED"})
        return case

    fault = recovery("选通 NACK 后重试", Conditions(fail_select_step=1), "select")
    read_fault = recovery("读温度 NACK 后重试", Conditions(fail_read_step=1), "read")
    return {
        "mode": "长度 1–4 全部顺序 · 同温 · 负温 · 选通与读取失败恢复",
        "passed": sum(t["verdict"] == "PASS" for t in checks), "total": len(checks),
        "checks": checks, "fault_injection": fault, "read_fault": read_fault,
    }


def _stage(path: Path, code: str):
    path.write_bytes(code.encode("utf-8"))


def baseline(report: dict, plan: Plan, cc: str = "gcc") -> None:
    report.update(entry=plan.entry, targets=plan.targets, plan_reason=plan.reason)
    with tempfile.TemporaryDirectory(prefix="who-input-") as folder:
        fixture = Path(folder) / report["source"]
        _stage(fixture, report["before"]["code"])
        with compiled(fixture, plan.entry, cc=cc) as fw:
            report["before"]["cases"] = record_case(fw, report, plan)


def verify(report: dict, candidate: str, plan: Plan, cc: str = "gcc") -> None:
    """A candidate must pass every frozen original test AND the independent suite."""
    original = report["before"]["code"]
    if original == candidate:
        raise Rejected("候选与原文件相同，未修复")
    report["patch"] = unified(original, candidate, report["source"])
    with tempfile.TemporaryDirectory(prefix="who-candidate-") as folder:
        fixture = Path(folder) / report["source"]
        _stage(fixture, candidate)
        with compiled(fixture, plan.entry, cc=cc) as fw:
            after = record_case(fw, report, plan)
            checks = _additional_checks(fw, report["topology"], plan.targets)
    report["after"] = {"code": candidate, "cases": after, "source_sha256": digest(candidate.encode())}
    report["verification"] = checks
    report["verified"] = (bool(failures(report["before"]["cases"])) and not failures(after)
                          and checks["passed"] == checks["total"])


def first_difference(case: dict) -> dict | None:
    step = case["first_step"]
    if step is None:
        return None
    events = [e for e in case["events"] if e["step"] == step and e["verdict"] != "PASS"]
    return events[0] if events else dict(step=step, **case["results"][step])


def agent(report: dict, host, repair: bool, cc: str = "gcc") -> None:
    """The host never receives the complete EDA project, paths or native binaries."""
    code = report["before"]["code"]
    if len(code) > 36000 or len(report["intent"]) > 2000:
        raise ValueError("请先提取不超过 36000 字符的独立采集单元，意图上限 2000 字符")
    data = {"intent": report["intent"], "topology": report["topology"], "code": code}
    plan = check_plan(host.ask("plan", data), data)
    report["model"] = host.label
    baseline(report, plan, cc)
    cases = report["before"]["cases"]
    problems = failures(cases)
    if not repair or not problems:
        return
    # Give the model a compact witness instead of every trace in a long run.
    witness = problems[0]
    data.update(entry=plan.entry, targets=plan.targets, first_difference=first_difference(witness),
                witness=dict(witness, events=witness["events"][:32]),
                outcomes=[{"sequence": c["sequence"], "verdict": c["verdict"]} for c in cases])
    candidate, explanation = check_edit(host.ask("repair", data), code)
    report["analysis"] = explanation
    if candidate is not None:
        verify(report, candidate, plan, cc)


def summary(report: dict) -> dict:
    before = report["before"]["cases"]
    after = report["after"]
    problems = failures(before)
    verdict = ("VERIFIED" if report["verified"] else "NOT_VERIFIED" if after or report.get("error")
               else problems[0]["verdict"] if problems else "PASS")
    return {
        "verdict": verdict,
        "before": dict(Counter(c["verdict"] for c in before)),
        "after": dict(Counter(c["verdict"] for c in after["cases"])) if after else None,
        "first_difference": first_difference(problems[0]) if problems else None,
        "additional": {key: report["verification"][key] for key in ("passed", "total")}
                      if report["verification"] else None,
    }


def save(report: dict, out: Path, history=None):
    from .report import render

    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "report.json", report)
    write_json(out / "summary.json", summary(report))
    if history:
        write_json(out / "model.json", history)
    if report["after"]:
        # Keep unverified proposals in the report for review only. Never
        # silently install a model change into the original firmware tree.
        if report["verified"]:
            fixed = out / "verified"
            fixed.mkdir()
            _stage(fixed / report["source"], report["after"]["code"])
            _stage(fixed / "repair.diff", report["patch"])
    _stage(out / "report.html", render(report))
