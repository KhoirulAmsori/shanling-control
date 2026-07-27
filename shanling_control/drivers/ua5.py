"""UA5 drivers, including old/new firmware auto-detection."""

from __future__ import annotations

import time

from ..device_model import (
    DetectedDevice,
    DeviceProtocolError,
    DeviceSnapshot,
    DeviceTimeoutError,
    DeviceTransientError,
    EnumChoice,
)
from ..usb_transport import VendorControlTransport
from .base import (
    ESS_FILTERS_7,
    GAIN_2,
    ORIENTATION_2,
    DeviceDriver,
    _balance_bytes,
    _version_hex,
    bool_setting,
    enum_setting,
    range_setting,
)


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
                # Report the newer-protocol failure: the old-protocol probe
                # is only a fallback and its error is not the useful one.
                raise new_error from None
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


