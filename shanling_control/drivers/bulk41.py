"""41-byte bulk-protocol drivers."""

from __future__ import annotations

import time
from typing import ClassVar

import usb.util

from ..device_model import (
    DetectedDevice,
    DeviceProtocolError,
    DeviceSnapshot,
    EnumChoice,
)
from ..usb_transport import ClaimedEndpointTransport
from .base import (
    BUTTON_MODES,
    ESS_FILTERS_5,
    GAIN_2,
    ORIENTATION_2,
    ORIENTATION_4,
    SCREEN_TIMEOUT_5,
    DeviceDriver,
    bool_setting,
    enum_setting,
    range_setting,
)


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


