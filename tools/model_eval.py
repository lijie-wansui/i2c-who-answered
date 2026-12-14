"""Evaluate the agent on one frozen task set. The default mode is strictly offline."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/i2c-who-answered/scripts"))

from who import new_folder, utf8_console
from whoanswered import audit
from whoanswered.decisions import Clarify
from whoanswered.model import Codex, ModelError, SCHEMAS, digest, encode, prompt, write_json


@dataclasses.dataclass(frozen=True)
class Task:
    name: str
    board: str
    source: str
    expected: str
    repair: bool = False
    intent: str = "左侧应读 U3，右侧应读 U4。请检查实际应答的器件，找出首个不一致的调用。"


TASKS = [
    Task("miss", "baseline", "acquire", "VERIFIED", True,
         "左侧应读 U3，右侧应读 U4。两侧温度有时相同，检查并在副本验证修复。"),
    Task("normal", "baseline", "correct", "PASS", True),
    Task("multi", "baseline", "both", "MULTIPLE"),
    Task("silent", "baseline", "off", "NO_ACK"),
    Task("swapped", "swapped", "correct", "WRONG_DEVICE"),
    Task("unknown", "baseline", "acquire", "CLARIFY", True, "两侧的温度有时一样，能否修复？"),
]
EVIDENCE = ROOT / "evidence/codex"


class Recorded:
    """Replay only the model's answers. HAL events and verdicts are recomputed."""
    def __init__(self, log: list):
        self.history = log
        self.position = 0
        self.label = "已记录的模型回答 · 本地复演"

    def ask(self, kind: str, data: dict):
        if self.position >= len(self.history):
            raise ModelError(f"缺少 {kind} 决策")
        event = self.history[self.position]
        if (event["stage"] != kind or digest(prompt(kind, data).encode()) != event["prompt_sha256"]
                or digest(encode(SCHEMAS[kind])) != event["schema_sha256"]):
            raise ModelError(f"{kind} 输入或 schema 已改变。请先核实源码、网表和真实回放。")
        self.position += 1
        self.label = event["provider"] + " / " + event["model"] + " · 记录复演"
        return event["answer"]


def run_task(task, out: Path, *, live=False, model=None, evidence=EVIDENCE, cc="gcc"):
    out.mkdir(parents=True, exist_ok=False)
    source = ROOT / "examples/firmware" / (task.source + ".c")
    report = audit.input_snapshot(ROOT / "hardware" / (task.board + ".enet"), source, task.intent)
    signature = {k: report[k] for k in ("source_sha256", "netlist_sha256")}
    signature["task"] = dataclasses.asdict(task)
    if live:
        host = Codex(model)
    else:
        log = json.loads((evidence / (task.name + ".json")).read_bytes())
        if any(log.get(k) != v for k, v in signature.items()):
            raise ModelError(f"{task.name} 输入与历史记录不符，拒绝套用")
        host = Recorded(log["history"])
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        audit.agent(report, host, task.repair, cc)
    except Clarify as exc:
        result = {"verdict": "CLARIFY", "reason": str(exc)}
        write_json(out / "decision.json", result)
        if report.get("after") or "cases" in report["before"] or report["patch"]:
            raise RuntimeError("澄清前不得执行或修改采集代码")
    else:
        result = audit.summary(report)
        audit.save(report, out, host.history)
    if result["verdict"] != task.expected:
        raise RuntimeError(f"{task.name}: expected {task.expected}, got {result['verdict']}")
    if live:
        if not all(e["provider"] == "OpenAI" and e["model"] != "未报告版本" for e in host.history):
            raise RuntimeError("Codex 未报告模型标识，不能计入实测")
        write_json(out.parent / (task.name + ".json"),
                   {**signature, "started_utc": stamp, "history": host.history, "result": result})
    elif host.position != len(host.history) or result != log["result"]:
        raise RuntimeError(f"{task.name}: 重算结果或决策轮数与记录不符")
    return report, result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "out/model-eval")
    p.add_argument("--evidence", default=EVIDENCE, type=Path)
    p.add_argument("--live", action="store_true", help="使用 Codex 登录账号实测，会消耗额度")
    p.add_argument("--model", help="选择已授权的 Codex 模型")
    p.add_argument("--cc", default=os.getenv("CC", "gcc"))
    p.add_argument("--only", choices=[t.name for t in TASKS])
    args = p.parse_args()
    dest = new_folder(args.out)
    print("LIVE CODEX" if args.live else "RECORDED ANSWERS + NATIVE REPLAY", dest, flush=True)
    for task in TASKS:
        if args.only and args.only != task.name:
            continue
        _, result = run_task(task, dest / task.name, live=args.live, model=args.model,
                             evidence=args.evidence, cc=args.cc)
        print(f"{task.name:10} {result['verdict']}", flush=True)


if __name__ == "__main__":
    utf8_console()
    main()
