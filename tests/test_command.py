"""Exercise host hand-off, no-write boundaries and complete tool invocations."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_topology import ROOT, fixture

from whoanswered import eda
from whoanswered.model import Mailbox, Pending, ModelError, write_json

WHO = ROOT / "skills/i2c-who-answered/scripts/who.py"


class CommandTests(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.work = Path(scope.name)
        self.net = self.work / "采集板.enet"
        self.code = self.work / "sample.c"
        self.code.write_bytes((ROOT / "examples/firmware/acquire.c").read_bytes())
        self.original = hashlib.sha256(self.code.read_bytes()).hexdigest()
        write_json(self.net, fixture())

    def cli(self, *args):
        return subprocess.run([sys.executable, "-X", "utf8", str(WHO), *map(str, args)],
                              cwd=self.work, capture_output=True, encoding="utf-8", timeout=25)

    def test_reserve_new_folder_even_before_files_are_written(self):
        from who import new_folder

        path = self.work / "unused"
        self.assertEqual(new_folder(path), path)
        self.assertEqual(new_folder(path), self.work / "unused-1")

    def test_json_uses_utf8_even_when_redirected_on_chinese_windows(self):
        args = [sys.executable, str(WHO), "check", "--netlist", self.net, "--source", self.code,
                "--entry", "read_temperature", "--targets", "IC2", "IC5", "--out", "实验"]
        run = subprocess.run(args, cwd=self.work, capture_output=True, timeout=25,
                             env=dict(os.environ, PYTHONIOENCODING="gbk"))
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("实验", json.loads(run.stdout)["report"])

    def test_ambiguous_does_not_compile(self):
        args = ["agent", "--mailbox", "inbox", "--intent", "没有指定左右", "--repair",
                "--netlist", self.net, "--source", self.code, "--cc", "nonexistent-compiler"]
        req = self.cli(*args)
        self.assertEqual(req.returncode, 3)
        inbox = self.work / "inbox"
        job = json.loads((inbox / "plan.request.json").read_bytes())
        # A hostile reply tries to invent an assignment.
        write_json(inbox / "plan.response.json", {"request_sha256": job["request_sha256"],
                   "answer": {"action": "test", "entry": "read_temperature",
                              "targets": ["IC2", "IC5"], "reason": "test"}})
        result = self.cli(*args)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("Clarify", result.stderr)
        self.assertFalse((inbox / "repair.request.json").exists())
        self.assertFalse(list(self.work.rglob("repair.diff")))
        self.assertEqual(hashlib.sha256(self.code.read_bytes()).hexdigest(), self.original)

    def test_changed_data_invalidates_mailbox(self):
        box = Mailbox(self.work)
        with self.assertRaises(Pending):
            box.ask("plan", {"intent": "a"})
        first = json.loads((self.work / "plan.request.json").read_bytes())
        write_json(self.work / "plan.response.json", {"request_sha256": first["request_sha256"],
                   "answer": {"action": "test"}})
        self.assertEqual(box.ask("plan", {"intent": "a"}), {"action": "test"})
        with self.assertRaises(ModelError):
            box.ask("plan", {"intent": "b"})

    def test_set_equal_temperatures_and_reject_out_of_range(self):
        args = ["check", "--netlist", ROOT / "hardware/baseline.enet", "--source", self.code,
                "--entry", "read_temperature", "--targets", "U3", "U4", "--raw"]
        bad = self.cli(*args, -2049, 2048)
        self.assertEqual(bad.returncode, 2)
        run = self.cli(*args, 400, 400)
        self.assertEqual(run.returncode, 1, run.stderr)
        path = Path(json.loads(run.stdout)["report"]).with_suffix(".json")
        trial = json.loads(path.read_bytes())["before"]["cases"][0]
        self.assertEqual(trial["verdict"], "WRONG_DEVICE")
        self.assertEqual([r["raw"] for r in trial["results"]], [400, 400])
        self.assertEqual([r["status"] for r in trial["results"]], [0, 0])

    def test_cli_inspect_is_read_only(self):
        before = sorted(self.work.iterdir())
        result = self.cli("inspect", "--netlist", self.net)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["topology"]["mux"]["address"], 0x75)
        self.assertEqual(before, sorted(self.work.iterdir()))

    def test_invalid_candidate_preserves_baseline_and_reports_its_own_name(self):
        bad = self.work / "candidate-error.c"
        bad.write_text(self.code.read_text().replace("cached_side &&", "missing_value &&"), encoding="utf-8")
        out = self.work / "diagnosis"
        run = self.cli("check", "--netlist", ROOT / "hardware/baseline.enet", "--source", self.code,
                       "--entry", "read_temperature", "--targets", "U3", "U4", "--out", out, "--candidate", bad)
        self.assertEqual(run.returncode, 2)
        self.assertIn(bad.name, run.stderr)
        self.assertTrue((out / "report.html").is_file())
        self.assertFalse((out / "verified").exists())
        summary = json.loads((out / "summary.json").read_bytes())
        self.assertEqual(summary["verdict"], "NOT_VERIFIED")
        self.assertEqual(summary["before"]["WRONG_DEVICE"], 2)

    def test_wrong_mux_and_no_overwrite(self):
        out = self.work / "result"
        out.mkdir()
        sentinel = out / "report.html"
        sentinel.write_bytes(b"existing report")
        args = ["check", "--netlist", self.net, "--source", self.code, "--entry", "read_temperature",
                "--targets", "IC2", "IC5", "--out", out]
        result = self.cli(*args)
        self.assertEqual(sentinel.read_bytes(), b"existing report")
        self.assertTrue((self.work / "result-1/report.html").is_file())
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["verdict"], "NO_ACK")
        self.assertEqual(hashlib.sha256(self.code.read_bytes()).hexdigest(), self.original)

    def test_eda_copy_isolates_index_and_ignores_unrelated_files(self):
        root = self.work / "Board"
        sch = root / "sch/Sheet"
        sch.mkdir(parents=True)
        index = root / "Board.eprj3"
        index.write_bytes(b"{}")
        (sch / "P1.esch2").write_bytes(b"body")
        (sch / "personal.txt").write_text("not an input")
        staged = eda._snapshot(index, self.work / "copy")
        self.assertEqual(staged.read_bytes(), b"{}")
        self.assertFalse((staged.parent / "sch/Sheet/personal.txt").exists())
        staged.write_bytes(b"other")
        self.assertEqual(index.read_bytes(), b"{}")
        (sch / "P1.esch2").unlink()
        with self.assertRaises(eda.EdaError):
            eda._snapshot(index, self.work / "other")
