"""Regression tests on temporary copies of the released examples."""
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from crosscheck import VARIANTS, crosscheck

ROOT = Path(__file__).resolve().parents[1]


class SchematicTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.board = Path(temp.name) / "baseline"
        copytree(ROOT / "baseline", self.board)
        copyfile(ROOT / "baseline.enet", self.board.with_suffix(".enet"))
        [self.page] = (self.board / "sch").rglob("*.esch2")

    def edit(self, old, new):
        text = self.page.read_text(encoding="utf-8")
        self.assertIn(old, text)
        self.page.write_bytes(text.replace(old, new, 1).encode("utf-8"))

    def test_originals_match(self):
        for name in VARIANTS:
            with self.subTest(variant=name):
                crosscheck(ROOT / name)

    def test_missing_nc_marker(self):
        self.edit('"key":"NO_CONNECT"', '"key":"NO_CONNECT_REMOVED"')
        with self.assertRaisesRegex(ValueError, "NC marker mismatch"):
            crosscheck(self.board)

    def test_moved_sensor(self):
        self.edit('"x":1330,"y":800,', '"x":1340,"y":800,')
        with self.assertRaisesRegex(ValueError, r"U3\.1"):
            crosscheck(self.board)

    def test_wrong_revision_netlist(self):
        copyfile(ROOT / "swapped.enet", self.board.with_suffix(".enet"))
        with self.assertRaisesRegex(ValueError, r"U3\.1"):
            crosscheck(self.board)

    def test_wrong_revision_index(self):
        copyfile(ROOT / "swapped" / "Board.eprj3", self.board / "Board.eprj3")
        with self.assertRaisesRegex(KeyError, "SCH"):
            crosscheck(self.board)

    def test_open_upstream_sda(self):
        self.edit('"startX":690,"startY":800,"endX":490,',
                  '"startX":680,"startY":800,"endX":490,')
        with self.assertRaisesRegex(ValueError, r"U2\.23"):
            crosscheck(self.board)

    def test_diagonal_segment(self):
        self.edit('"startX":690,"startY":800,"endX":490,',
                  '"startX":690,"startY":790,"endX":490,')
        with self.assertRaisesRegex(ValueError, "invalid line"):
            crosscheck(self.board)


if __name__ == "__main__":
    main()
