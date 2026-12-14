"""Independent electrical invariants on deliberately opaque and misleading net names."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/i2c-who-answered/scripts"))

from whoanswered.topology import TopologyError, extract, load_netlist


def fixture():
    def ic(ref, part, **pins):
        return {"props": {"Designator": ref, "Manufacturer Part": part},
                "pinInfoMap": {n: {"name": k, "net": v} for n, (k, v) in enumerate(pins.items())}}

    return {"components": {
        "cpu": ic("U31", "STM32F103C8T6", PB6="c", PB7="d"),
        "mux": ic("IC8", "TCA9548APWR", SCL="c", SDA="d", GND="neg", VCC="pos",
                  RESET="pos", A0="pos", A1="neg", A2="pos",
                  SC2="CH0_C", SD2="CH0_D", SC7="q", SD7="r"),
        "a": ic("IC5", "TMP102AIDRLR", SCL="q", SDA="r", GND="lo", ADD0="lo", **{"V+": "hi"}),
        "b": ic("IC2", "TMP102", SCL="CH0_C", SDA="CH0_D", GND="neg", ADD0="neg", **{"V+": "pos"}),
    }}


def change(doc, comp, pin, value):
    for p in doc["components"][comp]["pinInfoMap"].values():
        if p["name"] == pin:
            p["net"] = value
            return
    raise AssertionError(pin)


class TopologyTests(unittest.TestCase):
    def test_opaque_buses_and_nondefault_address(self):
        top = extract(fixture())
        self.assertEqual(top["mux"]["address"], 0x75)
        self.assertEqual([(s["ref"], s["channel"]) for s in top["sensors"]], [("IC2", 2), ("IC5", 7)])
        self.assertEqual(top["mcu"]["sda"], "PB7")

    def test_f103_only_accepts_i2c1_pairs(self):
        for scl, sda in [("PB8", "PB9"), ("PB10", "PB11")]:
            doc = fixture()
            pins = doc["components"]["cpu"]["pinInfoMap"]
            pins[0]["name"], pins[1]["name"] = scl, sda
            if scl == "PB8":
                self.assertEqual(extract(doc)["mcu"]["sda"], sda)
            else:
                with self.assertRaisesRegex(TopologyError, "I2C1"):
                    extract(doc)

    def test_all_four_straps(self):
        doc = fixture()
        for i, net in enumerate(["lo", "hi", "r", "q"]):
            change(doc, "a", "ADD0", net)
            self.assertEqual(extract(doc)["sensors"][1]["address"], 0x48 + i)

    def test_same_branch_preserves_both_responders(self):
        doc = fixture()
        change(doc, "b", "SDA", "r")
        change(doc, "b", "SCL", "q")
        self.assertEqual([s["channel"] for s in extract(doc)["sensors"]], [7, 7])

    def test_lists_and_pins(self):
        doc = fixture()
        doc["components"] = list(doc["components"].values())
        for c in doc["components"]:
            c["pins"] = list(c.pop("pinInfoMap").values())
        self.assertEqual(extract(doc)["mux"]["ref"], "IC8")

    def test_refuse_incomplete_or_ambiguous_evidence(self):
        for comp, pin, value in [
            ("cpu", "PB7", "c"), ("mux", "RESET", "neg"), ("mux", "SC7", "CH0_C"),
            ("mux", "A1", "unknown"), ("mux", "A2", ""), ("mux", "SC2", ""),
            ("mux", "SD7", "q"), ("mux", "SDA", "neg"), ("b", "SDA", "r"),
            ("a", "SCL", "r"), ("a", "ADD0", "via-resistor"), ("a", "V+", "lo")
        ]:
            with self.subTest(comp=comp, pin=pin, value=value), self.assertRaises(TopologyError):
                doc = fixture()
                change(doc, comp, pin, value)
                extract(doc)

    def test_reject_conflicting_rails_across_all_branches(self):
        for comp, pin, net in [("a", "V+", "c"), ("a", "V+", "CH0_D"),
                               ("a", "V+", "neg"), ("mux", "RESET", "r")]:
            with self.subTest(comp=comp, pin=pin, net=net), self.assertRaises(TopologyError):
                doc = fixture()
                change(doc, comp, pin, net)
                extract(doc)
        for comp, name, net in [("cpu", "VSS_2", "q"), ("cpu", "VDDA", "d"), ("b", "ALERT", "r")]:
            doc = fixture()
            doc["components"][comp]["pinInfoMap"][88] = {"name": name, "net": net}
            with self.subTest(name=name), self.assertRaises(TopologyError):
                extract(doc)

    def test_duplicate_ref_or_json_key(self):
        doc = fixture()
        doc["components"]["a"]["props"]["Designator"] = "ic2"
        with self.assertRaises(TopologyError):
            extract(doc)
        for bad in (b'{"components":[],"components":{}}', b"corrupt", b"[]", b"{}"):
            with self.assertRaises(TopologyError):
                load_netlist(bad)
