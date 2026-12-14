"""Check the two .enet files against the design intent, independently of their geometry."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

POWER, GND = "+3V3", "GND"
VARIANTS = ("baseline", "swapped")
SOURCES = [
    "https://www.st.com/resource/en/datasheet/stm32f103c8.pdf",
    "https://www.st.com/resource/en/application_note/an2586-getting-started-with-stm32f10xxx-hardware-development-stmicroelectronics.pdf",
    "https://www.ti.com/lit/ds/symlink/tca9548a.pdf",
    "https://www.ti.com/lit/ds/symlink/tmp102.pdf",
]
# Manufacturer part / LCSC / number of pins. R and C footprints are 0603, imperial.
PARTS = {
    "mcu": ("STM32F103C8T6", "C8734", 48),
    "mux": ("TCA9548APWR", "C130026", 24),
    "temp": ("TMP102AIDRLR", "C99269", 6),
    "in": ("B-2100S02P-A110", "C124375", 2),
    "swd": ("B-2100S05P-A110", "C124379", 5),
    "4k7": ("0603WAF4701T5E", "C23162", 2),
    "10k": ("0603WAF1002T5E", "C25804", 2),
    "100n": ("CC0603KRX7R9BB104", "C14663", 2),
    "1u": ("CL10A105KB8NNNC", "C15849", 2),
    "10n": ("0603B103K500NT", "C57112", 2),
    "10u": ("CL10A106MA8NRNC", "C96446", 2),
}


def contract(variant: str) -> dict:
    if variant not in VARIANTS:
        raise ValueError(variant)
    components = {}

    def add(ref, part, wired):
        mpn, lcsc, count = PARTS[part]
        if ref in components or not set(wired).issubset(range(1, count + 1)):
            raise ValueError(f"Invalid endpoint on {ref}")
        pins = {str(n): wired.get(n) for n in range(1, count + 1)}
        components[ref] = {
            "designator": ref,
            "identity": {"manufacturer_part": mpn, "lcsc": lcsc},
            "pins": pins,
            "intentional_nc_pins": [n for n, net in pins.items() if net is None],
        }

    # HSI, flash boot. PA0/PA1 are reserved for the optional active-low alerts.
    add("U1", "mcu", {
        1: POWER, 7: "NRST", 8: GND, 9: POWER, 10: "ALERT_L", 11: "ALERT_R",
        20: "BOOT1", 23: GND, 24: POWER, 34: "SWDIO", 35: GND, 36: POWER,
        37: "SWCLK", 42: "I2C1_SCL", 43: "I2C1_SDA", 44: "BOOT0", 47: GND,
        48: POWER,
    })
    add("U2", "mux", {
        1: GND, 2: GND, 3: "MUX_RST_N", 4: "CH0_SDA", 5: "CH0_SCL",
        6: "CH1_SDA", 7: "CH1_SCL", 12: GND, 21: GND, 22: "I2C1_SCL",
        23: "I2C1_SDA", 24: POWER,
    })
    for index, (ref, alert) in enumerate((("U3", "ALERT_L"), ("U4", "ALERT_R"))):
        ch = index if variant == "baseline" else 1 - index
        add(ref, "temp", {
            1: f"CH{ch}_SCL", 2: GND, 3: alert, 4: GND, 5: POWER, 6: f"CH{ch}_SDA",
        })
    add("J1", "in", {1: POWER, 2: GND})
    add("J2", "swd", {1: POWER, 2: "SWDIO", 3: "SWCLK", 4: "NRST", 5: GND})
    for n, net in {
        1: "I2C1_SDA", 2: "I2C1_SCL", 3: "MUX_RST_N",
        4: "CH0_SDA", 5: "CH0_SCL", 6: "CH1_SDA", 7: "CH1_SCL",
        10: "NRST", 11: "ALERT_L", 12: "ALERT_R",
    }.items():
        add(f"R{n}", "10k" if n in (3, 10) else "4k7", {1: POWER, 2: net})
    add("R8", "10k", {1: "BOOT0", 2: GND})
    add("R9", "10k", {1: "BOOT1", 2: GND})
    for n in range(1, 12):
        value = {1: "10u", 7: "1u", 10: "10n", 11: "10n"}.get(n, "100n")
        add(f"C{n}", value, {1: "NRST" if n == 8 else POWER, 2: GND})

    return {
        "name": f"Who Answered / {variant}", "contract_version": "1.0",
        "project_specific": True, "authority": {"sources": SOURCES},
        "components": components,
        "rules": [
            {"type": "pins_must_differ", "pins": ["U2.4", "U2.6"]},
            {"type": "pins_must_differ", "pins": ["U2.5", "U2.7"]},
            {"type": "pins_must_differ", "pins": ["J1.1", "J1.2"]},
        ],
    }


def check(netlist: dict, variant: str) -> dict[str, str | None]:
    """Compare exact parts and every terminal, without relying on random UUIDs."""
    expected = contract(variant)["components"]
    seen, pinmap = set(), {}
    for component in netlist["components"].values():
        props = component["props"]
        ref = props["Designator"]
        if ref in seen or ref not in expected:
            raise ValueError(f"{variant}: duplicate or unexpected part {ref}")
        seen.add(ref)
        spec = expected[ref]
        for key, field in (("Manufacturer Part", "manufacturer_part"), ("Supplier Part", "lcsc")):
            if props.get(key) != spec["identity"][field]:
                raise ValueError(f"{variant}: {ref} {key} unexpected: {props.get(key)!r}")
        pins = component["pinInfoMap"]
        if pins.keys() != spec["pins"].keys():
            raise ValueError(f"{variant}: {ref} pin keys changed")
        for n, item in pins.items():
            label = f"{ref}.{n}"
            net = item["net"] or None
            if str(item["number"]) != n or net != spec["pins"][n]:
                raise ValueError(f"{variant}: {label} actual {net!r}, expected {spec['pins'][n]!r}")
            pinmap[label] = net
    if missing := expected.keys() - seen:
        raise ValueError(f"{variant}: missing {sorted(missing)}")
    return pinmap


def verify_pair(folder: Path):
    maps = []
    for variant in VARIANTS:
        data = json.loads((folder / f"{variant}.enet").read_text(encoding="utf-8-sig"))
        pins = check(data, variant)
        maps.append(pins)
        print(f"{variant}: verified {len(data['components'])} parts, {len(pins)} pins, "
              f"{len(set(pins.values()) - {None})} nets, {list(pins.values()).count(None)} NC")
    diff = {k for k, net in maps[0].items() if net != maps[1][k]}
    if diff != {"U3.1", "U3.6", "U4.1", "U4.6"}:
        raise ValueError(f"Unexpected revision delta: {sorted(diff)}")
    for pin in sorted(diff):
        print(f"{pin}: {maps[0][pin]} -> {maps[1][pin]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--dump", choices=VARIANTS, help="print expected pin assignments instead")
    args = parser.parse_args()
    if args.dump:
        print(json.dumps(contract(args.dump), indent=2))
    else:
        verify_pair(args.folder)
