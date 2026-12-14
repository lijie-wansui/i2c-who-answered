"""Render the recorded run as one portable, offline HTML document."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

_ASSETS = Path(__file__).resolve().parents[2] / "assets" / "report"


def _digest(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def render(report: dict) -> str:
    """Bundle trusted UI code and untrusted report fields in separate script blocks.

    JSON stays inert, including in a report generated from C with literal HTML in
    comments. Only the bundled script and stylesheet are allowed to run by CSP.
    """
    if report.get("schema") != 1:
        raise ValueError("不支持的回放报告版本，需要 schema 1")
    data = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")

    def asset(filename: str) -> str:
        return (_ASSETS / filename).read_text(encoding="utf-8")

    style = asset("report.css")
    js = "\n".join(asset(f) for f in ("ui.js", "circuit.js", "inspector.js", "replay.js"))
    shell = asset("index.html")
    return (
        shell.replace("@@CSS_HASH@@", _digest(style))
        .replace("@@JS_HASH@@", _digest(js))
        .replace("@@CSS@@", style)
        .replace("@@JS@@", js)
        .replace("@@REPORT@@", data)
    )
