"""Rebuild all local evidence, optionally with fresh EDA export and Arm compilation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.model_eval import TASKS, Recorded, new_folder, run_task
from who import utf8_console
from whoanswered import audit
from whoanswered.model import write_json
import demo


def get(path):
    return json.loads(path.read_bytes())


def run(*args):
    subprocess.run([sys.executable, "-X", "utf8", *args], cwd=ROOT, check=True)


def installed(root, cc):
    # The EDA session generates a new raw digest on each export. Compare the
    # complete topology and the exact prompt digests, including source text.
    log = get(ROOT / "evidence/installed.json")
    source = ROOT / "examples/firmware/acquire.c"
    report = audit.input_snapshot(ROOT / "hardware/baseline.enet", source, log["intent"])
    if any(report[k] != log[k] for k in ("source_sha256", "topology")):
        raise ValueError("Installed-skill inputs differ")
    host = Recorded(log["history"])
    audit.agent(report, host, True, cc)
    if (not report["verified"] or host.position != len(host.history)
            or report["after"]["source_sha256"] != log["verified_sha256"]
            or audit.summary(report) != log["result"]):
        raise ValueError("Installed-skill replay differs")
    audit.save(report, root / "installed", host.history)
    print("PASS second run: installed skill, recompiled from recorded decisions", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "out/acceptance")
    parser.add_argument("--eda", action="store_true", help="re-export both saved projects with the EDA CLI")
    parser.add_argument("--cli", help="path to the EDA CLI")
    parser.add_argument("--arm", action="store_true", help="compile samples and verified copy with STM32CubeF1")
    parser.add_argument("--cube", type=Path, help="path to an installed STM32CubeF1 package")
    args = parser.parse_args()
    out = new_folder(args.out.resolve())
    cc = os.getenv("CC", "gcc")
    print("Output", out, flush=True)
    run("-m", "unittest", "discover", "-s", "tests")
    run("-m", "unittest", "discover", "-s", "hardware/design")
    run("hardware/design/crosscheck.py")
    run("tools/sweep.py")
    for task in TASKS:
        _, result = run_task(task, out / "tasks" / task.name, cc=cc)
        print(f"PASS {task.name:10} {result['verdict']}", flush=True)
    installed(out, cc)
    site = out / "demo"
    site.mkdir()
    observed = demo.build(site, cc, args.eda, args.cli)
    target = get(ROOT / "evidence/matrix.json")
    if args.eda:
        # Fresh .enet bytes contain session-dependent project metadata.
        # demo.verify_inputs already checked all 137 pins on each board.
        for name, result in observed["matrix"].items():
            target["matrix"][name]["netlist_sha256"] = result["netlist_sha256"]
    if observed != target:
        raise ValueError("Matrix or equal-temperature witness differs from evidence")
    if args.arm:
        extra = ["--cube", args.cube.resolve()] if args.cube else []
        for label, sources in (("samples", []), ("repair", ["--source", site / "repair/verified/acquire.c"])):
            cmd = [sys.executable, "-X", "utf8", "examples/firmware/check_arm.py", *extra, *sources]
            actual = json.loads(subprocess.check_output(cmd, cwd=ROOT))
            prior = get(ROOT / ("examples/firmware/arm-check.json" if label == "samples"
                                else "evidence/arm-repair.json"))
            if [(f["file"], f["sha256"]) for f in actual["files"]] != [
                    (f["file"], f["sha256"]) for f in prior["files"]]:
                raise ValueError("Arm source hashes differ")
            write_json(out / ("arm-" + label + ".json"), actual)
            print("PASS Arm compile only:", label, actual["cube"], flush=True)
    print("ACCEPTED   offline replay + pin cross-check"
          + (" + CLI re-export" if args.eda else "") + (" + Arm compile" if args.arm else ""))


if __name__ == "__main__":
    utf8_console()
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as failure:
        sys.exit(f"FAILED: {failure}")
