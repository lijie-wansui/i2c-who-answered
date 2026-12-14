"""Trace the selected ICs through JLCEDA Pro pin connections.

No channel number or logical side is inferred from a net label. Rails are
identified by connectivity to the part's own supply pins. Refuse partial graphs.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re


class TopologyError(ValueError):
    """The netlist cannot establish an unambiguous supported circuit."""


def _unique(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise TopologyError(f"网表出现重复键 {key!r}")
        obj[key] = value
    return obj


def load_netlist(raw: bytes) -> dict:
    try:
        document = json.loads(raw, object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise TopologyError(f"需要嘉立创 JLCEDA JSON 网表，无法解析输入 ({exc})") from exc
    if not isinstance(document, dict) or not isinstance(document.get("components"), (dict, list)):
        raise TopologyError("缺少 components。请从原理图导出 JLCEDA 格式网表 (.enet)。")
    return document


@dataclass
class _Part:
    ref: str
    name: str
    pins: dict[str, tuple[str, str]]

    def net(self, pin: str, *, required: bool = True) -> str:
        net = self.pins.get(pin, ("", ""))[1]
        if not net and required:
            raise TopologyError(f"{self.ref}.{pin} 未连接或网表缺少该引脚")
        return net

    def supply(self, positive: str) -> tuple[str, str]:
        ground, vcc = self.net("GND"), self.net(positive)
        if ground == vcc:
            raise TopologyError(f"{self.ref} 的供电与 GND 位于同一网络，无法判断地址")
        return ground, vcc

    def address_index(self, pin: str, choices: tuple[str, ...]) -> int:
        actual = self.net(pin)
        if actual not in choices:
            raise TopologyError(f"{self.ref}.{pin} 接 {actual!r}，无法确定地址。需要明确的直接接线。")
        return choices.index(actual)

    def info(self) -> dict:
        return {"ref": self.ref, "part": self.name}


def _parts(doc: dict):
    components = doc["components"]
    parts = components.values() if isinstance(components, dict) else components
    seen = set()
    for comp in parts:
        if not isinstance(comp, dict) or not isinstance(comp.get("props"), dict):
            raise TopologyError("components 中有元件缺少 props")
        props = comp["props"]
        part = next((v.strip() for k in ("Manufacturer Part", "MPN", "Name", "Value")
                     if isinstance((v := props.get(k)), str) and v.strip()
                     and not v.strip().startswith("=")), "")
        ref = props.get("Designator", "")
        if not isinstance(ref, str):
            raise TopologyError("Designator 必须是文本")
        ref = ref.strip()
        if ref:
            if ref.casefold() in seen:
                raise TopologyError(f"网表中出现重复位号 {ref}")
            seen.add(ref.casefold())
        if not re.match(r"^(?:TCA9548A|TMP102|STM32)", part, re.I):
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", ref):
            raise TopologyError(f"{part} 缺少有效位号")
        raw = comp.get("pinInfoMap", comp.get("pins"))
        if not isinstance(raw, (dict, list)):
            raise TopologyError(f"{ref} 缺少 pinInfoMap 或 pins")
        pins = {}
        for p in (raw.values() if isinstance(raw, dict) else raw):
            if not isinstance(p, dict) or not isinstance(p.get("name"), str):
                raise TopologyError(f"{ref} 的引脚不含名称")
            name = p["name"].strip().upper()
            net = p.get("net") or ""
            if not isinstance(net, str):
                raise TopologyError(f"{ref}.{name} 的网络标识无效")
            if name in pins and pins[name][1] != net:
                raise TopologyError(f"{ref}.{name} 同名引脚连到了不同的网络")
            pins[name] = (str(p.get("number", "")), net)
        yield _Part(ref, part, pins)


def extract(doc: dict) -> dict:
    """Build a graph for one upstream MCU, one TCA9548A and downstream TMP102s."""
    devices = list(_parts(doc))

    def find(prefix):
        return [d for d in devices if d.name.upper().startswith(prefix)]

    def one(prefix):
        matches = find(prefix)
        if len(matches) != 1:
            raise TopologyError(f"需要恰好一颗 {prefix}，检测到 {len(matches)} 颗")
        return matches[0]

    cpu, switch = one("STM32"), one("TCA9548A")
    sensors = sorted(find("TMP102"), key=lambda s: s.ref)
    if len(sensors) < 2:
        raise TopologyError("仅支持至少两颗 TMP102 的测点工程")
    rails = switch.supply("VCC")
    reset = next((switch.net(p, required=False) for p in ("RESET#", "RESET", "NRESET")
                  if p in switch.pins), "")
    if reset == rails[0]:
        raise TopologyError(f"{switch.ref}.RESET 直接接地，开关保持复位，无法按选通写入推断")
    mux_addr = 0x70 | sum(switch.address_index(f"A{i}", rails) << i for i in range(3))
    upstream = (switch.net("SDA"), switch.net("SCL"))
    if len(set(upstream + rails)) != 4:
        raise TopologyError(f"{switch.ref} 上游 SDA、SCL 与电源网络必须分开")

    def gpio(net):
        hits = [k for k, (_, n) in cpu.pins.items() if n == net and re.match(r"^P[A-K]\d+", k)]
        if len(hits) != 1:
            raise TopologyError(f"网络 {net} 在 {cpu.ref} 上有 {len(hits)} 个候选 GPIO，无法唯一追踪")
        return hits[0]

    pins = (gpio(upstream[0]), gpio(upstream[1]))
    if cpu.name.upper().startswith("STM32F103") and pins not in (
        ("PB7", "PB6"), ("PB9", "PB8")
    ):
        raise TopologyError(f"{cpu.ref} SDA/SCL 对应 {pins}，不符合 STM32F103 的 I2C1 引脚对")
    mcu = dict(cpu.info(), sda=pins[0], scl=pins[1])
    mux = dict(switch.info(), address=mux_addr, sda=upstream[0], scl=upstream[1],
               straps={f"A{i}": switch.net(f"A{i}") for i in range(3)})
    branches = {}
    used = set(upstream + rails)
    for channel in range(8):
        data = switch.net(f"SD{channel}", required=False)
        clock = switch.net(f"SC{channel}", required=False)
        if not data and not clock:
            continue
        if not data or not clock:
            raise TopologyError(f"{switch.ref} CH{channel} 仅有一根信号线")
        if data == clock or data in used or clock in used:
            raise TopologyError(f"{switch.ref} CH{channel} 网络短接或与其他支路重合")
        used.update((data, clock))
        branches[data, clock] = channel
    # Power rails need not share a name across parts. They must never double
    # as a bus line, including lines on the *other* branch or the upstream bus.
    signals = used.difference(rails)
    grounds, positive = {rails[0]}, {rails[1]}
    for pin, (_, net) in cpu.pins.items():
        if net and re.fullmatch(r"VSS(?:A|_?\d+)?", pin):
            grounds.add(net)
        if net and re.fullmatch(r"VDD(?:A|_?\d+)?|VBAT", pin):
            positive.add(net)
    nodes = []
    for sensor in sensors:
        data, clock = sensor.net("SDA"), sensor.net("SCL")
        channel = branches.get((data, clock))
        if channel is None:
            raise TopologyError(f"{sensor.ref} 的 SDA={data} 与 SCL={clock} 未同时接到 {switch.ref} 的同一通道")
        power = sensor.supply("V+")
        grounds.add(power[0])
        positive.add(power[1])
        if sensor.net("ALERT", required=False) in signals:
            raise TopologyError(f"{sensor.ref}.ALERT 与总线信号线重合")
        addr = 0x48 + sensor.address_index("ADD0", power + (data, clock))
        nodes.append(dict(sensor.info(), address=addr, channel=channel, sda=data,
                          scl=clock, add0=sensor.net("ADD0")))

    if signals & (grounds | positive):
        raise TopologyError("总线信号线与器件供电或地网络重合")
    if grounds & positive:
        raise TopologyError("电源与地网络重合，无法判断地址脚电平")
    if reset in signals | grounds:
        raise TopologyError(f"{switch.ref}.RESET 与总线或地网络重合，无法确认开关状态")

    return {"mcu": mcu, "mux": mux, "sensors": nodes}
