#!/usr/bin/env python3
"""Build the five-scenario test matrix and replay a recorded Codex patch, offline."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from html import escape
import os
from pathlib import Path
import sys

from tools.model_eval import ROOT, TASKS, run_task
from hardware.design.contract import check
from who import new_folder, utf8_console
from whoanswered import audit, eda
from whoanswered.bus import exhaustive
from whoanswered.decisions import Plan
from whoanswered.model import write_json
from whoanswered.topology import extract, load_netlist

CASES = [
    ("missed", "baseline", "acquire"),
    ("normal", "baseline", "correct"),
    ("both", "baseline", "both"),
    ("off", "baseline", "off"),
    ("swapped", "swapped", "correct"),
]


def expect(name, sequence):
    # Independent specification for these five example inputs only. The
    # actual firmware runner and bus model never see the scenario identifier.
    if name == "missed":
        return "WRONG_DEVICE" if "01" in "".join(map(str, sequence)) else "PASS"
    return {"normal": "PASS", "swapped": "WRONG_DEVICE",
            "both": "MULTIPLE", "off": "NO_ACK"}[name]


def verify_inputs(out: Path, fresh: bool, cli=None):
    inputs, pins = {}, {}
    for variant in ("baseline", "swapped"):
        src = ROOT / "hardware" / (variant + ".enet")
        reference = load_netlist(src.read_bytes())
        if fresh:
            raw, meta = eda.export(ROOT / "hardware" / variant / "Board.eprj3", cli)
            if extract(load_netlist(raw)) != extract(reference):
                raise RuntimeError(f"{variant} 的新网表与仓库快照路径不同，请检查工程")
            src = out / (variant + ".enet")
            src.write_bytes(raw)
            write_json(out / (variant + ".export.json"), meta)
        pins[variant] = check(load_netlist(src.read_bytes()), variant)
        inputs[variant] = src
    diff = {k: [v, pins["swapped"][k]] for k, v in pins["baseline"].items() if pins["swapped"][k] != v}
    if set(diff) != {"U3.1", "U3.6", "U4.1", "U4.6"}:
        raise RuntimeError("两版网表必须只交换 U3 / U4 的两对总线引脚")
    write_json(out / "connections.json", diff)
    print(f"EDA  {len(pins['baseline'])} pins per board  /  {len(diff)} changed pins", flush=True)
    return inputs


def matrix(inputs, out, cc):
    seqs = sorted(exhaustive(4), key=lambda q: q != [0, 1])
    plan = Plan("read_temperature", ["U3", "U4"], seqs, "长度 1–4 的 30 种连续采样顺序，逐条冷启动")
    result = {}
    for name, variant, code in CASES:
        source = ROOT / "examples/firmware" / f"{code}.c"
        report = audit.input_snapshot(inputs[variant], source, "左侧读 U3，右侧读 U4。")
        audit.baseline(report, plan, cc)
        verdicts = Counter()
        rows = report["before"]["cases"]
        if len(rows) != len(seqs):
            raise RuntimeError(f"{name}: sequence count mismatch")
        for row in rows:
            wanted = expect(name, row["sequence"])
            if row["verdict"] != wanted:
                raise RuntimeError(f"{name} {row['sequence']}: {row['verdict']} != {wanted}")
            verdicts[row["verdict"]] += 1
        audit.save(report, out / name)
        result[name] = {"outcomes": dict(verdicts), "source_sha256": report["source_sha256"],
                        "netlist_sha256": report["netlist_sha256"], "expected": len(rows)}
        print(f"{name:9} {len(rows):2} / {len(seqs)}  " +
              ", ".join(f"{k}={v}" for k,v in verdicts.items()), flush=True)
    if result["normal"]["source_sha256"] != result["swapped"]["source_sha256"]:
        raise RuntimeError("对调实验使用的固件不一致")
    return result


def blind_test(netlist: Path, fixed: str, out: Path, cc: str):
    """Keep the observations equal and measure the change in physical provenance."""
    sample = audit.input_snapshot(netlist, ROOT / "examples/firmware/acquire.c",
                                  "左侧应读 U3，右侧应读 U4。两个测点都为 25 ℃。")
    sample["stimulus_raw"] = [400, 400]
    plan = Plan("read_temperature", ["U3", "U4"], [[0, 1]], "相同输入下复测原文件与已验证副本")
    audit.baseline(sample, plan, cc)
    audit.verify(sample, fixed, plan, cc)
    rows = []
    for stage in ("before", "after"):
        case = sample[stage]["cases"][0]
        observed = [{"status": r["status"], "raw": r["raw"]} for r in case["results"]]
        reads = [event for event in case["events"] if event["op"] == "mem_read"]
        rows.append({"visible": observed, "bytes": [event["reply"] for event in reads],
                     "address7": [event["address"] >> 1 for event in reads],
                     "actual": [event["responders"] for event in reads], "verdict": case["verdict"]})
    for row in rows:
        if (row["visible"] != [{"status": 0, "raw": 400}] * 2 or row["bytes"] != [[25, 0]] * 2
                or row["address7"] != [0x48] * 2):
            raise RuntimeError("两次读取的外部可见结果应完全相同")
    if not (sample["verified"] and rows[0]["actual"] == [["U3"], ["U3"]]
            and rows[1]["actual"] == [["U3"], ["U4"]]):
        raise RuntimeError("同温对照未检测到预期的应答路径变化")
    audit.save(sample, out)
    print("EQUAL    25 C / 25 C  |  identical bytes, status and address  |  U3+U3 -> U3+U4", flush=True)
    return rows


def build(out, cc="gcc", fresh=False, cli=None):
    inputs = verify_inputs(out, fresh, cli)
    bench = matrix(inputs, out, cc)
    # Reuse only validated decisions, not stored bus events, verdicts or binaries.
    # Prompt matching uses the distributed .enet bytes even after a fresh export
    # because UUIDs may change. The two signal topologies were checked above.
    report, audit_result = run_task(TASKS[0], out / "repair", cc=cc)
    verification = report["verification"]
    if not report["verified"]:
        raise RuntimeError("Recorded expression patch did not pass independent verification")
    print(f"REPLAY   {audit_result['verdict']} | original tests {len(report['before']['cases'])}"
          f" | extra {verification['passed']}/{verification['total']}", flush=True)
    equal = blind_test(inputs["baseline"], report["after"]["code"], out / "equal", cc)
    totals = {"matrix": bench, "codex_replay": audit_result, "equal": equal}
    write_json(out / "matrix.json", totals)
    page = (ROOT / "tools/portal.html").read_text(encoding="utf-8")
    values = {
        "MISSED": bench["missed"]["outcomes"]["WRONG_DEVICE"],
        "TOTAL": sum(t["expected"] for t in bench.values()),
        "PLAN": len(report["before"]["cases"]), "EXTRA": verification["total"],
        "MCU": report["topology"]["mcu"]["part"], "LINE": audit_result["first_difference"]["line"],
        "REV": bench["normal"]["source_sha256"][:12],
    }
    steps = []
    for stage in ("before", "after"):
        case = next(c for c in report[stage]["cases"] if c["sequence"] == [0, 1])
        read = next(e for e in case["events"] if e["step"] == 1 and e["op"] == "mem_read")
        steps.append({"target": read["expected"], "ref": read["responders"][0],
                      "mask": read["mask"], "ok": read["status"] == 0,
                      "temp": round(case["results"][1]["raw"] / 16, 2)})
    witness = {"temps": [round(t / 16, 2) for t in report["stimulus_raw"]], "steps": steps}
    witness["equal"] = equal
    page = page.replace("@@TRACE@@", json.dumps(witness).replace("<", r"\u003c"))
    for key, val in values.items():
        page = page.replace(f"@@{key}@@", escape(str(val)))
    (out / "index.html").write_text(page, encoding="utf-8", newline="\n")
    print(f"PASS     {out / 'index.html'}", flush=True)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "out/demo")
    parser.add_argument("--open", action="store_true", help="完成后在本机浏览器打开离线报告")
    parser.add_argument("--eda", action="store_true", help="从已保存的 .eprj3 工程副本重新导出两份网表")
    parser.add_argument("--cli", help="嘉立创 EDA 专业版可执行文件路径")
    parser.add_argument("--cc", default=os.getenv("CC", "gcc"))
    args = parser.parse_args()
    try:
        result_dir = new_folder(args.out)
        build(result_dir, args.cc, args.eda, args.cli)
        if args.open:
            import webbrowser
            webbrowser.open((result_dir / "index.html").resolve().as_uri())
    except (ValueError, OSError, RuntimeError) as error:
        print(f"FAIL     {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    utf8_console()
    raise SystemExit(main())
