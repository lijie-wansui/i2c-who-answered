"""Offline second check for the two supplied A3 examples only.

Check the precise subset produced by draw.js on JLCEDA Pro 4.1.128. One
schematic, one sheet, standalone parts, 90-degree rotation, integer orthogonal
wires, no crossings or buses. Reject other constructs instead of inferring
connectivity at intersections. The Skill uses official JLCEDA netlists.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

from contract import VARIANTS, check, verify_pair


def require(condition, message):
    if not condition:
        raise ValueError(message)


def documents(path):
    docs = {}
    for row in path.read_text(encoding="utf-8-sig").splitlines():
        header, raw = row.removesuffix("|").split("||", 1)
        kind = json.loads(header)
        key = kind["type"]
        if key == "DOCHEAD":
            info = json.loads(raw)
            current = docs[info["docType"], info["uuid"]] = {}
        elif key in {"META", "ATTR", "COMPONENT", "LINE", "WIRE", "PIN"}:
            ident = (key, kind["id"])
            if raw:
                current[ident] = json.loads(raw)
            else:
                current.pop(ident, None)
    return docs


def only(mapping):
    [item] = mapping.values()
    return item


def read_sheet(folder):
    profile = json.loads((folder / "Board.eprj3").read_bytes())["profile"]
    board, sch, page = (only(profile[key]) for key in ("boards", "schematics", "sheets"))
    require(sch["board"] == board["uuid"] and page["schematic_uuid"] == sch["uuid"],
            "broken board/schematic/page index")
    [cfg] = (folder / "sch").rglob("*.ecfg")
    [source] = (folder / "sch").rglob("*.esch2")
    meta = documents(cfg)["SCH", sch["uuid"]]["META", "META"]
    require(meta["board"] == board["uuid"], "broken schematic/board reference")
    docs = documents(source)
    sheet = docs["SCH_PAGE", page["uuid"]]
    require(sheet["META", "META"]["schematic"] == sch["uuid"], "broken page/schematic reference")
    return sheet, docs


def attributes(records):
    attrs = defaultdict(dict)
    for (kind, _), item in records.items():
        if kind == "ATTR":
            attrs[item["parentId"]][item["key"]] = item["value"]
    return attrs


def position(item):
    return item["x"], item["y"]


def pin_position(part, pin):
    x, y = position(pin)
    angle = part["rotation"]
    require(angle in (0, 90, 180, 270), "non-orthogonal rotation")
    if part["isMirror"]:
        require(angle == 0, "unexpected mirrored rotation")
        x = -x
    for _ in range(angle // 90):
        x, y = -y, x
    return part["x"] + x, part["y"] + y


def wire_map(sheet, attrs):
    # All wires in these examples are crossing-free and drawn on an integer grid.
    # Expand the segments to catch moved, shortened, split or shorted wires.
    points = defaultdict(set)
    labels = defaultdict(set)
    for (kind, ident), item in sheet.items():
        if kind == "COMPONENT" and "Global Net Name" in attrs[ident]:
            labels[position(item)].add(attrs[ident]["Global Net Name"])
        if kind != "LINE":
            continue
        x, y, u, v = (item[k] for k in ("startX", "startY", "endX", "endY"))
        require((x == u) != (y == v), f"invalid line {ident}")
        require(not any(a % 10 for a in (x, y, u, v)), f"off grid line {ident}")
        require(0 <= min(x, u) <= max(x, u) <= 1655 and 0 <= min(y, v) <= max(y, v) <= 1170,
                "line outside drawing")
        points[item["lineGroup"]].update(
            (i, j) for i in range(min(x, u), max(x, u) + 1)
            for j in range(min(y, v), max(y, v) + 1)
        )
    require(points.keys() == {k for t, k in sheet if t == "WIRE"}, "invalid wire groups")
    nets = {}
    for key, coords in points.items():
        names = {attrs[key]["NET"]} - {""}
        for p in coords & labels.keys():
            names.update(labels[p])
        require(len(names) == 1, f"ambiguous wire {key}")
        require(coords.isdisjoint(nets), f"wire {key} crosses another group")
        nets.update(dict.fromkeys(coords, next(iter(names))))
        pending = [coords.pop()]
        while pending:
            x, y = pending.pop()
            for p in ((x, y - 1), (x, y + 1), (x - 1, y), (x + 1, y)):
                if p in coords:
                    coords.remove(p)
                    pending.append(p)
        require(not coords, f"disconnected wire {key}")
    require(labels.keys() <= nets.keys(), "unconnected flag")
    return nets


def crosscheck(folder):
    data = json.loads(folder.with_suffix(".enet").read_bytes())
    expected = check(data, folder.name)
    props = {c["props"]["Designator"]: c["props"] for c in data["components"].values()}
    sheet, docs = read_sheet(folder)
    attrs = attributes(sheet)
    nets = wire_map(sheet, attrs)
    actual, nc = {}, set()
    for (kind, part_id), part in sheet.items():
        if kind != "COMPONENT" or "Designator" not in attrs[part_id]:
            continue
        local = attrs[part_id]
        ref = local["Designator"]
        defaults = docs["DEVICE", local["Device"]]["META", "META"]["attributes"]
        for key in ("Manufacturer Part", "Supplier Part", "Unique ID", "Device", "Symbol", "Footprint"):
            value = local.get(key) or defaults.get(key)
            require(value == props[ref][key], f"{ref}: {key} differs from .enet")
        symbol = docs["SYMBOL", local["Symbol"]]
        pin_attrs = attributes(symbol)
        for (tag, pin_id), pin in symbol.items():
            if tag != "PIN":
                continue
            label = ref + "." + pin_attrs[pin_id]["Pin Number"]
            require(label not in actual, f"{label}: duplicate pin")
            actual[label] = nets.get(pin_position(part, pin))
            if actual[label] is None:
                nc.add(part_id + "-" + pin_id)
            require(actual[label] == expected[label], f"{label}: sheet {actual[label]}, .enet {expected[label]}")
    require(actual.keys() == expected.keys(), "pin set differs from .enet")
    require(nc == {k for k, a in attrs.items() if a.get("NO_CONNECT") == "yes"}, "NC marker mismatch")
    print(f"{folder.name}: project references, drawn connections and {len(nc)} NC markers match")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).resolve().parents[1])
    root = parser.parse_args().folder
    verify_pair(root)
    for variant in VARIANTS:
        crosscheck(root / variant)
