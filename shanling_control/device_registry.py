"""Supported-device registry and permission-free sysfs discovery."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from . import USB_VENDOR_ID
from .device_model import DetectedDevice, DeviceProfile

SYSFS_USB_ROOT = Path("/sys/bus/usb/devices")


def _normalise_name(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


PROFILES: tuple[DeviceProfile, ...] = (
    DeviceProfile(
        "ua1",
        "Shanling UA1",
        (0x302F,),
        ("Shanling UA1", "UA1"),
        "ua1",
        "Vendor control (C7 A5)",
        "The firmware does not expose a full settings readback; values are cached locally.",
        experimental=True,
    ),
    DeviceProfile(
        "ua1-pro",
        "Shanling UA1 Pro",
        (0x302E,),
        ("Shanling UA1 Pro", "UA1 Pro"),
        "ua1-pro",
        "Vendor control (C7 A5)",
        "The firmware does not expose a full settings readback; values are cached locally.",
        experimental=True,
    ),
    DeviceProfile(
        "ua1-ii",
        "Shanling UA1 II",
        (0x3033,),
        ("Shanling UA1 II", "UA1 II", "UA1 2nd Gen"),
        "ua1-ii",
        "Bulk control (41-byte protocol)",
        experimental=True,
    ),
    DeviceProfile(
        "ua2",
        "Shanling UA2",
        (0x303F,),
        ("Shanling UA2", "UA2"),
        "ua2",
        "Vendor control (C7 A5)",
        experimental=True,
    ),
    DeviceProfile(
        "ua3",
        "Shanling UA3",
        (0x302B,),
        ("Shanling UA3", "UA3"),
        "ua3-new",
        "Vendor control (C7 A3)",
        experimental=True,
    ),
    DeviceProfile(
        "ua4",
        "Shanling UA4",
        (0x3026,),
        ("Shanling UA4", "UA4"),
        "ua4",
        "Vendor control (C7 A3)",
    ),
    DeviceProfile(
        "ua5",
        "Shanling UA5",
        (0x302D,),
        ("Shanling UA5", "UA5"),
        "ua5-auto",
        "Vendor control (auto-detected revision)",
        experimental=True,
    ),
    DeviceProfile(
        "ua6",
        "Shanling UA6",
        (0x303A,),
        ("Shanling UA6", "UA6"),
        "ua6",
        "Bulk control (41-byte protocol)",
        experimental=True,
    ),
    DeviceProfile(
        "ua6-ii",
        "Shanling UA6 II",
        (0x3039,),
        ("Shanling UA6 II", "UA6 II"),
        "ua6-ii",
        "Bulk control (41-byte protocol)",
        experimental=True,
    ),
    DeviceProfile(
        "ua-mini",
        "Shanling UA Mini",
        (0x3025, 0x3024),
        ("Shanling UA Mini", "UA Mini", "UA-Mini"),
        "ua-mini",
        "HID feature/interrupt protocol",
        experimental=True,
    ),
    DeviceProfile(
        "h0",
        "Shanling H0",
        (0x301F,),
        ("Shanling H0", "H0"),
        "h0",
        "Bulk control (8-byte protocol)",
        experimental=True,
    ),
    DeviceProfile(
        "h7",
        "Shanling H7",
        (0x301F,),
        ("Shanling H7", "H7"),
        "h7",
        "Bulk control (8-byte protocol)",
        experimental=True,
    ),
    DeviceProfile(
        "eh3",
        "Shanling EH3",
        (0x301F,),
        ("Shanling EH3", "EH3"),
        "eh3",
        "Bulk control (8-byte protocol)",
        experimental=True,
    ),
    # Devices routed by Eddict Player through the same UA3-new manager.
    DeviceProfile(
        "ua1-plus",
        "Shanling UA1 Plus",
        (0x3027,),
        ("Shanling UA1 Plus", "UA1 Plus"),
        "ua1-plus",
        "Vendor control (C7 A3)",
        experimental=True,
    ),
    DeviceProfile(
        "ua1s",
        "Shanling UA1s",
        (0x301F,),
        ("Shanling UA1s", "UA1s", "UA1S"),
        "ua1s",
        "Vendor control (C7 A3)",
        experimental=True,
    ),
    DeviceProfile(
        "ua2-plus",
        "Shanling UA2 Plus",
        (0x3028,),
        ("Shanling UA2 Plus", "UA2 Plus"),
        "ua2-plus",
        "Vendor control (C7 A3)",
        experimental=True,
    ),
)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_hex(path: Path) -> int | None:
    value = _read_text(path)
    try:
        return int(value, 16)
    except ValueError:
        return None


def _read_decimal(path: Path) -> int | None:
    value = _read_text(path)
    try:
        return int(value, 10)
    except ValueError:
        return None


AMBIGUOUS_PRODUCT_IDS = {0x301F, 0x3024}


def _name_matches(profile: DeviceProfile, product_name: str) -> bool:
    name = _normalise_name(product_name)
    if not name:
        return False
    for candidate in profile.product_names:
        expected = _normalise_name(candidate)
        if name == expected or name.endswith(" " + expected):
            return True
    return False


def match_profile(product_id: int, product_name: str) -> DeviceProfile | None:
    candidates = [profile for profile in PROFILES if product_id in profile.product_ids]
    if not candidates:
        return None

    # Most products have a unique PID and can be identified even when a
    # firmware revision exposes a shortened or localized product string. PIDs
    # 301F and 3024 are reused, so those require a matching model name.
    if len(candidates) == 1 and product_id not in AMBIGUOUS_PRODUCT_IDS:
        return candidates[0]

    for profile in candidates:
        if _name_matches(profile, product_name):
            return profile
    return None


def discover_supported_devices(
    root: Path = SYSFS_USB_ROOT,
) -> list[DetectedDevice]:
    """Return every attached supported Shanling device, without opening USB."""

    try:
        entries: Iterable[Path] = root.iterdir()
    except OSError:
        return []

    devices: list[DetectedDevice] = []
    for entry in entries:
        vendor_id = _read_hex(entry / "idVendor")
        product_id = _read_hex(entry / "idProduct")
        if vendor_id != USB_VENDOR_ID or product_id is None:
            continue
        bus = _read_decimal(entry / "busnum")
        address = _read_decimal(entry / "devnum")
        if bus is None or address is None:
            continue
        product = _read_text(entry / "product")
        profile = match_profile(product_id, product)
        if profile is None:
            continue
        devices.append(
            DetectedDevice(
                profile=profile,
                vendor_id=vendor_id,
                product_id=product_id,
                bus=bus,
                address=address,
                product=product or profile.display_name,
                manufacturer=_read_text(entry / "manufacturer"),
                serial=_read_text(entry / "serial"),
                sysfs_name=entry.name,
            )
        )
    return sorted(devices, key=lambda device: (device.bus, device.address, device.label))


def supported_device_summary() -> tuple[str, ...]:
    return tuple(profile.display_name for profile in PROFILES)
