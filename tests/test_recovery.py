"""A candidate cannot get verified by hiding errors. Probe both NACK paths."""
from pathlib import Path
import tempfile
import unittest

from test_topology import ROOT
from whoanswered import audit
from whoanswered.decisions import Plan


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.report = audit.input_snapshot(ROOT / "hardware/baseline.enet",
                                           ROOT / "examples/firmware/acquire.c", "")
        self.plan = Plan("read_temperature", ["U3", "U4"], [[0, 1]], "Test")
        audit.baseline(self.report, self.plan)
        self.good = (ROOT / "examples/firmware/correct.c").read_text(encoding="utf-8")

    def test_no_verified_output_when_read_error_disappears(self):
        before, failure, after = self.good.rpartition("return status;")
        self.assertTrue(failure)
        audit.verify(self.report, before + "return HAL_OK;" + after, self.plan)
        self.assertFalse(self.report["verified"])
        self.assertEqual(self.report["after"]["cases"][0]["verdict"], "PASS")
        extra = self.report["verification"]
        self.assertEqual((extra["passed"], extra["total"]), (33, 34))
        self.assertEqual(extra["checks"][-1]["verdict"], "RECOVERY_FAILED")
        self.assertEqual(extra["read_fault"]["results"][1]["status"], 0)
        with tempfile.TemporaryDirectory() as temp:
            audit.save(self.report, Path(temp))
            self.assertFalse((Path(temp) / "verified").exists())

    def test_control_read_before_write_failure_is_legal(self):
        candidate = self.good.replace("if (cached_side != side) {", """
    uint8_t current = 0;
    if (HAL_I2C_Master_Receive(&hi2c1, MUX_ADDR << 1, &current, 1, TIMEOUT_MS) != HAL_OK)
        return HAL_ERROR;
    if (cached_side != side || current != (1U << side)) {""")
        audit.verify(self.report, candidate, self.plan)
        self.assertTrue(self.report["verified"])
        checks = self.report["verification"]
        self.assertEqual((checks["passed"], checks["total"]), (34, 34))
        for key in ("fault_injection", "read_fault"):
            fault = checks[key]
            self.assertEqual([r["verdict"] for r in fault["results"]], ["PASS", "NO_ACK", "PASS"])
            self.assertEqual(sum("injected" in e for e in fault["events"]), 1)
