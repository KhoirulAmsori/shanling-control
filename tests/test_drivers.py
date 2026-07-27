from __future__ import annotations

import ast
import unittest
from collections import deque
from pathlib import Path

from tests._usb_stub import install

install()

from shanling_control.device_model import DetectedDevice, DeviceProfile  # noqa: E402
from shanling_control.device_registry import PROFILES  # noqa: E402
from shanling_control.drivers import (  # noqa: E402
    DRIVER_CLASSES,
    EH3_FILTERS,
    PLAY_MODES,
    UA1S_FILTERS,
    UA4_FILTERS,
    EH3Driver,
    H0Driver,
    H7Driver,
    UA1IIDriver,
    UA2Driver,
    UA3NewDriver,
    UA4Driver,
    UA5NewDriver,
    UA5OldDriver,
    UA6Driver,
    UA6IIDriver,
    UAMiniDriver,
    _packet41,
    create_driver,
)


def detected(profile: DeviceProfile) -> DetectedDevice:
    return DetectedDevice(
        profile=profile,
        vendor_id=0x20B1,
        product_id=profile.product_ids[0],
        bus=6,
        address=3,
        product=profile.display_name,
        manufacturer="Shanling",
        serial="test",
        sysfs_name="6-1",
    )


class FakeUA4Transport:
    def __init__(self, reads: list[bytes], exchanges: list[bytes] | None = None):
        self.reads = deque(reads)
        self.exchanges = deque(exchanges or [])
        self.writes: list[bytes] = []

    def write_control(self, payload: bytes) -> None:
        self.writes.append(payload)

    def read_control(self, _length: int) -> bytes:
        return self.reads.popleft()

    def exchange(self, payload: bytes, _length: int) -> bytes:
        self.writes.append(payload)
        return self.exchanges.popleft()

    def send_only(self, payload: bytes) -> None:
        self.writes.append(payload)

    def close(self) -> None:
        pass


class FakeBulkTransport:
    def __init__(self, frames: list[bytes]):
        self.frames = deque(frames)
        self.writes: list[bytes] = []

    def write(self, payload: bytes) -> None:
        self.writes.append(payload)

    def read(self, _length: int) -> bytes:
        return self.frames.popleft()

    def exchange(self, payload: bytes, _length: int) -> bytes:
        self.writes.append(payload)
        return self.frames.popleft()

    def close(self) -> None:
        pass


