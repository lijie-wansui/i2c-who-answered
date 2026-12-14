"""Independent synthetic wiring sweep. No C runs, models or EDA sessions."""
from __future__ import annotations

from itertools import permutations, product
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/i2c-who-answered/scripts"))
from whoanswered.bus import Bus, temperature_bytes
from whoanswered.topology import extract


def wiring(mux, channels, offsets):
    """Construct a tiny pin table, with labels deliberately unrelated to the channels."""
    def part(ref, model, **pins):
        return {"props": {"Designator": ref, "Manufacturer Part": model},
                "pins": [{"name": pin, "net": net} for pin, net in reversed(list(pins.items()))]}

    rails = ("zero", "high")
    wires = {f"A{i}": rails[mux >> i & 1] for i in range(3)}
    sensors = []
    for i, (channel, offset) in enumerate(zip(channels, offsets)):
        data, clock = (("aa", "bb"), ("cc", "dd"))[i]
        wires[f"SD{channel}"], wires[f"SC{channel}"] = data, clock
        sensors.append(part(("TH83", "TH17")[i], "TMP102AIDRLR", GND=rails[0],
                            SDA=data, SCL=clock, ADD0=(*rails, data, clock)[offset], **{"V+": rails[1]}))
    return {"components": [
        *sensors, part("D33", "TCA9548APWR", VCC=rails[1], GND=rails[0], SCL="yy", SDA="xx", **wires),
        part("U77", "STM32F103C8T6", PB6="yy", PB7="xx")]}


def sweep():
    # The expected values below are computed from the chosen parameters,
    # never from the extracted branch or the actual transaction result.
    n = probes = 0
    for mux, channels, offsets in product(range(8), permutations(range(8), 2),
                                          product(range(4), repeat=2)):
        top = extract(wiring(mux, channels, offsets))
        target = ["TH83", "TH17"]
        adc = Bus(top, target, [0, 1])
        addresses = [0x48 + k for k in offsets]
        masks = [1 << ch for ch in channels]
        for side in range(2):
            same = offsets[0] == offsets[1]
            for mask, verdict in (
                (masks[side], "PASS"),
                (masks[1 - side], "WRONG_DEVICE" if same else "NO_ACK"),
                (masks[0] | masks[1], "MULTIPLE" if same else "PASS"),
                (0, "NO_ACK"),
            ):
                ack = adc.exchange(dict(step=side, op="tx", address=(0x70 + mux) * 2,
                                        data=[mask], size=1))
                answer = adc.exchange(dict(step=side, op="mem_read", address=addresses[side] * 2,
                                           reg=0, reg_size=1, size=2, data=[]))
                event = adc.events[-1]
                if (ack["status"] or event["verdict"] != verdict
                        or answer["status"] != int(verdict == "NO_ACK")
                        or (verdict == "PASS" and event["responders"] != [target[side]])):
                    raise AssertionError((mux, channels, offsets, mask, side, verdict, event))
                probes += 1
        n += 1
    for value in range(-2048, 2048):
        if bytes(temperature_bytes(value)) != (16 * value).to_bytes(2, "big", signed=True):
            raise AssertionError(value)
    if (n, probes) != (7168, 57344):
        raise AssertionError((n, probes))
    print(f"PASS synthetic: {n} pin tables, {probes} read decisions, 4096 normal-mode codes")


if __name__ == "__main__":
    sweep()
