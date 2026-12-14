"""Real host compilation and synchronous HAL transport, independent of board parsing."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples" / "firmware"
ENTRY = "read_temperature"
sys.path.insert(0, str(ROOT / "skills" / "i2c-who-answered" / "scripts"))
from whoanswered.runner import RunnerError, compiled, run


class RunnerTests(unittest.TestCase):
    def source(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "采集 & probe.c"
        path.write_text('#include "stm32f1xx_hal.h"\n' + text, encoding="utf-8")
        return path

    def test_source_provenance_and_fresh_process(self):
        sample = SAMPLES / "acquire.c"
        source = self.source(sample.read_text(encoding="utf-8"))
        original = source.read_bytes()
        calls = []

        def reply(event):
            calls.append(event)
            if event["op"] == "tx":
                return {"status": 0}
            return {"status": 0, "data": [0xe7, 0]}  # -25 C

        with compiled(source, ENTRY) as fw:
            for sequence in ([0, 1], [1]):
                self.assertEqual(fw.run(sequence, reply), [{"status": 0, "raw": -400}] * len(sequence))
            self.assertEqual(
                [(e["step"], e["op"], e["address"], e["data"]) for e in calls],
                [(0, "tx", 0xe0, [1]), (0, "mem_read", 0x90, []), (1, "mem_read", 0x90, []),
                 (0, "tx", 0xe0, [2]), (0, "mem_read", 0x90, [])],
            )
            lines = source.read_text(encoding="utf-8").splitlines()
            for e in calls:
                self.assertEqual((e["file"], e["func"]), (source.name, ENTRY))
                call = "HAL_I2C_Master_Transmit" if e["op"] == "tx" else "HAL_I2C_Mem_Read"
                self.assertIn(call, lines[e["line"] - 1])
            self.assertEqual((calls[1]["reg"], calls[1]["reg_size"], calls[1]["size"]), (0, 1, 2))
        self.assertFalse(fw.work.exists())
        self.assertEqual(source.read_bytes(), original)

    def test_correct_firmware_preserves_error_and_retries_select(self):
        with compiled(SAMPLES / "correct.c", ENTRY) as fw:
            for failure in (1, 2, 3):
                calls = []

                def reply(e):
                    calls.append(e["op"])
                    if len(calls) == 1:
                        return {"status": failure}
                    if e["op"] == "tx":
                        return {"status": 0}
                    return {"status": 0, "data": [0x1a, 0x30]}

                with self.subTest(failure=failure):
                    results = fw.run([1, 1, 1], reply)
                    self.assertEqual(results[0]["status"], failure)
                    self.assertEqual(results[1:], [{"status": 0, "raw": 419}] * 2)
                    self.assertEqual(calls, ["tx", "tx", "mem_read", "mem_read"])

    def test_control_masks(self):
        for file, mask in [("both.c", 3), ("off.c", 0)]:
            events = []

            def reply(e):
                events.append(e)
                return {"status": 0 if e["op"] == "tx" else 1}

            with self.subTest(file=file):
                results = run(SAMPLES / file, ENTRY, [1], reply)
                self.assertEqual(events[0]["data"], [mask])
                self.assertEqual(results[0]["status"], 1)

    def test_extra_blocking_calls_and_helper_name(self):
        source = self.source("""
static HAL_StatusTypeDef fetch(uint8_t *out) {
    return HAL_I2C_Master_Receive(&hi2c1, 0x90, out, 1, HAL_MAX_DELAY);
}
static HAL_StatusTypeDef probe(int side, int16_t *raw) {
    uint8_t b = (uint8_t)side;
    HAL_StatusTypeDef rc = HAL_I2C_Mem_Write(&hi2c1, 0x90, 0x1234, I2C_MEMADD_SIZE_16BIT, &b, 1, 1);
    if (rc == HAL_OK) rc = fetch(&b);
    if (rc == HAL_OK) *raw = b;
    return rc;
}
""")
        calls = []

        def reply(e):
            calls.append(e)
            return {"status": 0, "data": [255] if e["op"] == "rx" else []}

        self.assertEqual(run(source, "probe", [1], reply), [{"status": 0, "raw": 255}])
        self.assertEqual([(e["op"], e["reg_size"], e["reg"], e["data"], e["func"]) for e in calls],
                         [("mem_write", 2, 0x1234, [1], "probe"), ("rx", 0, None, [], "fetch")])

    def test_invalid_input(self):
        sample = SAMPLES / "correct.c"
        with self.assertRaisesRegex(RunnerError, "identifier"):
            run(sample, "foo; exit 0", [0], dict)
        with self.assertRaisesRegex(RunnerError, "compiler"):
            run(sample, ENTRY, [0], dict, cc="gcc -E")
        with self.assertRaisesRegex(RunnerError, "Timeout"):
            run(sample, ENTRY, [0], dict, timeout=float("nan"))
        with self.assertRaisesRegex(RunnerError, "C build failed"):
            run(self.source("int probe(int i){return i;}"), "probe", [0], dict)
        with compiled(sample, ENTRY) as fw:
            for sides in ([], [True], [2], [0] * 257):
                with self.subTest(sides=len(sides)), self.assertRaisesRegex(RunnerError, "sequence"):
                    fw.run(sides, dict)
            for reply in (None, [], {}, {"status": 22}, {"status": True}):
                with self.subTest(reply=reply), self.assertRaisesRegex(RunnerError, "HAL"):
                    fw.run([0], lambda _: reply)
            for data in ([0], [-1, 2], [0, 256], [0, 1, 2]):
                with self.subTest(data=data), self.assertRaisesRegex(RunnerError, "expected 2 bytes"):
                    fw.run([0], lambda e: {"status": 0, "data": data if e["op"] == "mem_read" else []})

    def test_bad_bus_and_bounds(self):
        source = self.source("""
HAL_StatusTypeDef probe(int side, int16_t *raw) {
    I2C_HandleTypeDef hi2c2;
    uint8_t data[257] = {0};
    if (side) return HAL_I2C_Master_Transmit(&hi2c2, 0xE0, data, 1, 1);
    return HAL_I2C_Master_Transmit(&hi2c1, 0xE0, data, sizeof data, 1);
}
""")
        with compiled(source, "probe") as fw:
            for side, message in ((0, "1 to 256"), (1, "hi2c1")):
                with self.subTest(side=side), self.assertRaisesRegex(RunnerError, message):
                    fw.run([side], dict)

    def test_timeout_and_output_cap(self):
        source = self.source("""
#include <stdio.h>
HAL_StatusTypeDef probe(int side, int16_t *raw) {
    if (side) while (1) {}
    for (int i = 0; i < 3000; i++) fputc('x', stderr);
    return HAL_OK;
}
""")
        with compiled(source, "probe", timeout=2.0) as fw:
            with self.assertRaisesRegex(RunnerError, "timeout"):
                fw.run([1], dict)
            with self.assertRaisesRegex(RunnerError, "2048 bytes"):
                fw.run([0], dict)
        self.assertFalse(fw.work.exists())


if __name__ == "__main__":
    unittest.main()
