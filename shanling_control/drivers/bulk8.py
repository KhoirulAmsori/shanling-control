"""Eight-byte bulk-protocol drivers."""

from __future__ import annotations

import time
from typing import Any

import usb.util

from ..device_model import (
    DetectedDevice,
    DeviceSnapshot,
    DeviceTransientError,
    EnumChoice,
)
from ..usb_transport import ClaimedEndpointTransport
from .base import (
    EH3_FILTERS,
    ESS_FILTERS_5,
    ESS_FILTERS_6,
    GAIN_2,
    GAIN_3,
    ORIENTATION_2,
    SCREEN_TIMEOUT_5,
    DeviceDriver,
    _balance_bytes,
    _version_v,
    bool_setting,
    enum_setting,
    range_setting,
    readonly_setting,
)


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


