from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from shanling_control import USB_VENDOR_ID
from shanling_control.device_registry import PROFILES, discover_supported_devices, match_profile


class RegistryTests(unittest.TestCase):
    def test_every_requested_family_is_registered(self) -> None:
        keys = {profile.key for profile in PROFILES}
        expected = {
            "ua1", "ua1-pro", "ua1-ii", "ua2", "ua3", "ua4", "ua5",
            "ua6", "ua6-ii", "ua-mini", "h0", "h7", "eh3",
            "ua1-plus", "ua1s", "ua2-plus",
        }
        self.assertTrue(expected <= keys)

    def test_unverified_profiles_are_marked_experimental(self) -> None:
        for profile in PROFILES:
            self.assertEqual(profile.experimental, profile.key != "ua4", profile.key)

    def test_unique_pid_does_not_depend_on_firmware_product_string(self) -> None:
        self.assertEqual(match_profile(0x3026, "UA4 USB DAC").key, "ua4")

    def test_shared_pid_requires_model_name(self) -> None:
        self.assertEqual(match_profile(0x301F, "Shanling H7").key, "h7")
        self.assertEqual(match_profile(0x301F, "UA1s").key, "ua1s")
        self.assertIsNone(match_profile(0x301F, "Unknown Shanling product"))

    def test_sysfs_discovery_returns_multiple_devices(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixtures = (
                ("6-1", 0x3026, "Shanling UA4", 6, 3),
                ("6-2", 0x301F, "Shanling H7", 6, 4),
            )
            for name, pid, product, bus, dev in fixtures:
                path = root / name
                path.mkdir()
                (path / "idVendor").write_text(f"{USB_VENDOR_ID:04x}\n")
                (path / "idProduct").write_text(f"{pid:04x}\n")
                (path / "product").write_text(product)
                (path / "manufacturer").write_text("Shanling")
                (path / "serial").write_text(name)
                (path / "busnum").write_text(str(bus))
                (path / "devnum").write_text(str(dev))
            found = discover_supported_devices(root)
            self.assertEqual([device.profile.key for device in found], ["ua4", "h7"])
            self.assertEqual(found[1].node, "/dev/bus/usb/006/004")


if __name__ == "__main__":
    unittest.main()
