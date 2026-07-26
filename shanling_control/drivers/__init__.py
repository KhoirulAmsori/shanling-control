"""Capability-based drivers, one module per recovered protocol family."""

from __future__ import annotations

from typing import Final

from ..device_model import DetectedDevice, DeviceProtocolError
from .base import EH3_FILTERS, UA1S_FILTERS, UA4_FILTERS, DeviceDriver, StateCache
from .bulk8 import PLAY_MODES, EH3Driver, EightByteBulkDriver, H0Driver, H7Driver
from .bulk41 import (
    Packet41Driver,
    UA1IIDriver,
    UA6BaseDriver,
    UA6Driver,
    UA6IIDriver,
    _packet41,
)
from .c7a3 import (
    UA1PlusDriver,
    UA1sDriver,
    UA2PlusDriver,
    UA3NewDriver,
    UA4Driver,
)
from .c7a5 import UA1BaseDriver, UA1Driver, UA1ProDriver, UA2Driver
from .hid_mini import UAMiniDriver
from .ua5 import UA5AutoDriver, UA5NewDriver, UA5OldDriver

__all__ = [
    "DRIVER_CLASSES",
    "EH3_FILTERS",
    "PLAY_MODES",
    "UA1S_FILTERS",
    "UA4_FILTERS",
    "DeviceDriver",
    "EH3Driver",
    "EightByteBulkDriver",
    "H0Driver",
    "H7Driver",
    "Packet41Driver",
    "StateCache",
    "UA1BaseDriver",
    "UA1Driver",
    "UA1IIDriver",
    "UA1PlusDriver",
    "UA1ProDriver",
    "UA1sDriver",
    "UA2Driver",
    "UA2PlusDriver",
    "UA3NewDriver",
    "UA4Driver",
    "UA5AutoDriver",
    "UA5NewDriver",
    "UA5OldDriver",
    "UA6BaseDriver",
    "UA6Driver",
    "UA6IIDriver",
    "UAMiniDriver",
    "_packet41",
    "create_driver",
]

DRIVER_CLASSES: Final[dict[str, type[DeviceDriver]]] = {
    "ua1": UA1Driver,
    "ua1-pro": UA1ProDriver,
    "ua1-ii": UA1IIDriver,
    "ua2": UA2Driver,
    "ua3-new": UA3NewDriver,
    "ua4": UA4Driver,
    "ua5-auto": UA5AutoDriver,
    "ua6": UA6Driver,
    "ua6-ii": UA6IIDriver,
    "ua-mini": UAMiniDriver,
    "h0": H0Driver,
    "h7": H7Driver,
    "eh3": EH3Driver,
    "ua1-plus": UA1PlusDriver,
    "ua1s": UA1sDriver,
    "ua2-plus": UA2PlusDriver,
}


def create_driver(detected: DetectedDevice) -> DeviceDriver:
    try:
        driver_class = DRIVER_CLASSES[detected.profile.driver_key]
    except KeyError as error:
        raise DeviceProtocolError(
            f"No driver is registered for {detected.profile.display_name}"
        ) from error
    return driver_class(detected)
