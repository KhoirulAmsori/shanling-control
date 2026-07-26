"""Device drivers recovered from the Eddict Player USB control implementation.

Every driver is intentionally isolated behind the same capability model. The
GTK application therefore does not need model-specific branches, and newly
recovered devices can be added by registering another driver class.
"""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from pathlib import Path
from threading import RLock
from typing import ClassVar, Final

from ..device_model import (
    DetectedDevice,
    DeviceProtocolError,
    DeviceSnapshot,
    EnumChoice,
    SettingKind,
    SettingSpec,
)

# Common labels follow Eddict Player's order. Some ESS filter names differ by
# DAC generation; profiles can provide a shorter subset where appropriate.
ESS_FILTERS_8: Final[tuple[EnumChoice, ...]] = tuple(
    EnumChoice(index, label)
    for index, label in enumerate(
        (
            "Linear phase fast roll-off",
            "Linear phase slow roll-off",
            "Minimum phase fast roll-off",
            "Minimum phase slow roll-off",
            "Apodizing fast roll-off type 1",
            "Apodizing fast roll-off type 2",
            "Hybrid fast roll-off",
            "Brick-wall filter",
        )
    )
)
ESS_FILTERS_7: Final[tuple[EnumChoice, ...]] = tuple(
    EnumChoice(index, choice.label)
    for index, choice in enumerate(ESS_FILTERS_8[:5] + ESS_FILTERS_8[6:])
)
ESS_FILTERS_6: Final[tuple[EnumChoice, ...]] = tuple(
    EnumChoice(index, label)
    for index, label in enumerate(
        (
            "Linear phase fast roll-off",
            "Linear phase slow roll-off",
            "Minimum phase fast roll-off",
            "Minimum phase slow roll-off",
            "Apodizing fast roll-off",
            "Hybrid fast roll-off",
        )
    )
)
ESS_FILTERS_5: Final[tuple[EnumChoice, ...]] = tuple(
    EnumChoice(index, label)
    for index, label in enumerate(
        (
            "Linear phase fast roll-off",
            "Linear phase slow roll-off",
            "Minimum phase fast roll-off",
            "Minimum phase slow roll-off",
            "Non-oversampling / bypass",
        )
    )
)

# These devices use filter orders that differ from the generic ESS lists above.
# The values and labels below follow their dedicated Eddict Player screens.
UA4_FILTERS: Final[tuple[EnumChoice, ...]] = tuple(
    EnumChoice(index, label)
    for index, label in enumerate(
        (
            "Minimum phase",
            "Linear phase apodizing",
            "Linear phase fast roll-off",
            "Linear phase fast roll-off, low ripple",
            "Linear phase slow roll-off",
            "Minimum phase fast roll-off",
            "Minimum phase slow roll-off",
            "Minimum phase dispersion",
        )
    )
)
EH3_FILTERS: Final[tuple[EnumChoice, ...]] = tuple(
    EnumChoice(index, label)
    for index, label in enumerate(
        (
            "Minimum phase",
            "Linear phase apodizing",
            "Linear phase fast roll-off",
            "Linear phase slow roll-off",
            "Minimum phase fast roll-off",
            "Minimum phase slow roll-off",
            "Minimum phase dispersion",
        )
    )
)
UA1S_FILTERS: Final[tuple[EnumChoice, ...]] = (
    EnumChoice(0, "Linear phase fast roll-off"),
    EnumChoice(1, "Hybrid fast roll-off"),
)

GAIN_2 = (EnumChoice(0, "Low"), EnumChoice(1, "High"))
GAIN_3 = (EnumChoice(0, "Low"), EnumChoice(1, "Medium"), EnumChoice(2, "High"))
ORIENTATION_2 = (EnumChoice(0, "Normal"), EnumChoice(1, "Rotated 180°"))
ORIENTATION_4 = tuple(
    EnumChoice(index, label)
    for index, label in enumerate(("0°", "90°", "180°", "270°"))
)
BUTTON_MODES = (
    EnumChoice(0, "DAC volume"),
    EnumChoice(1, "System volume"),
    EnumChoice(2, "Previous / next track"),
)
SCREEN_TIMEOUT_5 = (
    EnumChoice(15, "15 seconds"),
    EnumChoice(30, "30 seconds"),
    EnumChoice(45, "45 seconds"),
    EnumChoice(60, "60 seconds"),
    EnumChoice(0, "Never"),
)


