#!/usr/bin/env python3
"""Generate gettext marker calls for capability data stored outside `_()` calls."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    import usb.core  # noqa: F401
except ModuleNotFoundError:
    # Translation maintenance should not require a working libusb runtime.
    from tests._usb_stub import install

    install()

from shanling_control.device_model import DetectedDevice  # noqa: E402
from shanling_control.device_registry import PROFILES  # noqa: E402
from shanling_control.drivers import create_driver  # noqa: E402


def fake_device(profile):
    return DetectedDevice(
        profile=profile,
        vendor_id=0x20B1,
        product_id=profile.product_ids[0],
        bus=1,
        address=1,
        product=profile.display_name,
        manufacturer="Shanling",
        serial="catalog",
        sysfs_name="1-1",
    )


def main() -> int:
    strings: set[str] = set()
    for profile in PROFILES:
        strings.update((profile.transport_label, profile.notes))
        driver = create_driver(fake_device(profile))
        try:
            for spec in driver.settings:
                strings.update((spec.title, spec.group, spec.description, spec.unit))
                strings.update(choice.label for choice in spec.choices)
        finally:
            driver.close()

    strings.discard("")
    destination = ROOT / "shanling_control" / "translation_catalog.py"
    lines = [
        '"""Generated gettext markers for data-driven UI strings. Do not edit."""',
        "",
        "# This file is not imported at runtime. It lets gettext/Babel discover",
        "# labels that are translated only when the GTK widgets are constructed.",
        "def catalog_strings(_):",
    ]
    for value in sorted(strings, key=str.casefold):
        marker = f"    _({value!r})"
        if len(marker) <= 96:
            lines.append(marker)
        else:
            lines.append("    _(")
            for start in range(0, len(value), 72):
                lines.append(f"        {value[start:start + 72]!r}")
            lines.append("    )")
    lines.append("")
    destination.write_text("\n".join(lines), encoding="utf-8")
    print(f"Updated {destination.relative_to(ROOT)} with {len(strings)} strings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
