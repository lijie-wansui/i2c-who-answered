import copy
import unittest

from test_topology import extract, fixture
from whoanswered.decisions import Clarify, Rejected, mapping, check_plan, check_edit


class Planning(unittest.TestCase):
    def setUp(self):
        self.top = extract(fixture())
        self.data = {"intent": "左侧应读 IC5，右侧应读 IC2。", "code": "int take(int i, int16_t *r)",
                     "topology": self.top}
        self.plan = {"action": "test", "reason": "Read both separately and alternate.",
                     "entry": "take", "targets": ["IC5", "IC2"],
                     "sequences": [[0], [1], [0, 1], [1, 0]]}

    def test_corroborate_both_orders(self):
        self.assertEqual(check_plan(self.plan, self.data).targets, ["IC5", "IC2"])
        self.assertEqual(mapping("left IC2, right IC5", self.top), ["IC2", "IC5"])
        self.assertEqual(mapping("右IC2左IC5", self.top), ["IC5", "IC2"])
        for phrase in ("Left IC2 and Right IC5.", "左 IC2、右 IC5",
                       "左侧应读 IC2，右侧应读 IC5，右侧也读到了 IC2。能修复吗？"):
            self.assertEqual(mapping(phrase, self.top), ["IC2", "IC5"])

    def test_ambiguity(self):
        for intent in ("左 IC5", "左 IC5，右 IC5", "左 IC5，左 IC2，右 IC2", "左 IC2 或 IC5，右 IC5",
                       "左侧不是 IC2，右侧 IC5", "左右接 IC2 和 IC5", "左侧 IC20，右侧 IC5",
                       "左 IC5？右 IC2？", "左 IC5，右 IC2，实际对应关系待确认",
                       "left IC5, right IC2. Not sure.", "左侧读到了 IC2，右侧实际读 IC5",
                       "左侧读到 IC2，右侧读到 IC5。左右应读谁还没确认。",
                       "左侧显示 IC2，右侧显示 IC5，可能反了。", "左 IC2，右 IC5。未确认。"):
            with self.subTest(intent=intent), self.assertRaises(Clarify):
                mapping(intent, self.top)
        with self.assertRaises(Clarify):
            check_plan(dict(self.plan, targets=["IC2", "IC5"]), self.data)
        with self.assertRaises(Clarify):
            check_plan({"action": "clarify", "reason": "缺少入口"}, self.data)

    def test_do_not_execute_invented_entry_or_incomplete_tests(self):
        for bad in [{"entry": "unknown"}, {"entry": "take()"},
                    {"sequences": [[0], [1], [0, 1], [True, False]]},
                    {"sequences": [[0], [1], [0, 1], [0, 1, 0]]},
                    {"sequences": [[0], [1], [0, 1], [1, 0], [0]]}]:
            with self.subTest(bad=bad), self.assertRaises(Rejected):
                check_plan({**copy.deepcopy(self.plan), **bad}, self.data)


class Editing(unittest.TestCase):
    source = "#include <stdint.h>\nif (old && old != next) {\n    send(next);\n}\n"

    @staticmethod
    def edit(old, new):
        return {"action": "patch", "edits": [{"old": old, "new": new}], "reason": "evidence"}

    def test_guard_change(self):
        patch = self.edit("if (old && old != next) {", "if (old != next) {")
        text, _ = check_edit(patch, self.source)
        self.assertEqual(text, self.source.replace("old && ", ""))
        candidate, _ = check_edit({"action": "explain", "reason": "wiring", "edits": []}, self.source)
        self.assertIsNone(candidate)

    def test_reject_unrelated_edits(self):
        for old, new in (("old", "n"), ("stale", "x"), ("stdint", "stdlib"),
                         ("old && ", "fork() && "), ("old && ", "send(1) && "),
                         ("old && ", "next;"), ("old && ", "/*"), ("old && ", "new_name || "),
                         ("old && ", "#include")):
            with self.subTest(new=new), self.assertRaises(Rejected):
                check_edit(self.edit(old, new), self.source)
        patch = self.edit("old && old", "old")
        patch["edits"].append({"old": "old !=", "new": "next !="})
        with self.assertRaises(Rejected):
            check_edit(patch, self.source)