def range_setting(
    key: str,
    title: str,
    group: str,
    minimum: int,
    maximum: int,
    *,
    unit: str = "",
    prominent: bool = False,
    description: str = "",
) -> SettingSpec:
    return SettingSpec(
        key,
        title,
        group,
        SettingKind.RANGE,
        description=description,
        minimum=minimum,
        maximum=maximum,
        unit=unit,
        prominent=prominent,
    )


def enum_setting(
    key: str,
    title: str,
    group: str,
    choices: tuple[EnumChoice, ...],
    *,
    description: str = "",
) -> SettingSpec:
    return SettingSpec(
        key,
        title,
        group,
        SettingKind.ENUM,
        choices=choices,
        description=description,
    )


def bool_setting(
    key: str,
    title: str,
    group: str,
    *,
    description: str = "",
) -> SettingSpec:
    return SettingSpec(
        key,
        title,
        group,
        SettingKind.BOOL,
        description=description,
    )


def readonly_setting(
    key: str,
    title: str,
    group: str,
    *,
    description: str = "",
) -> SettingSpec:
    return SettingSpec(
        key,
        title,
        group,
        SettingKind.READONLY,
        description=description,
        writable=False,
    )


class StateCache:
    """Small per-user cache used only by write-only device generations."""

    def __init__(self) -> None:
        config_home = Path(
            os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
        )
        self.path = config_home / "shanling-usb-control" / "state.json"
        self._lock = RLock()

    def _load(self) -> dict[str, dict[str, int | str]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            str(key): value
            for key, value in data.items()
            if isinstance(value, dict)
        }

    def get(self, key: str, defaults: dict[str, int | str]) -> dict[str, int | str]:
        with self._lock:
            data = self._load().get(key, {})
        result = dict(defaults)
        result.update(
            {str(name): value for name, value in data.items() if isinstance(value, (int, str))}
        )
        return result

    def put(self, key: str, values: dict[str, int | str]) -> None:
        with self._lock:
            data = self._load()
            data[key] = dict(values)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(data, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            temporary.replace(self.path)


_CACHE = StateCache()


class DeviceDriver(ABC):
    settings: ClassVar[tuple[SettingSpec, ...]] = ()
    poll_interval: ClassVar[float] = 0.65
    readback: ClassVar[bool] = True

    def __init__(self, detected: DetectedDevice):
        self.detected = detected
        self._last_snapshot: DeviceSnapshot | None = None

    @abstractmethod
    def read_state(self) -> DeviceSnapshot:
        raise NotImplementedError

    @abstractmethod
    def set_setting(self, key: str, value: int) -> DeviceSnapshot | None:
        raise NotImplementedError

    @abstractmethod
    def query_version(self) -> str | None:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError

    def setting(self, key: str) -> SettingSpec:
        for spec in self.settings:
            if spec.key == key:
                return spec
        raise KeyError(key)

    def validate_setting(self, key: str, value: int) -> int:
        validated = self.setting(key).validate(value)
        if not isinstance(validated, int):
            raise ValueError(f"{key} is not numeric")
        return validated

    def remember(self, snapshot: DeviceSnapshot) -> DeviceSnapshot:
        self._last_snapshot = snapshot
        return snapshot

    def cached_or_read(self) -> DeviceSnapshot:
        return self._last_snapshot or self.read_state()


def _balance_bytes(value: int) -> tuple[int, int]:
    if not -12 <= value <= 12:
        raise ValueError("balance must be in -12..12")
    return (-value if value < 0 else 0, value if value > 0 else 0)


def _version_hex(response: bytes) -> str:
    if len(response) < 6:
        raise DeviceProtocolError("Version reply is too short")
    return ".".join(f"{value:02X}" for value in response[3:6])


def _version_v(response: bytes) -> str:
    if len(response) < 6:
        raise DeviceProtocolError("Version reply is too short")
    suffix = " beta" if response[5] else ""
    return f"V{response[3]:X}.{response[4]:X}{suffix}"