class DriverTests(unittest.TestCase):
    def profile(self, key: str) -> DeviceProfile:
        return next(profile for profile in PROFILES if profile.key == key)

    def test_translation_catalog_covers_capability_labels(self) -> None:
        root = Path(__file__).resolve().parents[1]
        catalog = root / "shanling_control" / "translation_catalog.py"
        tree = ast.parse(catalog.read_text(encoding="utf-8"))
        catalog = {
            node.args[0].value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        }
        for profile in PROFILES:
            for value in (profile.transport_label, profile.notes):
                if value:
                    self.assertIn(value, catalog)
            instance = create_driver(detected(profile))
            try:
                for spec in instance.settings:
                    for value in (spec.title, spec.group, spec.description, spec.unit):
                        if value:
                            self.assertIn(value, catalog)
                    for choice in spec.choices:
                        self.assertIn(choice.label, catalog)
            finally:
                instance.close()

    def test_every_profile_has_a_factory_driver(self) -> None:
        for profile in PROFILES:
            self.assertIn(profile.driver_key, DRIVER_CLASSES)
            instance = create_driver(detected(profile))
            self.assertEqual(instance.detected.profile.key, profile.key)
            instance.close()

    def test_ua4_real_state_and_real_version_reply(self) -> None:
        driver = UA4Driver(detected(self.profile("ua4")))
        state = bytes.fromhex("00 23 01 03 00 00 05 1e 00 00 04 04")
        version = bytes.fromhex("00 ff ff 01 00 05 00 1e 00 00 04 04")
        driver.transport = FakeUA4Transport([state], [version])
        snapshot = driver.read_state()
        self.assertEqual(snapshot.values["volume"], 35)
        self.assertEqual(snapshot.values["balance"], 0)
        self.assertEqual(driver.query_version(), "01.00.05")

    def test_ua3_new_state_page(self) -> None:
        driver = UA3NewDriver(detected(self.profile("ua3")))
        frame = bytes((0, 48, 2, 1, 3, 0, 2, 5))
        driver.transport = FakeUA4Transport([], [frame])
        state = driver.read_state().values
        self.assertEqual(state["volume"], 48)
        self.assertEqual(state["balance"], -3)
        self.assertEqual(state["standby"], 2)
        self.assertEqual(state["key_config"], 5)

    def test_ua2_state_page(self) -> None:
        driver = UA2Driver(detected(self.profile("ua2")))
        # boot volume table value 255 maps to 0; attenuation 4 maps to volume 60.
        frame = bytes((0, 255, 4, 98, 192, 0, 3))
        driver.transport = FakeUA4Transport([], [frame])
        state = driver.read_state().values
        self.assertEqual(state["boot_volume"], 0)
        self.assertEqual(state["volume"], 60)
        self.assertEqual(state["gain"], 1)
        self.assertEqual(state["filter"], 5)
        self.assertEqual(state["balance"], -3)

    def test_ua5_new_and_old_state_pages(self) -> None:
        new_driver = UA5NewDriver(detected(self.profile("ua5")))
        frame = bytearray((0, 51, 3, 1, 0, 4, 0, 0, 1, 0, 1, 20, 0, 1, 1, 0))
        frame[15] = 255 - (sum(frame[:15]) & 0xFF)
        new_driver.transport = FakeUA4Transport([], [bytes(frame)])
        new_state = new_driver.read_state().values
        self.assertEqual(new_state["balance"], 4)
        self.assertEqual(new_state["screen_timeout"], 20)

        old_driver = UA5OldDriver(detected(self.profile("ua5")))
        first = bytes((0, 1, 2, 1, 0, 1, 0))
        second = bytes((0, 5, 0, 30, 1, 1, 44))
        old_driver.transport = FakeUA4Transport([], [first, second])
        old_state = old_driver.read_state().values
        self.assertEqual(old_state["balance"], -5)
        self.assertEqual(old_state["volume"], 44)

    def test_packet41_device_state_pages(self) -> None:
        ua1ii = UA1IIDriver(detected(self.profile("ua1-ii")))
        ua1ii.transport = FakeBulkTransport(
            [
                bytes((0, 0, 0, 32, 1, 2, 3, 0, 0)),
                bytes((0, 0, 0, 33, 40, 1, 2, 0xFD, 0)),
                bytes((0, 0, 0, 34, 7, 30, 2, 0, 0)),
                bytes((0, 0, 0, 35, 55, 0, 0, 0, 0)),
            ]
        )
        state = ua1ii.read_state()
        self.assertEqual(state.version, "01.02.03")
        self.assertEqual(state.values["balance"], -3)
        self.assertEqual(state.values["screen_offset"], 5)

        ua6 = UA6Driver(detected(self.profile("ua6")))
        ua6.transport = FakeBulkTransport(
            [
                bytes((0, 0, 0, 32, 1, 0, 5, 0, 0)),
                bytes((0, 0, 0, 33, 50, 1, 2, 4, 0)),
                bytes((0, 0, 0, 34, 0, 8, 2, 3, 0)),
                bytes((0, 0, 0, 35, 30, 1, 0, 2, 0)),
                bytes((0, 0, 0, 36, 0, 10, 11, 12, 0)),
            ]
        )
        state = ua6.read_state().values
        self.assertEqual(state["volume"], 50)
        self.assertEqual(state["balance"], 4)
        self.assertEqual((state["color_r"], state["color_g"], state["color_b"]), (10, 11, 12))

        ua6ii = UA6IIDriver(detected(self.profile("ua6-ii")))
        ua6ii.transport = FakeBulkTransport(
            [
                bytes((0, 0, 0, 32, 2, 0, 1, 0, 0)),
                bytes((0, 0, 0, 33, 49, 0, 1, 0, 0)),
                bytes((0, 0, 0, 34, 7, 15, 1, 2, 0)),
                bytes((0, 0, 0, 35, 1, 4, 0, 0, 0)),
                bytes((0, 0, 0, 36, 0, 0, 0, 0, 0)),
            ]
        )
        state = ua6ii.read_state().values
        self.assertEqual(state["theme"], 4)
        self.assertEqual(state["button_mode"], 2)

    def test_h0_state_pages(self) -> None:
        driver = H0Driver(detected(self.profile("h0")))
        audio = bytes((0, 0xF0, 42, 3, 1, 4, 0, 30))
        display = bytes((0, 0xF1, 7, 1, 0, 0, 0, 0))
        driver.transport = FakeBulkTransport([audio, display])
        state = driver.read_state().values
        self.assertEqual(state["volume"], 42)
        self.assertEqual(state["balance"], -4)
        self.assertEqual(state["brightness"], 7)

    def test_h7_state_pages_and_battery(self) -> None:
        driver = H7Driver(detected(self.profile("h7")))
        audio = bytes((0, 0xF0, 55, 2, 1, 0, 3, 2))
        system = bytes((0, 0xF1, 1, 0, 2, 8, 1, 0x51))
        driver.transport = FakeBulkTransport([audio, system])
        state = driver.read_state().values
        self.assertEqual(state["balance"], 3)
        self.assertEqual(state["battery_level"], "5")

    def test_eh3_state_pages(self) -> None:
        driver = EH3Driver(detected(self.profile("eh3")))
        audio = bytes((0, 0xF0, 60, 4, 2, 2, 0, 1))
        system = bytes((0, 0xF1, 3, 6, 9, 2, 4, 0))
        driver.transport = FakeBulkTransport([audio, system])
        state = driver.read_state().values
        self.assertEqual(state["balance"], -2)
        self.assertEqual(state["src"], 6)
        self.assertEqual(state["iis_mode"], 4)

    def test_model_specific_filter_and_playback_orders(self) -> None:
        self.assertEqual(
            [choice.label for choice in UA4_FILTERS],
            [
                "Minimum phase",
                "Linear phase apodizing",
                "Linear phase fast roll-off",
                "Linear phase fast roll-off, low ripple",
                "Linear phase slow roll-off",
                "Minimum phase fast roll-off",
                "Minimum phase slow roll-off",
                "Minimum phase dispersion",
            ],
        )
        self.assertEqual(
            [choice.label for choice in EH3_FILTERS],
            [
                "Minimum phase",
                "Linear phase apodizing",
                "Linear phase fast roll-off",
                "Linear phase slow roll-off",
                "Minimum phase fast roll-off",
                "Minimum phase slow roll-off",
                "Minimum phase dispersion",
            ],
        )
        self.assertEqual(
            [choice.label for choice in UA1S_FILTERS],
            ["Linear phase fast roll-off", "Hybrid fast roll-off"],
        )
        self.assertEqual(
            [choice.label for choice in PLAY_MODES],
            ["Sequential", "Single track", "Shuffle", "List loop"],
        )

    def test_ua_mini_volume_balance_round_trip(self) -> None:
        for gain in (0, 1):
            for volume in (0, 25, 50, 75, 100):
                for balance in (-12, -5, 0, 5, 12):
                    first, second = UAMiniDriver.encode_volume_balance(
                        volume, balance, gain
                    )
                    decoded_volume, decoded_balance = UAMiniDriver.decode_volume_balance(
                        first, second, gain
                    )
                    self.assertLessEqual(abs(decoded_volume - volume), 2)
                    if volume > 10:
                        self.assertLessEqual(abs(decoded_balance - balance), 1)

    def test_packet41_header_and_checksum(self) -> None:
        packet = _packet41(3, 7)
        self.assertEqual(len(packet), 41)
        self.assertEqual(packet[:7], bytes((1, 0xAA, 0x55, 0x10, 3, 7, 1)))
        expected = (~(sum(bytes((0,)) + packet[1:40]) & 0xFF)) & 0xFF
        self.assertEqual(packet[40], expected)


if __name__ == "__main__":
    unittest.main()
