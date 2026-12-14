"""Synchronous, transaction-level I²C model. It does not emulate electrical timing."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product


SIDE = ("左", "右")
READ = ("mem_read", "rx")
OK, ERROR = 0, 1


def exhaustive(depth: int = 4) -> list[list[int]]:
    """Each sequence starts with a reset switch + fresh C static storage."""
    if not 1 <= depth <= 6:
        raise ValueError("穷举深度需在 1–6 之间")
    return [list(seq) for n in range(1, depth + 1) for seq in product(range(2), repeat=n)]


def temperature_bytes(raw: int) -> list[int]:
    if not isinstance(raw, int) or not -2048 <= raw <= 2047:
        raise ValueError("普通模式 TMP102 要求有符号 12 位数据")
    return [(raw >> 4) & 255, (raw << 4) & 255]


@dataclass(frozen=True)
class Conditions:
    # Fixture stimuli, never presented as observations from physical devices.
    raw: tuple[int, int] = (360, 419)
    # Inject once, on the first matching operation in the specified sample.
    fail_select_step: int | None = None
    fail_read_step: int | None = None


class Bus:
    def __init__(self, topology: dict, targets: list[str], sequence: list[int],
                 conditions: Conditions = Conditions()):
        self.topology = topology
        self.targets = targets
        self.sequence = sequence
        self.conditions = conditions
        self.mask = 0
        self.injected = set()
        self.events = []
        self.sensors = {s["ref"]: s for s in topology["sensors"]}
        if len(targets) != 2 or len(set(targets)) != 2 or not set(targets) <= self.sensors.keys():
            raise ValueError("请明确左右两个不同的传感器位号，且两者都必须出现在网表中")
        if not sequence or any(type(i) is not int or i not in (0, 1) for i in sequence):
            raise ValueError("采样顺序应为非空的 0/1 序列")
        self.values = dict.fromkeys(self.sensors, 320)
        self.values.update(zip(targets, conditions.raw))

    def exchange(self, transaction: dict) -> dict:
        """Complete one HAL call, with STOP at its end. Never use side to route."""
        op, hal_addr = transaction["op"], transaction["address"]
        step = transaction["step"]
        if not 0 <= step < len(self.sequence):
            raise ValueError("HAL 事件步号越界")
        expected = self.targets[self.sequence[step]]
        mux = self.topology["mux"]
        before = self.mask
        responders = []
        reply = []
        injected = None
        verdict, detail, status = "PASS", "", OK
        addr = hal_addr >> 1  # the STM32 HAL supplies the R/W bit
        if not 0 <= hal_addr <= 0xFF or hal_addr in {
            mux["address"], *(s["address"] for s in self.sensors.values())
        }:
            verdict, status = "INVALID_ADDRESS", ERROR
            detail = f"HAL 地址参数为 0x{hal_addr:X}，核对是否将 7 位地址左移一位"
        elif addr == mux["address"]:
            if op == "tx" and transaction["data"]:
                if step == self.conditions.fail_select_step and "select" not in self.injected:
                    injected = "select"
                    self.injected.add(injected)
                    verdict, status = "NO_ACK", ERROR
                    detail = "注入开关写入 NACK，保持上次通道状态"
                else:
                    responders = [mux["ref"]]
                    self.mask = transaction["data"][-1]
                    detail = f"写入完成后选通掩码为 0x{self.mask:02X}"
            elif op == "rx" and transaction["size"] == 1:
                responders = [mux["ref"]]
                reply = [self.mask]
                detail = "读取开关控制寄存器"
            else:
                verdict, status = "UNSUPPORTED", ERROR
                detail = "开关仅模拟一字节控制寄存器读取和主机选通写入"
        else:
            responders = [ref for ref, sensor in self.sensors.items()
                          if addr == sensor["address"] and self.mask & (1 << sensor["channel"])]
            if not responders:
                verdict, status = "NO_ACK", ERROR
                detail = f"掩码 0x{self.mask:02X} 下没有可见的 0x{addr:02X} 传感器"
            elif (op in READ and step == self.conditions.fail_read_step
                  and "read" not in self.injected and responders == [expected]):
                injected = "read"
                self.injected.add(injected)
                responders = []
                verdict, status = "NO_ACK", ERROR
                detail = f"注入 {expected} 读取 NACK，选通状态不变"
            elif not self._known_operation(transaction):
                verdict, status = "UNSUPPORTED", ERROR
                detail = "仅支持普通模式 TMP102 温度寄存器 0x00 的两字节读取或指针写入"
            else:
                if op in READ:
                    # Simultaneous responders can still ACK. The wired-AND is
                    # illustrative only and is never treated as a valid sample.
                    reply = [255, 255]
                    for ref in responders:
                        data = temperature_bytes(self.values[ref])
                        reply = [a & b for a, b in zip(reply, data)]
                if len(responders) > 1:
                    verdict = "MULTIPLE"
                    detail = "多颗同地址传感器可同时应答，数据不可信"
                elif responders != [expected]:
                    verdict = "WRONG_DEVICE"
                    ref = responders[0]
                    detail = (f"预期 {expected} (CH{self.sensors[expected]['channel']})，"
                              f"实际路径 {self.topology['mcu']['ref']} → {mux['ref']} "
                              f"CH{self.sensors[ref]['channel']} → {ref}")
                else:
                    detail = f"{expected} 是唯一可应答的传感器"
        event = dict(transaction, mask_before=before, mask=self.mask, expected=expected,
                     responders=responders, status=status, reply=reply, verdict=verdict, detail=detail)
        if injected:
            event["injected"] = injected
        self.events.append(event)
        return {"status": status, "data": reply}

    @staticmethod
    def _known_operation(t: dict) -> bool:
        if t["op"] == "tx":
            return t["data"] == [0]
        if t["op"] == "mem_read":
            return t["size"] == 2 and t["reg"] == 0 and t.get("reg_size", 1) == 1
        return t["op"] == "rx" and t["size"] == 2

    def evaluate(self, results: list[dict]) -> dict:
        if len(results) != len(self.sequence):
            raise ValueError("C 函数返回次数与采样顺序不一致")
        calls = []
        for step, (side, result) in enumerate(zip(self.sequence, results)):
            expected = self.targets[side]
            events = [e for e in self.events if e["step"] == step]
            fault = next((e for e in events if e["verdict"] != "PASS"), None)
            reads = [e for e in events if e["op"] in READ and e["responders"] == [expected]]
            if fault:
                verdict, detail = fault["verdict"], fault["detail"]
            elif result["status"] != OK:
                verdict, detail = "HAL_ERROR", f"采集函数返回状态 {result['status']}"
            elif not reads:
                verdict, detail = "NO_READ", "采集函数返回成功，但没有读取目标传感器"
            elif result["raw"] != self.values[expected]:
                verdict, detail = "DATA_MISMATCH", "读到正确器件，但 C 解码返回值与模拟温度不符"
            else:
                verdict, detail = "PASS", "路径与温度返回值一致"
            calls.append(dict(result, expected=expected, verdict=verdict, detail=detail))
        first = next((i for i, call in enumerate(calls) if call["verdict"] != "PASS"), None)
        return {
            "name": " → ".join(SIDE[i] for i in self.sequence), "sequence": self.sequence,
            "verdict": "PASS" if first is None else calls[first]["verdict"],
            "first_step": first, "events": self.events, "results": calls,
        }


def replay(firmware, topology, targets, sequences, conditions=Conditions()) -> list[dict]:
    cases = []
    for sequence in sequences:
        bus = Bus(topology, targets, sequence, conditions)
        cases.append(bus.evaluate(firmware.run(sequence, bus.exchange)))
    return cases
