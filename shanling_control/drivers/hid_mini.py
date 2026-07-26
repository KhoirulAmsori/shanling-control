"""UA Mini HID/EEPROM/I2C driver."""

from __future__ import annotations

import time

from ..device_model import (
    DetectedDevice,
    DeviceProtocolError,
    DeviceSnapshot,
    DeviceTransientError,
    EnumChoice,
)
from ..usb_transport import HIDControlInterruptTransport
from .base import (
    GAIN_2,
    DeviceDriver,
    enum_setting,
    range_setting,
    readonly_setting,
)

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


