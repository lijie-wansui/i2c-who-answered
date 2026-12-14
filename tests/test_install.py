import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InstallTest(unittest.TestCase):
    def test_standalone_copy_and_conflict(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "技能 根目录"
            cmd = [sys.executable, "-X", "utf8", str(ROOT / "install.py"), "--dest", str(root)]
            for _ in range(2):
                r = subprocess.run(cmd, cwd=temp, capture_output=True)
                self.assertEqual(r.returncode, 0, r.stderr)
            skill = root / "i2c-who-answered"
            self.assertTrue((skill / "SKILL.md").is_file())
            self.assertTrue((skill / "assets/report/index.html").is_file())
            self.assertTrue((skill / "assets/hal/replay.c").is_file())
            (skill / "SKILL.md").write_text("local change")
            r = subprocess.run(cmd, cwd=temp, capture_output=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual((skill / "SKILL.md").read_text(), "local change")
