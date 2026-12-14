"""Validate the model's evidence and edits before any native execution."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import difflib
import re


class Clarify(ValueError):
    """More user-supplied information is needed before acting."""


class Rejected(ValueError):
    """A proposed decision is unsafe, stale, or lacks required coverage."""


@dataclass(frozen=True)
class Plan:
    entry: str
    targets: list[str]
    sequences: list[list[int]]
    reason: str


def _reason(response: dict):
    if not isinstance(response, dict) or not isinstance(response.get("reason"), str):
        raise Rejected("缺少决策依据 reason")
    reason = response["reason"].strip()
    if not 1 <= len(reason) <= 1500:
        raise Rejected("决策说明不能为空或超过 1500 字符")
    return reason


def mapping(intent: str, topology: dict) -> list[str]:
    """Corroborate an explicit left/right assignment. Never infer it from wiring."""
    known = {s["ref"].upper(): s["ref"] for s in topology["sensors"]}
    message = "请明确左右测点各自应读的位号，网表只能说明接线。候选为 " + "、".join(known.values())
    # A label and a ref must occur together. Do not bind a ref from the next
    # clause, or accept uncertain / negative statements as positive evidence.
    by_side = [set(), set()]
    if re.search(r"待确认|未确认|没确认|没有确认|未确定|不确定|不清楚|未核实|不明确|待核对|没定|"
                 r"\b(?:uncertain|unsure|unknown|unconfirmed|not sure|to be confirmed)\b", intent, re.I):
        raise Clarify(message)
    clauses = re.split(r"[，,、。；;\n！!]|(?<=[？?])|(?<=[a-zA-Z0-9])(?=[左右])"
                       r"|\s+(?:and|&)\s+(?=left\b|right\b)", intent, flags=re.I)
    for clause in clauses:
        clause = clause.strip().rstrip(".")
        labels = re.findall(r"左|右|\bleft\b|\bright\b", clause, re.I)
        refs = {ref for key, ref in known.items()
                if re.search(r"(?<![\w.-])" + re.escape(key) + r"(?![\w.-])", clause.upper(), re.ASCII)}
        if not labels or not refs:
            continue
        # An observation such as "右侧也读到了 U3" cannot establish intent.
        if re.search(r"也读到|实际读|却读|总读|读到|显示|误读|读出|"
                     r"\b(?:actually|observed|returned|instead|reports|shows)\b", clause, re.I) and not re.search(
                         r"应当|应该|应读|预期|须读|期望|需要|应显示", clause
                     ):
            continue
        if len(labels) != 1 or len(refs) != 1 or re.search(
            r"不|非|错|可能|大概|猜|或|吗|是否|也许|[？?]|"
            r"\b(?:not|maybe|or|perhaps|probably)\b", clause, re.I
        ):
            raise Clarify(message)
        by_side[int(labels[0].lower() in ("右", "right"))].update(refs)
    if any(len(s) != 1 for s in by_side) or by_side[0] == by_side[1]:
        raise Clarify(message)
    return [next(iter(s)) for s in by_side]


def check_plan(response: dict, data: dict) -> Plan:
    reason = _reason(response)
    if response.get("action") == "clarify":
        raise Clarify(reason)
    if response.get("action") != "test":
        raise Rejected("未知测试计划类型")
    expected = mapping(data["intent"], data["topology"])
    if response.get("targets") != expected:
        raise Clarify("模型给出的测点顺序与明确意图不一致，暂停运行，请核对位号。")
    entry = response.get("entry")
    if not isinstance(entry, str) or not re.fullmatch(r"[A-Za-z_]\w{0,127}", entry, re.ASCII):
        raise Rejected("采集入口名无效")
    if not re.search(r"\b" + entry + r"\s*\(", data["code"]):
        raise Rejected("模型给出的函数名在输入 C 文件中不存在")
    seqs = response.get("sequences")
    if not isinstance(seqs, list) or not 4 <= len(seqs) <= 10:
        raise Rejected("需要 4–10 个冷启动序列")
    for seq in seqs:
        if (not isinstance(seq, list) or not 1 <= len(seq) <= 8
                or any(type(i) is not int or i not in (0, 1) for i in seq)):
            raise Rejected("采样序列应由 1–8 个整数 0 或 1 组成")
    if not all(q in seqs for q in [[0], [1], [0, 1], [1, 0]]):
        raise Rejected("测试必须包含两种单读和两种顺序的交替读取")
    if len({tuple(q) for q in seqs}) != len(seqs):
        raise Rejected("存在重复测试序列")
    return Plan(entry, expected, seqs, reason)


def _changed_span(old, new):
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    old, new = old[prefix:], new[prefix:]
    while old and new and old[-1] == new[-1]:
        old, new = old[:-1], new[:-1]
    return old, new


def check_edit(response: dict, source: str) -> tuple[str | None, str]:
    """Only limited expression changes on a trusted translation unit are eligible.

    This check narrows automatic editing. It cannot turn untrusted C into safe
    code. Compile only with the user's explicit permission on trusted inputs.
    """
    reason = _reason(response)
    if response.get("action") == "explain" and response.get("edits") == []:
        return None, reason
    edits = response.get("edits")
    if response.get("action") != "patch" or not isinstance(edits, list) or not 1 <= len(edits) <= 3:
        raise Rejected("自动修复只接受 1–3 处明确替换")
    spans = []
    for edit in edits:
        if not isinstance(edit, dict) or not all(isinstance(edit.get(k), str) for k in ("old", "new")):
            raise Rejected("缺少文本替换对 old/new")
        old, new = edit["old"], edit["new"]
        if len(old) > 512 or len(new) > 512 or not old.strip() or old == new or source.count(old) != 1:
            raise Rejected("补丁原文必须唯一匹配，且修改幅度应足够小")
        start = source.index(old)
        end = start + len(old)
        affected = source[source.rfind("\n", 0, start) + 1:end]
        if any(line.lstrip().startswith("#") for line in affected.splitlines()):
            raise Rejected("不修改预处理指令")
        for span in _changed_span(old, new):
            if len(span) > 160 or not re.fullmatch(r"[\t a-zA-Z0-9_()!<>=&|^~+?:%\-]*", span):
                raise Rejected("自动修改范围仅限短的条件或整数表达式")
        spans.append((start, end, new))

    result, limit = source, len(source)
    for start, end, new in sorted(spans, reverse=True):
        if end > limit:
            raise Rejected("多处补丁相互重叠")
        result = result[:start] + new + result[end:]
        limit = start

    def identifiers(code):
        return set(re.findall(r"\b[a-zA-Z_]\w*", code, re.ASCII))

    def calls(code):
        return Counter(re.findall(r"\b(\w+)\s*\(", code, re.ASCII))

    if identifiers(result) - identifiers(source) or calls(source) != calls(result):
        raise Rejected("补丁改变了调用结构或引入新标识符，需人工评审")
    if result == source:
        raise Rejected("补丁没有产生变化")
    return result, reason


def unified(original: str, candidate: str, filename: str) -> str:
    patch = difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                                 fromfile=f"a/{filename}", tofile=f"b/{filename}")
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in patch)
