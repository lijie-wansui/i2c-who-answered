import unittest

from test_topology import fixture, extract
from whoanswered.bus import Bus, Conditions, exhaustive, temperature_bytes


def transaction(addr=0x90, op="mem_read", data=None, step=0, **kwargs):
    t = dict(op=op, address=addr, step=step, data=data or [], size=2, reg=0,
             reg_size=1, file="f.c", func="read", line=19)
    t.update(kwargs)
    return t


def select(mask, step=0):
    return transaction(0xEA, "tx", [mask], step, reg=None, size=1, reg_size=0)


class BusTests(unittest.TestCase):
    def bus(self, **kwargs):
        return Bus(extract(fixture()), ["IC2", "IC5"], [0, 1], Conditions(**kwargs))

    def test_wrong_still_ack_even_equal_temperature(self):
        bus = self.bus(raw=(352, 352))
        self.assertEqual(bus.exchange(select(4))["status"], 0)
        for step in (0, 1):
            self.assertEqual(bus.exchange(transaction(step=step)), {"status": 0, "data": [22, 0]})
        case = bus.evaluate([{"status": 0, "raw": 352}] * 2)
        self.assertEqual(case["first_step"], 1)
        self.assertEqual(case["verdict"], "WRONG_DEVICE")
        self.assertEqual(case["events"][-1]["responders"], ["IC2"])

    def test_switch_control_and_nack(self):
        bus = self.bus(fail_select_step=1)
        self.assertEqual(bus.exchange(transaction())["status"], 1)
        self.assertEqual(bus.events[-1]["verdict"], "NO_ACK")
        self.assertEqual(bus.exchange(transaction(0xEA, "tx", [128, 4]))["status"], 0)
        self.assertEqual(bus.mask, 4)
        self.assertEqual(bus.exchange(select(128, 1))["status"], 1)
        self.assertEqual(bus.exchange(transaction(0xEA, "rx", step=1, size=1))["data"], [4])
        self.assertEqual(bus.mask, 4)

    def test_all_masks(self):
        for mask in range(256):
            with self.subTest(mask=mask):
                bus = self.bus()
                bus.exchange(select(mask))
                bus.exchange(transaction())
                self.assertEqual(bus.events[-1]["verdict"], {
                    0: "NO_ACK", 4: "PASS", 128: "WRONG_DEVICE", 132: "MULTIPLE"
                }[mask & 132])

    def test_signed_temperature_bytes(self):
        self.assertEqual(temperature_bytes(-400), [0xe7, 0])
        self.assertEqual(temperature_bytes(-1), [255, 240])
        self.assertEqual(temperature_bytes(419), [26, 48])

    def test_refuse_wrong_register_and_bad_address(self):
        bus = self.bus()
        bus.exchange(select(4))
        for t in [transaction(reg=2), transaction(reg_size=2), transaction(size=1),
                  transaction(op="mem_write"), transaction(op="tx", data=[1])]:
            bus.exchange(t)
            self.assertEqual(bus.events[-1]["verdict"], "UNSUPPORTED")
        for addr in (0x48, 0x75, 0x190):
            bus.exchange(transaction(addr))
            self.assertEqual(bus.events[-1]["verdict"], "INVALID_ADDRESS")

    def test_cannot_pass_by_returning_hal_ok_or_faking_temperature(self):
        for expected, bad in (("HAL_ERROR", 1), ("NO_READ", 0), ("DATA_MISMATCH", 0)):
            bus = self.bus()
            if expected == "DATA_MISMATCH":
                bus.exchange(select(4))
                bus.exchange(transaction())
            case = bus.evaluate([{"status": bad, "raw": 0}] * 2)
            self.assertEqual(case["verdict"], expected)

    def test_pointer_write_and_read(self):
        bus = self.bus()
        for step, mask in enumerate([4, 128]):
            bus.exchange(select(mask, step))
            bus.exchange(transaction(op="tx", step=step, data=[0]))
            bus.exchange(transaction(op="rx", step=step))
        self.assertEqual(bus.evaluate([{"status": 0, "raw": r} for r in (360, 419)])["verdict"], "PASS")

    def test_exhaustive(self):
        self.assertEqual(len({tuple(q) for q in exhaustive()}), 30)
