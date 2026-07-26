"""Device drivers recovered from the Eddict Player USB control implementation.

Every driver is intentionally isolated behind the same capability model. The
GTK application therefore does not need model-specific branches, and newly
recovered devices can be added by registering another driver class.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace
import json
import os
from pathlib import Path
from threading import RLock
import time
from typing import Any, ClassVar, Final

import usb.core

from .device_model import (
    DetectedDevice,
    DeviceProtocolError,
    DeviceSnapshot,
    DeviceTimeoutError,
    DeviceTransientError,
    EnumChoice,
    SettingKind,
    SettingSpec,
)
from .usb_transport import (
    ClaimedEndpointTransport,
    HIDControlInterruptTransport,
    VendorControlTransport,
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


class UA4Driver(DeviceDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 100, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", UA4_FILTERS),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        range_setting("brightness", "Brightness", "Display", 0, 10),
        enum_setting("screen_timeout", "Screen timeout", "Display", SCREEN_TIMEOUT_5),
        enum_setting("orientation", "Orientation", "Display", ORIENTATION_2),
        enum_setting(
            "font",
            "Display font",
            "Display",
            tuple(EnumChoice(index, f"Font {index + 1}") for index in range(8)),
        ),
        enum_setting("button_mode", "Hardware buttons", "Behavior", BUTTON_MODES),
        enum_setting(
            "auto_sleep",
            "Automatic sleep",
            "Behavior",
            (
                EnumChoice(0, "10 seconds"),
                EnumChoice(1, "30 seconds"),
                EnumChoice(2, "1 minute"),
                EnumChoice(3, "5 minutes"),
                EnumChoice(4, "Disabled"),
            ),
        ),
    )
    _commands = {
        "volume": 0x01,
        "filter": 0x02,
        "gain": 0x03,
        "auto_sleep": 0x06,
        "button_mode": 0x07,
        "font": 0x08,
        "brightness": 0x09,
        "orientation": 0x0A,
        "screen_timeout": 0x0B,
    }

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = VendorControlTransport(detected)

    @staticmethod
    def command(command: int, value: int = 0) -> bytes:
        return bytes((0xC7, 0xA3, command, value, 0, 0, 0))

    @staticmethod
    def _is_echo(frame: bytes, command: bytes) -> bool:
        return len(frame) == 12 and frame[:7] == command

    @staticmethod
    def _is_transient(frame: bytes) -> bool:
        return len(frame) == 12 and frame[0] == 0 and (
            frame[1] == 0xA3 or frame[1:3] == bytes((0xFF, 0xFF))
        )

    def _read_state_frame(self) -> bytes:
        command = self.command(0xF0)
        self.transport.write_control(command)
        time.sleep(0.010)
        frames: list[bytes] = []
        for delay in (0.0, 0.040, 0.080, 0.140, 0.220):
            if delay:
                time.sleep(delay)
            frame = self.transport.read_control(12)
            frames.append(frame)
            if self._valid_state(frame):
                return frame
            if not (self._is_transient(frame) or self._is_echo(frame, command)):
                raise DeviceProtocolError(
                    f"Unexpected UA4 state reply: {frame.hex(' ').upper()}"
                )
        raise DeviceTransientError(frames)

    @staticmethod
    def _valid_state(frame: bytes) -> bool:
        if len(frame) != 12 or frame[0] != 0:
            return False
        balance = int.from_bytes(frame[4:6], "big", signed=True)
        return (
            0 <= frame[1] <= 100
            and frame[2] in (0, 1)
            and 0 <= frame[3] <= 7
            and -12 <= balance <= 12
            and 0 <= frame[6] <= 10
            and frame[7] in (0, 15, 30, 45, 60)
            and frame[8] in (0, 1)
            and 0 <= frame[9] <= 2
            and 0 <= frame[10] <= 7
            and 0 <= frame[11] <= 4
        )

    def read_state(self) -> DeviceSnapshot:
        frame = self._read_state_frame()
        snapshot = DeviceSnapshot(
            values={
                "volume": frame[1],
                "gain": frame[2],
                "filter": frame[3],
                "balance": int.from_bytes(frame[4:6], "big", signed=True),
                "brightness": frame[6],
                "screen_timeout": frame[7],
                "orientation": frame[8],
                "button_mode": frame[9],
                "font": frame[10],
                "auto_sleep": frame[11],
            },
            raw_frames=(frame,),
        )
        return self.remember(snapshot)

    def _write_command(self, command_code: int, value: int) -> bytes:
        command = self.command(command_code, value)
        frame = self.transport.exchange(command, 12)
        if not (
            len(frame) == 12
            and frame[1] == 0xA3
            and frame[2] == command_code
            and frame[3] == value
        ):
            raise DeviceProtocolError(
                f"UA4 did not acknowledge command 0x{command_code:02X}: "
                f"{frame.hex(' ').upper()}"
            )
        return frame

    def set_setting(self, key: str, value: int) -> DeviceSnapshot | None:
        value = self.validate_setting(key, value)
        if key == "balance":
            left, right = _balance_bytes(value)
            if value < 0:
                self._write_command(0x0C, left)
            else:
                self._write_command(0x0D, right)
        else:
            self._write_command(self._commands[key], value)
        time.sleep(0.025)
        return self.read_state()

    def query_version(self) -> str:
        command = self.command(0x05)
        frames: list[bytes] = []
        for _ in range(4):
            frame = self.transport.exchange(command, 12)
            frames.append(frame)
            if frame[:7] == command:
                time.sleep(0.050)
                continue
            if frame[1:3] == bytes((0xA3, 0x05)) or frame[:3] == bytes((0, 0xFF, 0xFF)):
                return _version_hex(frame)
            time.sleep(0.050)
        raise DeviceTransientError(frames)

    def close(self) -> None:
        self.transport.close()


class UA3NewDriver(DeviceDriver):
    filter_choices: ClassVar[tuple[EnumChoice, ...]] = ESS_FILTERS_6
    standby_choices: ClassVar[tuple[EnumChoice, ...] | None] = (
        EnumChoice(0, "60 seconds"),
        EnumChoice(1, "5 minutes"),
        EnumChoice(2, "15 minutes"),
        EnumChoice(3, "Disabled"),
    )
    expose_keys: ClassVar[bool] = True

    def __init__(self, detected: DetectedDevice):
        self.settings = (
            range_setting("volume", "Hardware volume", "Audio", 0, 100, prominent=True),
            enum_setting("gain", "Gain", "Audio", GAIN_2),
            enum_setting("filter", "Digital filter", "Audio", self.filter_choices),
            range_setting("balance", "Channel balance", "Audio", -12, 12),
        )
        if self.standby_choices is not None:
            self.settings += (
                enum_setting("standby", "Standby timeout", "Behavior", self.standby_choices),
            )
        if self.expose_keys:
            self.settings += (
                enum_setting(
                    "key_config",
                    "Button configuration",
                    "Behavior",
                    tuple(
                        EnumChoice(value, f"Configuration {value}") for value in range(8)
                    ),
                    description=(
                        "Raw three-bit button configuration used by the firmware. "
                        "The exact bit labels vary between revisions."
                    ),
                ),
            )
        super().__init__(detected)
        self.transport = VendorControlTransport(detected)

    def _read(self, command_code: int) -> bytes:
        command = bytes((0xC7, 0xA3, command_code, 0, 0, 0, 0, 0))
        return self.transport.exchange(command, 8)

    def read_state(self) -> DeviceSnapshot:
        frame = self._read(0xF0)
        balance = -frame[4] if frame[4] else frame[5]
        values: dict[str, int | str] = {
            "volume": frame[1],
            "filter": frame[2],
            "gain": frame[3],
            "balance": balance,
        }
        if self.standby_choices is not None:
            values["standby"] = frame[6]
        if self.expose_keys:
            values["key_config"] = frame[7] & 0x07
        for spec in self.settings:
            if spec.key in values:
                spec.validate(values[spec.key])
        return self.remember(DeviceSnapshot(values=values, raw_frames=(frame,)))

    def set_setting(self, key: str, value: int) -> DeviceSnapshot | None:
        value = self.validate_setting(key, value)
        commands = {
            "volume": 0x01,
            "filter": 0x02,
            "gain": 0x03,
            "standby": 0x06,
            "key_config": 0x07,
        }
        if key == "balance":
            left, right = _balance_bytes(value)
            command = bytes((0xC7, 0xA3, 0x04, left, right))
        else:
            command = bytes((0xC7, 0xA3, commands[key], value, 0))
        self.transport.send_only(command)
        time.sleep(0.035)
        return self.read_state()

    def query_version(self) -> str:
        return _version_hex(self._read(0x05))

    def close(self) -> None:
        self.transport.close()


class UA1PlusDriver(UA3NewDriver):
    filter_choices = ESS_FILTERS_5
    standby_choices = (
        EnumChoice(0, "10 seconds"),
        EnumChoice(1, "30 seconds"),
        EnumChoice(2, "60 seconds"),
        EnumChoice(3, "5 minutes"),
        EnumChoice(4, "Disabled"),
    )
    expose_keys = False


class UA1sDriver(UA3NewDriver):
    filter_choices = UA1S_FILTERS
    standby_choices = None
    expose_keys = False


class UA2PlusDriver(UA3NewDriver):
    filter_choices = ESS_FILTERS_7
    standby_choices = None
    expose_keys = False


def _a5_checksum(payload: bytes) -> bytes:
    if len(payload) != 7:
        raise ValueError("C7 A5 packets must be seven bytes")
    packet = bytearray(payload)
    packet[6] = sum(packet) & 0xFF
    return bytes(packet)


class UA1BaseDriver(DeviceDriver):
    readback = False
    poll_interval = 3.0
    filter_choices: ClassVar[tuple[EnumChoice, ...]] = ESS_FILTERS_8
    high_gain_byte: ClassVar[int] = 3
    filter_raw: ClassVar[tuple[int, ...]] = tuple(index << 5 for index in range(8))

    def __init__(self, detected: DetectedDevice):
        self.settings = (
            range_setting("volume", "Hardware volume", "Audio", 0, 64, prominent=True),
            enum_setting("gain", "Gain", "Audio", GAIN_2),
            enum_setting("filter", "Digital filter", "Audio", self.filter_choices),
            range_setting("balance", "Channel balance", "Audio", -20, 20),
        )
        super().__init__(detected)
        self.transport = VendorControlTransport(detected)
        identity = detected.serial or detected.sysfs_name or detected.node
        self.cache_key = f"{detected.profile.key}:{identity}"
        defaults: dict[str, int | str] = {
            "volume": 64,
            "gain": 1,
            "filter": 0,
            "balance": 0,
        }
        cached = _CACHE.get(self.cache_key, defaults)
        self.values = dict(defaults)
        for spec in self.settings:
            try:
                self.values[spec.key] = spec.validate(cached[spec.key])
            except (KeyError, ValueError, TypeError):
                self.values[spec.key] = defaults[spec.key]

    def _send(self, packet: bytes) -> None:
        self.transport.send_only(_a5_checksum(packet))

    def read_state(self) -> DeviceSnapshot:
        return self.remember(
            DeviceSnapshot(values=dict(self.values), readback=False)
        )

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "volume":
            attenuation = 64 - value
            packet = bytes((0xC7, 0xA5, 0x06, attenuation, attenuation, 0, 0))
        elif key == "gain":
            packet = bytes(
                (0xC7, 0xA5, 0x02, 0x20, self.high_gain_byte if value else 2, 0, 0)
            )
        elif key == "filter":
            packet = bytes((0xC7, 0xA5, 0x01, 0x07, self.filter_raw[value], 0, 0))
        elif key == "balance":
            left = -value if value < 0 else 0
            right = value if value > 0 else 0
            packet = bytes((0xC7, 0xA5, 0x03, right, left, 0, 0))
        else:
            raise KeyError(key)
        self._send(packet)
        self.values[key] = value
        _CACHE.put(self.cache_key, self.values)
        return self.read_state()

    def query_version(self) -> str:
        packet = _a5_checksum(bytes((0xC7, 0xA5, 0x05, 0, 0, 0, 0)))
        return _version_hex(self.transport.exchange(packet, 7))

    def close(self) -> None:
        self.transport.close()


class UA1Driver(UA1BaseDriver):
    pass


class UA1ProDriver(UA1BaseDriver):
    filter_choices = (ESS_FILTERS_8[0], ESS_FILTERS_8[5])
    filter_raw = (0, 160)
    high_gain_byte = 1


UA2_BOOT_VOLUME_TABLE: Final[tuple[int, ...]] = (
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19,
    20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37,
    38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 52, 54, 56, 58, 60,
    62, 64, 66, 68, 70, 73, 76, 79, 82, 85, 88, 91, 94, 97, 100, 104, 108,
    112, 116, 120, 124, 128, 132, 133, 134, 145, 150, 155, 160, 165, 170, 175,
    180, 185, 190, 196, 202, 208, 216, 222, 228, 236, 242, 248, 255,
)


class UA2Driver(DeviceDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 64, prominent=True),
        range_setting("boot_volume", "Maximum / boot volume", "Audio", 0, 100),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_7),
        range_setting("balance", "Channel balance", "Audio", -20, 20),
    )
    _filter_raw = (0, 32, 64, 96, 128, 192, 224)

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = VendorControlTransport(detected)

    def _send(self, packet: bytes) -> None:
        self.transport.send_only(_a5_checksum(packet))

    def _read_packet(self, command: int) -> bytes:
        packet = _a5_checksum(bytes((0xC7, 0xA5, command, 0, 0, 0, 0)))
        return self.transport.exchange(packet, 7)

    def read_state(self) -> DeviceSnapshot:
        frame = self._read_packet(0x07)
        try:
            boot_volume = 100 - UA2_BOOT_VOLUME_TABLE.index(frame[1])
        except ValueError:
            boot_volume = 100
        try:
            filter_index = self._filter_raw.index(frame[4])
        except ValueError:
            filter_index = 0
        values = {
            "boot_volume": boot_volume,
            "volume": 64 - frame[2],
            "gain": int(frame[3] == 98),
            "filter": filter_index,
            "balance": (frame[6] - frame[5]) * -1,
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        return self.remember(DeviceSnapshot(values=values, raw_frames=(frame,)))

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "volume":
            attenuation = 64 - value
            packet = bytes((0xC7, 0xA5, 0x06, attenuation, attenuation, 0, 0))
        elif key == "boot_volume":
            encoded = UA2_BOOT_VOLUME_TABLE[100 - value]
            packet = bytes((0xC7, 0xA5, 0x04, 1, encoded, encoded, 0))
        elif key == "gain":
            packet = bytes((0xC7, 0xA5, 0x02, 20, 98 if value else 49, 0, 0))
        elif key == "filter":
            packet = bytes((0xC7, 0xA5, 0x01, 7, self._filter_raw[value], 0, 0))
        elif key == "balance":
            left = -value if value < 0 else 0
            right = value if value > 0 else 0
            packet = bytes((0xC7, 0xA5, 0x03, right, left, 0, 0))
        else:
            raise KeyError(key)
        self._send(packet)
        time.sleep(0.030)
        return self.read_state()

    def query_version(self) -> str:
        return _version_hex(self._read_packet(0x05))

    def close(self) -> None:
        self.transport.close()


class UA5NewDriver(DeviceDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 99, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_7),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        bool_setting("dac", "DAC mode", "Output"),
        enum_setting(
            "power_mode",
            "Power mode",
            "Output",
            (EnumChoice(0, "Mode 1"), EnumChoice(1, "Mode 2")),
        ),
        bool_setting("spdif", "S/PDIF output", "Output"),
        bool_setting("charging", "USB charging", "Output"),
        enum_setting(
            "screen_timeout",
            "Screen timeout",
            "Display",
            (
                EnumChoice(10, "10 seconds"),
                EnumChoice(20, "20 seconds"),
                EnumChoice(30, "30 seconds"),
            ),
        ),
        enum_setting("orientation", "Orientation", "Display", ORIENTATION_2),
    )
    _commands = {
        "volume": 0x01,
        "filter": 0x02,
        "gain": 0x03,
        "dac": 0x08,
        "power_mode": 0x09,
        "spdif": 0x0A,
        "screen_timeout": 0x0B,
        "charging": 0x0C,
        "orientation": 0x0D,
    }

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = VendorControlTransport(detected)

    @staticmethod
    def command(code: int, value: int = 0) -> bytes:
        return bytes((0xC7, 0xA3, code, value, 0, 0, 0))

    @staticmethod
    def _valid_checksum(frame: bytes) -> bool:
        return len(frame) == 16 and frame[15] == (255 - (sum(frame[:15]) & 0xFF))

    def read_state(self) -> DeviceSnapshot:
        frame = self.transport.exchange(self.command(0xF0), 16)
        if not self._valid_checksum(frame):
            raise DeviceProtocolError(
                f"UA5 state checksum failed: {frame.hex(' ').upper()}"
            )
        balance = -frame[4] if frame[4] else frame[5]
        values = {
            "volume": frame[1],
            "filter": frame[2],
            "gain": frame[3],
            "balance": balance,
            "dac": frame[8],
            "power_mode": frame[9],
            "spdif": frame[10],
            "screen_timeout": frame[11],
            "orientation": frame[13],
            "charging": frame[14],
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        return self.remember(DeviceSnapshot(values=values, raw_frames=(frame,)))

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "balance":
            left, right = _balance_bytes(value)
            packet = bytes((0xC7, 0xA3, 0x04, left, right))
        else:
            packet = bytes((0xC7, 0xA3, self._commands[key], value, 0))
        # New UA5 firmware acknowledges writes with a 16-byte status packet.
        self.transport.exchange(packet, 16)
        time.sleep(0.025)
        return self.read_state()

    def query_version(self) -> str:
        return _version_hex(self.transport.exchange(self.command(0x05), 16))

    def close(self) -> None:
        self.transport.close()


class UA5OldDriver(DeviceDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 99, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_7),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        bool_setting("dac", "DAC mode", "Output"),
        enum_setting(
            "power_mode",
            "Power mode",
            "Output",
            (EnumChoice(0, "Mode 1"), EnumChoice(1, "Mode 2")),
        ),
        bool_setting("spdif", "S/PDIF output", "Output"),
        bool_setting("charging", "USB charging", "Output"),
        enum_setting(
            "screen_timeout",
            "Screen timeout",
            "Display",
            tuple(EnumChoice(value, f"{value} seconds") for value in range(10, 61, 10)),
        ),
        enum_setting("orientation", "Orientation", "Display", ORIENTATION_2),
    )
    _commands = {
        "gain": 0x04,
        "dac": 0x01,
        "screen_timeout": 0x07,
        "filter": 0x02,
        "power_mode": 0x03,
        "orientation": 0x08,
        "charging": 0x0A,
        "spdif": 0x06,
        "volume": 0x0B,
    }

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = VendorControlTransport(detected)

    @staticmethod
    def command(code: int, value: int = 0, extra: int = 0) -> bytes:
        return bytes((0xC7, 0xA5, code, value, extra, 0, 0))

    def read_state(self) -> DeviceSnapshot:
        first = self.transport.exchange(self.command(0xF0), 7)
        second = self.transport.exchange(self.command(0xF1), 7)
        balance = -second[1] if second[1] else second[2]
        values = {
            "dac": first[1],
            "filter": first[2],
            "power_mode": first[3],
            "gain": first[4],
            "spdif": first[5],
            "balance": balance,
            "screen_timeout": second[3],
            "orientation": second[4],
            "charging": second[5],
            "volume": second[6],
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        return self.remember(DeviceSnapshot(values=values, raw_frames=(first, second)))

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "balance":
            left, right = _balance_bytes(value)
            packet = self.command(0x05, left, right)
        else:
            packet = self.command(self._commands[key], value)
        self.transport.exchange(packet, 7)
        time.sleep(0.025)
        return self.read_state()

    def query_version(self) -> str:
        return _version_hex(self.transport.exchange(self.command(0x90), 7))

    def close(self) -> None:
        self.transport.close()


class UA5AutoDriver(DeviceDriver):
    """Probe UA5 firmware revision once and delegate to the matching driver."""

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.delegate: DeviceDriver | None = None
        self.settings = UA5NewDriver.settings

    def _driver(self) -> DeviceDriver:
        if self.delegate is not None:
            return self.delegate
        new = UA5NewDriver(self.detected)
        try:
            new.read_state()
        except (DeviceProtocolError, DeviceTimeoutError, DeviceTransientError) as new_error:
            new.close()
            old = UA5OldDriver(self.detected)
            try:
                old.read_state()
            except (DeviceProtocolError, DeviceTimeoutError, DeviceTransientError):
                old.close()
                raise new_error
            self.delegate = old
        else:
            self.delegate = new
        self.settings = self.delegate.settings
        return self.delegate

    @property
    def poll_interval(self) -> float:  # type: ignore[override]
        return self._driver().poll_interval

    @property
    def readback(self) -> bool:  # type: ignore[override]
        return self._driver().readback

    def read_state(self) -> DeviceSnapshot:
        return self._driver().read_state()

    def set_setting(self, key: str, value: int) -> DeviceSnapshot | None:
        return self._driver().set_setting(key, value)

    def query_version(self) -> str | None:
        return self._driver().query_version()

    def close(self) -> None:
        if self.delegate is not None:
            self.delegate.close()


def _packet41(command: int, value: int) -> bytes:
    packet = bytearray(41)
    packet[1] = 0xAA
    packet[2] = 0x55
    packet[3] = 0x10
    packet[4] = command & 0xFF
    packet[5] = value & 0xFF
    packet[6] = 1
    packet[40] = (~(sum(packet[:40]) & 0xFF)) & 0xFF
    # Eddict calculates the checksum with byte 0 == 0, then marks the packet as
    # a host command by setting byte 0 to 1.
    packet[0] = 1
    return bytes(packet)


def _signed_byte(value: int) -> int:
    return value - 256 if value > 127 else value


class Packet41Driver(DeviceDriver):
    pages: ClassVar[tuple[int, ...]] = (0, 1, 2, 3)

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = ClaimedEndpointTransport(
            detected,
            (2,),
            endpoint_type=usb.util.ENDPOINT_TYPE_BULK,
            timeout_ms=2000,
        )

    def _exchange(self, command: int, value: int) -> bytes:
        frame = self.transport.exchange(_packet41(command, value), 9)
        if len(frame) != 9:
            raise DeviceProtocolError("The 41-byte protocol returned a short reply")
        return frame

    def _read_pages(self) -> dict[int, bytes]:
        result: dict[int, bytes] = {}
        for page in self.pages:
            frame = self._exchange(0xFF, page)
            result[frame[3]] = frame
            time.sleep(0.015)
        return result

    def close(self) -> None:
        self.transport.close()


class UA1IIDriver(Packet41Driver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 99, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_5),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        range_setting("brightness", "Brightness", "Display", 0, 10),
        enum_setting(
            "screen_timeout",
            "Screen timeout",
            "Display",
            tuple(
                [EnumChoice(value, f"{value} seconds") for value in range(10, 61, 10)]
                + [EnumChoice(0, "Never")]
            ),
        ),
        enum_setting("orientation", "Orientation", "Display", ORIENTATION_4),
        range_setting("screen_offset", "Screen offset", "Display", 0, 10),
    )
    _commands = {
        "volume": 1,
        "gain": 2,
        "filter": 3,
        "balance": 4,
        "brightness": 6,
        "orientation": 7,
        "screen_timeout": 9,
        "screen_offset": 21,
    }

    def read_state(self) -> DeviceSnapshot:
        pages = self._read_pages()
        version_frame = pages.get(32)
        audio = pages.get(33)
        display = pages.get(34)
        offset = pages.get(35)
        if not all((version_frame, audio, display, offset)):
            raise DeviceProtocolError(f"UA1 II did not return all state pages: {pages.keys()}")
        assert audio is not None and display is not None and offset is not None
        values = {
            "volume": audio[4],
            "gain": audio[5],
            "filter": audio[6],
            "balance": _signed_byte(audio[7]),
            "brightness": display[4],
            "screen_timeout": display[5],
            "orientation": display[6],
            "screen_offset": max(0, min(10, offset[4] - 50)),
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        version = None
        if version_frame is not None:
            version = ".".join(f"{value:02X}" for value in version_frame[4:7])
        return self.remember(
            DeviceSnapshot(values=values, version=version, raw_frames=tuple(pages.values()))
        )

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        wire_value = value + 50 if key == "screen_offset" else value
        self._exchange(self._commands[key], wire_value)
        time.sleep(0.025)
        return self.read_state()

    def query_version(self) -> str | None:
        snapshot = self.read_state()
        return snapshot.version


class UA6BaseDriver(Packet41Driver):
    is_ua6_ii: ClassVar[bool] = False
    pages = (0, 1, 2, 3, 4)

    def __init__(self, detected: DetectedDevice):
        if self.is_ua6_ii:
            settings = (
                range_setting("volume", "Hardware volume", "Audio", 0, 99, prominent=True),
                enum_setting("gain", "Gain", "Audio", GAIN_2),
                enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_5),
                range_setting("balance", "Channel balance", "Audio", -12, 12),
                range_setting("brightness", "Brightness", "Display", 0, 10),
                enum_setting("screen_timeout", "Screen timeout", "Display", SCREEN_TIMEOUT_5),
                enum_setting("orientation", "Orientation", "Display", ORIENTATION_2),
                enum_setting("button_mode", "Hardware buttons", "Behavior", BUTTON_MODES),
                bool_setting("dac", "DAC mode", "Output"),
                enum_setting(
                    "theme",
                    "Display theme",
                    "Display",
                    tuple(EnumChoice(index, f"Theme {index + 1}") for index in range(8)),
                ),
            )
        else:
            settings = (
                range_setting("volume", "Hardware volume", "Audio", 0, 99, prominent=True),
                enum_setting("gain", "Gain", "Audio", GAIN_2),
                enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_5),
                range_setting("balance", "Channel balance", "Audio", -12, 12),
                range_setting("brightness", "Brightness", "Display", 0, 10),
                enum_setting("screen_timeout", "Screen timeout", "Display", SCREEN_TIMEOUT_5),
                enum_setting("orientation", "Orientation", "Display", ORIENTATION_4),
                enum_setting("button_mode", "Hardware buttons", "Behavior", BUTTON_MODES),
                enum_setting(
                    "font",
                    "Display font",
                    "Display",
                    tuple(EnumChoice(index, f"Font {index + 1}") for index in range(8)),
                ),
                bool_setting("dac", "DAC mode", "Output"),
                bool_setting("spdif", "S/PDIF output", "Output"),
                enum_setting(
                    "theme",
                    "Display theme",
                    "Display",
                    tuple(EnumChoice(index, f"Theme {index + 1}") for index in range(4)),
                ),
                range_setting("color_r", "Theme red", "Theme color", 0, 31),
                range_setting("color_g", "Theme green", "Theme color", 0, 31),
                range_setting("color_b", "Theme blue", "Theme color", 0, 31),
            )
        self.settings = settings
        super().__init__(detected)

    _commands = {
        "volume": 1,
        "gain": 2,
        "filter": 3,
        "balance": 4,
        "button_mode": 5,
        "brightness": 6,
        "orientation": 7,
        "font": 8,
        "screen_timeout": 9,
        "dac": 10,
        "spdif": 11,
        "theme": 12,
        "color_r": 13,
        "color_g": 14,
        "color_b": 15,
    }

    def read_state(self) -> DeviceSnapshot:
        pages = self._read_pages()
        version_frame = pages.get(32)
        audio = pages.get(33)
        display = pages.get(34)
        output = pages.get(35)
        if not all((version_frame, audio, display, output)):
            raise DeviceProtocolError(f"UA6 did not return all state pages: {pages.keys()}")
        assert audio is not None and display is not None and output is not None
        values: dict[str, int | str] = {
            "volume": audio[4],
            "gain": audio[5],
            "filter": audio[6],
            "balance": _signed_byte(audio[7]),
        }
        if self.is_ua6_ii:
            values.update(
                {
                    "brightness": display[4],
                    "screen_timeout": display[5],
                    "orientation": display[6],
                    "button_mode": display[7],
                    "dac": output[4],
                    "theme": output[5],
                }
            )
        else:
            color = pages.get(36)
            if color is None:
                raise DeviceProtocolError("UA6 did not return its RGB state page")
            values.update(
                {
                    "button_mode": display[4],
                    "brightness": display[5],
                    "orientation": display[6],
                    "font": display[7],
                    "screen_timeout": output[4],
                    "dac": output[5],
                    "spdif": output[6],
                    "theme": output[7],
                    "color_r": color[5],
                    "color_g": color[6],
                    "color_b": color[7],
                }
            )
        for spec in self.settings:
            spec.validate(values[spec.key])
        version = ".".join(f"{value:02X}" for value in version_frame[4:7])
        return self.remember(
            DeviceSnapshot(values=values, version=version, raw_frames=tuple(pages.values()))
        )

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        self._exchange(self._commands[key], value & 0xFF)
        time.sleep(0.025)
        return self.read_state()

    def query_version(self) -> str | None:
        return self.read_state().version


class UA6Driver(UA6BaseDriver):
    pass


class UA6IIDriver(UA6BaseDriver):
    is_ua6_ii = True


# ---------------------------------------------------------------------------
# H0 / H7 / EH3: eight-byte bulk protocol


class EightByteBulkDriver(DeviceDriver):
    """Common C7 A3 protocol carried over interface-4 bulk endpoints."""

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = ClaimedEndpointTransport(
            detected,
            (4,),
            endpoint_type=usb.util.ENDPOINT_TYPE_BULK,
            timeout_ms=1600,
        )

    @staticmethod
    def command(code: int, value: int = 0, extra: int = 0) -> bytes:
        return bytes((0xC7, 0xA3, code & 0xFF, value & 0xFF, extra & 0xFF, 0, 0, 0))

    def _request(self, code: int, matcher: Any) -> bytes:
        command = self.command(code)
        self.transport.write(command)
        frames: list[bytes] = []
        # The endpoint is also used for asynchronous button/status frames.
        # Drain a bounded number of such frames until the requested page is
        # observed instead of interpreting the first frame unconditionally.
        for _ in range(10):
            frame = self.transport.read(8)
            frames.append(frame)
            if matcher(frame):
                return frame
        raise DeviceTransientError(frames)

    def _set(self, code: int, value: int, extra: int = 0) -> None:
        self.transport.write(self.command(code, value, extra))

    def query_version(self) -> str:
        frame = self._request(0x05, lambda item: len(item) == 8 and item[2] == 0x05)
        return _version_v(frame)

    def close(self) -> None:
        self.transport.close()


class H0Driver(EightByteBulkDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 100, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_5),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        range_setting("brightness", "Brightness", "Display", 0, 10),
        enum_setting("screen_timeout", "Screen timeout", "Display", SCREEN_TIMEOUT_5),
        enum_setting("orientation", "Orientation", "Display", ORIENTATION_2),
    )
    _commands = {
        "volume": 0x01,
        "filter": 0x02,
        "gain": 0x03,
        "brightness": 0x06,
        "orientation": 0x07,
        "screen_timeout": 0x08,
    }

    def read_state(self) -> DeviceSnapshot:
        audio = self._request(0xF0, lambda frame: frame[1] == 0xF0)
        display = self._request(0xF1, lambda frame: frame[1] == 0xF1)
        balance = -audio[5] if audio[5] else audio[6]
        values = {
            "volume": audio[2],
            "filter": audio[3],
            "gain": audio[4],
            "balance": balance,
            "screen_timeout": audio[7],
            "brightness": display[2],
            "orientation": display[3],
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        return self.remember(
            DeviceSnapshot(values=values, raw_frames=(audio, display))
        )

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "balance":
            left, right = _balance_bytes(value)
            self._set(0x04, left, right)
        else:
            self._set(self._commands[key], value)
        time.sleep(0.035)
        return self.read_state()


PLAY_MODES = (
    EnumChoice(0, "Sequential"),
    EnumChoice(1, "Single track"),
    EnumChoice(2, "Shuffle"),
    EnumChoice(3, "List loop"),
)


class H7Driver(EightByteBulkDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 100, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_3),
        enum_setting("filter", "Digital filter", "Audio", ESS_FILTERS_6),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        bool_setting("synclink", "SyncLink", "Behavior"),
        enum_setting("play_mode", "Play mode", "Behavior", PLAY_MODES),
        enum_setting(
            "auto_power_off",
            "Automatic power off",
            "Behavior",
            (
                EnumChoice(0, "Disabled"),
                EnumChoice(1, "15 minutes"),
                EnumChoice(2, "30 minutes"),
                EnumChoice(3, "1 hour"),
                EnumChoice(4, "2 hours"),
            ),
        ),
        range_setting("brightness", "Brightness", "Display", 0, 10),
        enum_setting("orientation", "Orientation", "Display", ORIENTATION_2),
        enum_setting(
            "screen_timeout",
            "Screen timeout",
            "Display",
            (
                EnumChoice(0, "Always on"),
                EnumChoice(1, "10 seconds"),
                EnumChoice(2, "20 seconds"),
                EnumChoice(3, "30 seconds"),
                EnumChoice(4, "60 seconds"),
            ),
        ),
        readonly_setting(
            "battery_level",
            "Battery level",
            "Device",
            description="Firmware battery-level code reported by the H7.",
        ),
    )
    _commands = {
        "volume": 0x01,
        "filter": 0x02,
        "gain": 0x03,
        "synclink": 0x06,
        "play_mode": 0x07,
        "auto_power_off": 0x08,
        "brightness": 0x09,
        "orientation": 0x0A,
        "screen_timeout": 0x0B,
    }

    @staticmethod
    def _battery(raw: int) -> int:
        # Newer firmware packs battery in the high nibble and tone in the low
        # nibble. Older firmware returns the battery level directly.
        value = raw >> 4 if raw > 0x0F else raw
        return max(0, min(15, value))

    def read_state(self) -> DeviceSnapshot:
        audio = self._request(0xF0, lambda frame: frame[1] == 0xF0)
        system = self._request(0xF1, lambda frame: frame[1] == 0xF1)
        balance = -audio[5] if audio[5] else audio[6]
        values: dict[str, int | str] = {
            "volume": audio[2],
            "filter": audio[3],
            "gain": audio[4],
            "balance": balance,
            "screen_timeout": audio[7],
            "synclink": system[2],
            "play_mode": system[3],
            "auto_power_off": system[4],
            "brightness": system[5],
            "orientation": system[6],
            "battery_level": str(self._battery(system[7])),
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        return self.remember(
            DeviceSnapshot(values=values, raw_frames=(audio, system))
        )

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "balance":
            left, right = _balance_bytes(value)
            self._set(0x04, left, right)
        else:
            self._set(self._commands[key], value)
        time.sleep(0.035)
        return self.read_state()


class EH3Driver(EightByteBulkDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 100, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_3),
        enum_setting("filter", "Digital filter", "Audio", EH3_FILTERS),
        range_setting("balance", "Channel balance", "Audio", -10, 10),
        bool_setting("synclink", "SyncLink", "Behavior"),
        enum_setting("play_mode", "Play mode", "Behavior", PLAY_MODES),
        enum_setting(
            "src",
            "Sample-rate conversion",
            "Output",
            (
                EnumChoice(0, "Bypass"),
                EnumChoice(1, "DSD512"),
                EnumChoice(2, "DSD256"),
                EnumChoice(3, "DSD128"),
                EnumChoice(4, "DSD64"),
                EnumChoice(5, "768 kHz"),
                EnumChoice(6, "384 kHz"),
                EnumChoice(7, "192 kHz"),
            ),
        ),
        range_setting("brightness", "Brightness", "Display", 0, 10),
        enum_setting(
            "output",
            "Output mode",
            "Output",
            (
                EnumChoice(0, "Pre-amplifier output"),
                EnumChoice(1, "Line output"),
                EnumChoice(2, "Headphone output"),
            ),
        ),
        enum_setting(
            "iis_mode",
            "I²S input mode",
            "Input",
            (
                EnumChoice(0, "ET3 mode"),
                EnumChoice(1, "Mode 1"),
                EnumChoice(2, "Mode 2"),
                EnumChoice(3, "Mode 3"),
                EnumChoice(4, "Mode 4"),
            ),
        ),
    )
    _commands = {
        "volume": 0x01,
        "filter": 0x02,
        "gain": 0x03,
        "synclink": 0x06,
        "play_mode": 0x07,
        "src": 0x08,
        "brightness": 0x09,
        "output": 0x0A,
        "iis_mode": 0x0B,
    }

    def read_state(self) -> DeviceSnapshot:
        audio = self._request(0xF0, lambda frame: frame[1] == 0xF0)
        system = self._request(0xF1, lambda frame: frame[1] == 0xF1)
        balance = -audio[5] if audio[5] else audio[6]
        values = {
            "volume": audio[2],
            "filter": audio[3],
            "gain": audio[4],
            "balance": balance,
            "synclink": audio[7],
            "play_mode": system[2],
            "src": system[3],
            "brightness": system[4],
            "output": system[5],
            "iis_mode": system[6],
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        return self.remember(
            DeviceSnapshot(values=values, raw_frames=(audio, system))
        )

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        if key == "balance":
            left = -value if value < 0 else 0
            right = value if value > 0 else 0
            self._set(0x04, left, right)
        else:
            self._set(self._commands[key], value)
        time.sleep(0.035)
        return self.read_state()


# ---------------------------------------------------------------------------
# UA Mini: HID SET_REPORT + interrupt-IN protocol


UA_MINI_FILTERS = (
    EnumChoice(0, "Fast roll-off"),
    EnumChoice(1, "Slow roll-off"),
    EnumChoice(2, "Low-latency fast roll-off"),
    EnumChoice(3, "Low-latency slow roll-off"),
    EnumChoice(4, "Non-oversampling / bypass"),
)
UA_MINI_FILTER_RAW = (1, 2, 4, 32, 64)


class UAMiniDriver(DeviceDriver):
    settings = (
        range_setting("volume", "Hardware volume", "Audio", 0, 100, prominent=True),
        enum_setting("gain", "Gain", "Audio", GAIN_2),
        enum_setting("filter", "Digital filter", "Audio", UA_MINI_FILTERS),
        range_setting("balance", "Channel balance", "Audio", -12, 12),
        enum_setting(
            "usb_mode",
            "USB audio mode",
            "Behavior",
            (
                EnumChoice(1, "USB Audio Class 2"),
                EnumChoice(2, "USB Audio Class 1"),
            ),
        ),
        readonly_setting("sample_rate", "Sample rate", "Device"),
    )
    poll_interval = 2.5

    def __init__(self, detected: DetectedDevice):
        super().__init__(detected)
        self.transport = HIDControlInterruptTransport(detected, timeout_ms=2200)
        self._sequence = 5
        self._gain = 1
        self._volume = 50
        self._balance = 0

    def _next_sequence(self) -> int:
        self._sequence = (self._sequence + 1) & 0xFF
        return self._sequence

    def _exchange(self, report: bytearray) -> bytes:
        sequence = report[0]
        frames: list[bytes] = []
        self.transport.write_report(bytes(report))
        for _ in range(5):
            frame = self.transport.read_report(16)
            frames.append(frame)
            if len(frame) >= 9 and frame[6] == sequence:
                return frame
        raise DeviceTransientError(frames)

    def _eeprom_read(self, offset: int, count: int) -> bytes:
        sequence = self._next_sequence()
        report = bytearray(16)
        report[0] = sequence
        report[1] = 0x12
        report[2] = 0xE4
        report[3] = 0xA2
        report[4] = (offset >> 8) & 0xFF
        report[5] = offset & 0xFF
        report[6] = count & 0xFF
        frame = self._exchange(report)
        if frame[7] < count:
            raise DeviceProtocolError(
                f"UA Mini returned {frame[7]} bytes for EEPROM read of {count}"
            )
        return frame[8 : 8 + count]

    def _eeprom_write(self, offset: int, data: bytes) -> None:
        if not 1 <= len(data) <= 8:
            raise ValueError("UA Mini EEPROM writes support one to eight bytes")
        sequence = self._next_sequence()
        report = bytearray(16)
        report[0] = sequence
        report[1] = 0x11
        report[2] = 0xA0
        report[3] = 0xA2
        report[4] = (offset >> 8) & 0xFF
        report[5] = offset & 0xFF
        report[6] = len(data)
        report[7 : 7 + len(data)] = data
        self._exchange(report)

    def _i2c_write(self, offset: int, data: bytes) -> None:
        if not 1 <= len(data) <= 5:
            raise ValueError("UA Mini I²C writes support one to five data bytes")
        sequence = self._next_sequence()
        report = bytearray(16)
        report[0] = sequence
        report[1] = 0x11
        report[2] = 0x80
        report[3] = 0x60
        report[6] = len(data) + 4
        report[7] = (offset >> 16) & 0xFF
        report[8] = (offset >> 8) & 0xFF
        report[9] = offset & 0xFF
        report[10] = 1
        report[11 : 11 + len(data)] = data
        self._exchange(report)

    @staticmethod
    def _divider(gain: int) -> int:
        return 72 if gain else 114

    @classmethod
    def decode_volume_balance(
        cls, first: int, second: int, gain: int
    ) -> tuple[int, int]:
        divider = cls._divider(gain)
        first = 0 if first == 0xFF or first > divider else first
        second = 0 if second == 0xFF or second > divider else second
        base = min(first, second)
        volume = round((divider - base) * 100 / divider)
        step = (divider - base) // 12
        if first == second or step <= 0:
            balance = 0
        else:
            amount = min(12, abs(first - second) // step)
            balance = amount if first > second else -amount
        return max(0, min(100, volume)), balance

    @classmethod
    def encode_volume_balance(
        cls, volume: int, balance: int, gain: int
    ) -> tuple[int, int]:
        divider = cls._divider(gain)
        base = round((100 - volume) * divider / 100)
        step = (divider - base) // 12
        first = base
        second = base
        if balance > 0:
            first = min(255, base + step * balance)
        elif balance < 0:
            second = min(255, base + step * abs(balance))
        return first, second

    def _write_volume_balance(self, volume: int, balance: int, gain: int) -> None:
        first, second = self.encode_volume_balance(volume, balance, gain)
        self._eeprom_write(16, bytes((first, second)))
        time.sleep(0.200)
        # Eddict writes channel order reversed to the live DAC I²C register.
        self._i2c_write(589825, bytes((second, first)))

    def read_state(self) -> DeviceSnapshot:
        gain = int(self._eeprom_read(72, 1)[0] != 0)
        time.sleep(0.050)
        volume_data = self._eeprom_read(16, 2)
        time.sleep(0.050)
        filter_raw = self._eeprom_read(514, 1)[0]
        time.sleep(0.050)
        usb_mode = self._eeprom_read(71, 2)[0]
        time.sleep(0.050)
        sample_bytes = self._eeprom_read(32, 4)
        try:
            filter_index = UA_MINI_FILTER_RAW.index(filter_raw)
        except ValueError:
            filter_index = 0
        volume, balance = self.decode_volume_balance(
            volume_data[0], volume_data[1], gain
        )
        sample_rate = int.from_bytes(sample_bytes, "little", signed=False)
        sample_text = (
            f"{sample_rate / 1000:g} kHz" if sample_rate else "—"
        )
        values: dict[str, int | str] = {
            "volume": volume,
            "gain": gain,
            "filter": filter_index,
            "balance": balance,
            "usb_mode": usb_mode if usb_mode in (1, 2) else 1,
            "sample_rate": sample_text,
        }
        for spec in self.settings:
            spec.validate(values[spec.key])
        self._gain, self._volume, self._balance = gain, volume, balance
        return self.remember(DeviceSnapshot(values=values))

    def set_setting(self, key: str, value: int) -> DeviceSnapshot:
        value = self.validate_setting(key, value)
        snapshot = self.cached_or_read()
        current_volume = int(snapshot.values.get("volume", self._volume))
        current_balance = int(snapshot.values.get("balance", self._balance))
        current_gain = int(snapshot.values.get("gain", self._gain))
        if key == "volume":
            current_volume = value
            self._write_volume_balance(current_volume, current_balance, current_gain)
        elif key == "balance":
            current_balance = value
            self._write_volume_balance(current_volume, current_balance, current_gain)
        elif key == "gain":
            current_gain = value
            self._eeprom_write(72, bytes((value,)))
            time.sleep(0.200)
            self._write_volume_balance(current_volume, current_balance, current_gain)
        elif key == "filter":
            raw = UA_MINI_FILTER_RAW[value]
            self._eeprom_write(514, bytes((raw,)))
            time.sleep(0.200)
            self._i2c_write(589824, bytes((raw,)))
        elif key == "usb_mode":
            self._eeprom_write(71, bytes((value,)))
        else:
            raise KeyError(key)
        time.sleep(0.080)
        return self.read_state()

    def query_version(self) -> str:
        value = self.transport.bcd_device()
        return f"V {(value >> 8) & 0xFF}.{value & 0xFF:02d}"

    def close(self) -> None:
        self.transport.close()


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
