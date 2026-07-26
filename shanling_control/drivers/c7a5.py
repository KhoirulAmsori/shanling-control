"""C7 A5 endpoint-zero vendor-control drivers."""

from __future__ import annotations

import time
from typing import ClassVar, Final

from ..device_model import (
    DetectedDevice,
    DeviceSnapshot,
    EnumChoice,
)
from ..usb_transport import VendorControlTransport
from .base import (
    _CACHE,
    ESS_FILTERS_7,
    ESS_FILTERS_8,
    GAIN_2,
    DeviceDriver,
    _version_hex,
    enum_setting,
    range_setting,
)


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


