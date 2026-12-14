"""Rebuild both editable reference designs in a NEW output folder via JLCEDA Pro."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from contract import VARIANTS, check, contract, verify_pair

HERE = Path(__file__).resolve().parent


class Editor:
    def __init__(self, exe):
        self.exe = exe
        status = self.run("doctor")
        if not status["connected"] or not status["versionMatch"]:
            raise RuntimeError("Please start a matching desktop client first.")
        if self.run("mode", "query")["mode"].upper() != "HALF_OFFLINE":
            raise RuntimeError("Use half-offline mode for local projects and the system library.")
        print(f"EDA CLI {status['bridgeVersion']}", flush=True)

    def run(self, *args, src=None):
        response = subprocess.run(
            [self.exe, *args], input=src.encode("utf-8") if src is not None else None,
            capture_output=True, timeout=240,
        )
        if not response.stdout:
            raise RuntimeError(response.stderr.decode("utf-8", "replace"))
        msg = json.loads(response.stdout.decode("utf-8-sig"))
        if response.returncode or not msg.get("ok"):
            raise RuntimeError(str(msg.get("error", msg))[:2000])
        return msg["value"]

    @contextmanager
    def open(self, path):
        info = self.run("open", "--headless", "--path", str(path))
        sid = info.get("sessionId")
        if not sid or not info.get("headless") or Path(info.get("path", "")).resolve() != path.resolve():
            raise RuntimeError("The editor did not return the requested headless project.")

        def call(src):
            return self.run("invoke", "--session", sid, "--timeout", "180000",
                            "--code-file", "-", src=src)

        try:
            deadline = monotonic() + 45
            while monotonic() < deadline:
                ready = call("""
                    if (!await eda.dmt_Project.waitForReady(undefined, 3000)) return false;
                    const [page] = await eda.dmt_Schematic.getAllSchematicPagesInfo() || [];
                    if (!page) return false;
                    const tab = await eda.dmt_EditorControl.openDocument(page.uuid);
                    if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab)) return false;
                    if (!(await eda.sch_Document.waitForAllDocsConsistent()).ok) return false;
                    // New projects load the title-block definition asynchronously.
                    const full = await eda.dmt_Schematic.getSchematicPageInfo(page.uuid);
                    return Boolean(full?.titleBlockData?.["Page Size"]);
                """)
                if ready:
                    break
                sleep(0.3)
            else:
                raise TimeoutError(f"Could not load {path}")
            yield call
        finally:
            self.run("session", "close", "--session", sid, "--destroy")


def export(call, folder: Path, variant: str, width: int):
    raw = call("""
        const file = await eda.sch_ManufactureData.getNetlistFile("Board", "JLCEDA");
        if (!file || !file.size) throw new Error("No manufacturing netlist");
        return await file.text();
    """)
    name = folder / variant
    name.with_suffix(".enet").write_bytes(raw.encode("utf-8"))
    errors = call("return await eda.sch_Drc.check(true, false, true);")
    print(f"{variant}: DRC {len(errors)} findings", flush=True)
    actual = check(json.loads(raw), variant)
    # Empty net names in .enet alone cannot distinguish a deliberate NC
    # marker from an accidental open pin. Read the actual symbols as well.
    nc = call("""
        const nc = [];
        const parts = await eda.sch_PrimitiveComponent.getAll("part");
        for (const part of parts) {
            const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(part.primitiveId);
            for (const pin of pins) {
                if (pin.noConnected) nc.push(part.designator + "." + pin.pinNumber);
            }
        }
        return nc;
    """)
    if sorted(nc) != sorted(k for k, v in actual.items() if v is None):
        raise ValueError(f"{variant}: NC markers do not match the intended open pins")
    print(f"{variant}: electrical check passed after reopen, {len(nc)} NC markers", flush=True)
    png = call("""
        const file = await eda.sch_ManufactureData.getPngFile("Board", {width: %d});
        if (!file) throw new Error("No PNG");
        const bytes = new Uint8Array(await file.arrayBuffer());
        let s = "";
        for (let i = 0; i < bytes.length; i += 32768) {
            s += String.fromCharCode(...bytes.subarray(i, i + 32768));
        }
        return btoa(s);
    """ % width)
    image = base64.b64decode(png, validate=True)
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Unexpected image format")
    name.with_suffix(".png").write_bytes(image)
    if errors:
        raise RuntimeError(json.dumps(errors, ensure_ascii=False)[:2000])


def finish_records(file, salt):
    """Complete optional rendering defaults omitted by 4.1.128's canvas API.

    The editor has closed the staging project. No components, terminals or
    connections are edited. File records use LF and a trailing vertical bar.
    """
    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    rows = []
    section = None
    raw = file.read_text(encoding="utf-8")
    has_canvas = '"type":"CANVAS"' in raw.rsplit('"docType":"SCH_PAGE"', 1)[-1]
    for row in raw.splitlines():
        head, value = row.removesuffix("|").split("||", 1)
        token = json.loads(head)
        kind = token["type"]
        if kind == "DOCHEAD":
            doc = json.loads(value)
            section = doc["docType"]
            if doc.get("client"):
                doc["client"] = hashlib.sha256((salt + doc["client"]).encode()).hexdigest()[:16]
            doc["user"] = {}
            value = encode(doc)
        if value and section == "SCH_PAGE" and kind in ("POLY", "TEXT"):
            atom = json.loads(value)
            if kind == "POLY":
                atom.setdefault("closed", False)
                atom.setdefault("locked", False)
            else:
                atom.setdefault("strikeout", False)
            value = encode(atom)
        rows.append(head + "||" + value + "|")
        if section == "SCH_PAGE" and kind == "DOCHEAD" and not has_canvas:
            canvas = {"type": "CANVAS", "ticket": token["ticket"], "id": "CANVAS"}
            rows.append(encode(canvas) + '||{"originX":0,"originY":0,"yAxisDirection":"up"}|')
    file.write_bytes(("\n".join(rows) + "\n").encode("utf-8"))


def prepare(index, directory):
    """Copy just the native schematic, excluding autogenerated PCB/panel stubs."""
    directory.mkdir(exist_ok=False)
    project = json.loads(index.read_text(encoding="utf-8"))
    profile = project["profile"]
    for key in ("owner", "pcbs", "panels"):
        profile[key] = {}
    path = directory / "Board.eprj3"
    path.write_bytes(json.dumps(project, ensure_ascii=False, indent=2).encode("utf-8"))
    shutil.copytree(index.parent / "sch", directory / "sch")
    salt = next(iter(profile["sheets"]))
    for file in (directory / "sch").rglob("*"):
        if file.suffix in {".esch2", ".ecfg"}:
            finish_records(file, salt)
    return path


def build(editor, output, variant, width):
    directory = output / variant
    with TemporaryDirectory(prefix="build-", dir=output) as stage:
        index = Path(stage) / "Source.eprj3"
        # The editor initializes an empty local index on first open.
        index.write_text("{}", encoding="utf-8")
        js = (HERE / "draw.js").read_text(encoding="utf-8")
        spec = {"variant": variant, "components": contract(variant)["components"]}
        with editor.open(index) as call:
            summary = call(js + "\nreturn await draw(eda, " + json.dumps(spec) + ");")
            print(variant, summary, flush=True)
        path = prepare(index, directory)
    for doc in (directory / "sch").rglob("*"):
        if doc.suffix not in {".ech", ".esch2", ".ecfg"}:
            continue
        result = editor.run("format", "validate", "--file", str(doc))
        print(f"{variant}: {doc.name} {result['summary']}", flush=True)
        if not result["ok"] or result["summary"]["error"] or result["summary"]["warning"]:
            raise RuntimeError(str(result["problems"][:3]))
    with editor.open(path) as call:
        export(call, output, variant, width)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new folder, must not already exist")
    parser.add_argument("--cli", default=os.environ.get("LCEDA_CLI") or shutil.which("lceda-pro"))
    parser.add_argument("--variant", choices=VARIANTS, help="only generate one revision")
    parser.add_argument("--width", type=int, default=3300, help="PNG width, up to 4096")
    args = parser.parse_args()
    if not args.cli or not (640 <= args.width <= 4096):
        parser.error("Set --cli to lceda-pro.exe and use a width between 640 and 4096.")
    editor = Editor(args.cli)
    folder = args.output.resolve()
    folder.mkdir(exist_ok=False, parents=True)
    for variant in [args.variant] if args.variant else VARIANTS:
        build(editor, folder, variant, args.width)
    if not args.variant:
        verify_pair(folder)


if __name__ == "__main__":
    sys.exit(main())
