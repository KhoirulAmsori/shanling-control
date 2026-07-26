"""C7 A3 endpoint-zero vendor-control drivers."""

from __future__ import annotations

import time
from typing import ClassVar

from ..device_model import (
    DetectedDevice,
    DeviceProtocolError,
    DeviceSnapshot,
    DeviceTransientError,
    EnumChoice,
)
from ..usb_transport import VendorControlTransport
from .base import (
    BUTTON_MODES,
    ESS_FILTERS_5,
    ESS_FILTERS_6,
    ESS_FILTERS_7,
    GAIN_2,
    ORIENTATION_2,
    SCREEN_TIMEOUT_5,
    UA1S_FILTERS,
    UA4_FILTERS,
    DeviceDriver,
    _balance_bytes,
    _version_hex,
    enum_setting,
    range_setting,
)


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


