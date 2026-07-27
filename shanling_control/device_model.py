"""Shared device, setting and driver data structures."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SettingKind(str, Enum):
    RANGE = "range"
    ENUM = "enum"
    BOOL = "bool"
    READONLY = "readonly"
    COLOR = "color"


@dataclass(frozen=True, slots=True)
class EnumChoice:
    value: int
    label: str


@dataclass(frozen=True, slots=True)
class SettingSpec:
    key: str
    title: str
    group: str
    kind: SettingKind
    description: str = ""
    minimum: int = 0
    maximum: int = 100
    step: int = 1
    choices: tuple[EnumChoice, ...] = ()
    unit: str = ""
    writable: bool = True
    prominent: bool = False

    def validate(self, value: Any) -> int | str:
        if self.kind == SettingKind.READONLY:
            return str(value)
        if isinstance(value, bool):
            numeric = int(value)
        elif isinstance(value, int):
            numeric = value
        else:
            raise ValueError(f"{self.key}: expected an integer value")

        if self.kind == SettingKind.BOOL:
            if numeric not in (0, 1):
                raise ValueError(f"{self.key}: expected 0 or 1")
            return numeric
        if self.kind == SettingKind.ENUM:
            allowed = {choice.value for choice in self.choices}
            if numeric not in allowed:
                raise ValueError(f"{self.key}: unsupported value {numeric}")
            return numeric
        if not self.minimum <= numeric <= self.maximum:
            raise ValueError(
                f"{self.key}: expected {self.minimum}..{self.maximum}, got {numeric}"
            )
        if (numeric - self.minimum) % self.step:
            raise ValueError(f"{self.key}: value is not aligned to step {self.step}")
        return numeric


@dataclass(frozen=True, slots=True)
class DeviceProfile:
    key: str
    display_name: str
    product_ids: tuple[int, ...]
    product_names: tuple[str, ...]
    driver_key: str
    transport_label: str
    notes: str = ""
    experimental: bool = False


@dataclass(frozen=True, slots=True)
class DetectedDevice:
    profile: DeviceProfile
    vendor_id: int
    product_id: int
    bus: int
    address: int
    product: str
    manufacturer: str
    serial: str
    sysfs_name: str

    @property
    def node(self) -> str:
        return f"/dev/bus/usb/{self.bus:03d}/{self.address:03d}"

    @property
    def stable_id(self) -> str:
        serial = self.serial or self.sysfs_name
        return f"{self.profile.key}:{serial}:{self.bus:03d}:{self.address:03d}"

    @property
    def label(self) -> str:
        name = self.product or self.profile.display_name
        suffix = f"USB {self.bus:03d}:{self.address:03d}"
        return f"{name} — {suffix}"


@dataclass(slots=True)
class DeviceSnapshot:
    values: dict[str, int | str] = field(default_factory=dict)
    version: str | None = None
    raw_frames: tuple[bytes, ...] = ()
    readback: bool = True

    def merged(self, updates: Mapping[str, int | str]) -> DeviceSnapshot:
        values = dict(self.values)
        values.update(updates)
        return DeviceSnapshot(
            values=values,
            version=self.version,
            raw_frames=self.raw_frames,
            readback=self.readback,
        )


class DeviceError(RuntimeError):
    """Base error for all device drivers."""


class DeviceNotFoundError(DeviceError):
    """The selected USB device was disconnected."""


class DevicePermissionError(DeviceError):
    """The current process cannot open the USB node."""

    def __init__(self, node: str):
        self.node = node
        super().__init__(f"No read/write access to {node}")


class DeviceBackendError(DeviceError):
    """No libusb backend is available."""


class DeviceBusyError(DeviceError):
    """A driver or another process owns the control interface."""


class DeviceTimeoutError(DeviceError):
    """A USB transaction timed out."""


class DeviceProtocolError(DeviceError):
    """The device returned malformed or unexpected protocol data."""


class DeviceTransientError(DeviceError):
    """A short-lived event frame was returned instead of requested state."""

    def __init__(self, frames: Sequence[bytes]):
        self.frames = tuple(frames)
        raw = "; ".join(frame.hex(" ").upper() for frame in self.frames)
        super().__init__(f"Temporary device reply: {raw}" if raw else "Temporary reply")
