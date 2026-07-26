"""Reusable PyUSB transports for the recovered Shanling protocols."""

from __future__ import annotations

import errno
from threading import RLock
import time
from typing import Callable

import usb.core
import usb.util

from .device_model import (
    DetectedDevice,
    DeviceBackendError,
    DeviceBusyError,
    DeviceNotFoundError,
    DevicePermissionError,
    DeviceProtocolError,
    DeviceTimeoutError,
)


class USBTransport:
    def __init__(self, detected: DetectedDevice, timeout_ms: int = 1500):
        self.detected = detected
        self.timeout_ms = timeout_ms
        self._device: usb.core.Device | None = None
        self._lock = RLock()

    def _matches_address(self, device: usb.core.Device) -> bool:
        return device.bus == self.detected.bus and device.address == self.detected.address

    def device(self) -> usb.core.Device:
        if self._device is not None:
            return self._device
        try:
            found = usb.core.find(
                idVendor=self.detected.vendor_id,
                idProduct=self.detected.product_id,
                custom_match=self._matches_address,
            )
        except usb.core.NoBackendError as error:
            raise DeviceBackendError("No usable libusb-1.0 backend was found") from error
        except usb.core.USBError as error:
            raise self.map_usb_error(error) from error
        if found is None:
            raise DeviceNotFoundError(f"{self.detected.product} is no longer connected")
        self._device = found
        return found

    def drop(self) -> None:
        device, self._device = self._device, None
        if device is not None:
            try:
                usb.util.dispose_resources(device)
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self.drop()

    def map_usb_error(self, error: usb.core.USBError) -> Exception:
        code = getattr(error, "errno", None)
        backend = getattr(error, "backend_error_code", None)
        text = str(error).casefold()
        if code in {errno.EACCES, errno.EPERM, 13} or "access denied" in text:
            return DevicePermissionError(self.detected.node)
        if code in {errno.ENODEV, errno.ENOENT, 19} or "no such device" in text:
            self.drop()
            return DeviceNotFoundError(f"{self.detected.product} was disconnected")
        if code in {errno.ETIMEDOUT, 110} or backend == -7 or "timed out" in text:
            return DeviceTimeoutError(f"USB request to {self.detected.product} timed out")
        if code in {errno.EBUSY, 16} or backend == -6 or "busy" in text:
            return DeviceBusyError(
                f"The control interface of {self.detected.product} is busy"
            )
        if code in {errno.EPIPE, 32} or backend == -9 or "pipe" in text:
            self.drop()
            return DeviceProtocolError(
                f"{self.detected.product} rejected the USB request (STALL)"
            )
        return DeviceProtocolError(f"USB communication failed: {error}")


class VendorControlTransport(USBTransport):
    """Endpoint-zero vendor control transfer used by UA1–UA5."""

    def exchange(
        self,
        payload: bytes,
        response_length: int,
        *,
        delay: float = 0.010,
        out_type: int = 0x43,
        out_request: int = 0xA0,
        in_type: int = 0xC3,
        in_request: int = 0xA1,
        value: int = 0,
        index: int = 0x09A0,
    ) -> bytes:
        with self._lock:
            try:
                device = self.device()
                written = device.ctrl_transfer(
                    out_type,
                    out_request,
                    value,
                    index,
                    payload,
                    timeout=self.timeout_ms,
                )
                if int(written) != len(payload):
                    raise DeviceProtocolError(
                        f"Only {written} of {len(payload)} command bytes were sent"
                    )
                if delay:
                    time.sleep(delay)
                result = bytes(
                    device.ctrl_transfer(
                        in_type,
                        in_request,
                        value,
                        index,
                        response_length,
                        timeout=self.timeout_ms,
                    )
                )
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if len(result) != response_length:
                raise DeviceProtocolError(
                    f"Expected {response_length} reply bytes, received {len(result)}"
                )
            return result

    def send_only(
        self,
        payload: bytes,
        *,
        out_type: int = 0x43,
        out_request: int = 0xA0,
        value: int = 0,
        index: int = 0x09A0,
    ) -> None:
        with self._lock:
            try:
                written = self.device().ctrl_transfer(
                    out_type,
                    out_request,
                    value,
                    index,
                    payload,
                    timeout=self.timeout_ms,
                )
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if int(written) != len(payload):
                raise DeviceProtocolError(
                    f"Only {written} of {len(payload)} command bytes were sent"
                )

    def write_control(
        self,
        payload: bytes,
        *,
        out_type: int = 0x43,
        out_request: int = 0xA0,
        value: int = 0,
        index: int = 0x09A0,
    ) -> None:
        self.send_only(
            payload,
            out_type=out_type,
            out_request=out_request,
            value=value,
            index=index,
        )

    def read_control(
        self,
        response_length: int,
        *,
        in_type: int = 0xC3,
        in_request: int = 0xA1,
        value: int = 0,
        index: int = 0x09A0,
    ) -> bytes:
        with self._lock:
            try:
                result = bytes(
                    self.device().ctrl_transfer(
                        in_type,
                        in_request,
                        value,
                        index,
                        response_length,
                        timeout=self.timeout_ms,
                    )
                )
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if len(result) != response_length:
                raise DeviceProtocolError(
                    f"Expected {response_length} reply bytes, received {len(result)}"
                )
            return result


class ClaimedEndpointTransport(USBTransport):
    """Claim an interface and provide synchronous endpoint reads/writes."""

    def __init__(
        self,
        detected: DetectedDevice,
        interface_numbers: tuple[int, ...],
        *,
        endpoint_type: int | None = None,
        timeout_ms: int = 1500,
    ):
        super().__init__(detected, timeout_ms)
        self.interface_numbers = interface_numbers
        self.endpoint_type = endpoint_type
        self._interface_number: int | None = None
        self._endpoint_in: int | None = None
        self._endpoint_out: int | None = None
        self._detached = False

    def _prepare(self) -> tuple[usb.core.Device, int, int]:
        device = self.device()
        if self._endpoint_in is not None and self._endpoint_out is not None:
            return device, self._endpoint_in, self._endpoint_out
        try:
            configuration = device.get_active_configuration()
        except usb.core.USBError as error:
            try:
                device.set_configuration()
                configuration = device.get_active_configuration()
            except usb.core.USBError as set_error:
                raise self.map_usb_error(set_error) from set_error

        selected = None
        for number in self.interface_numbers:
            for interface in configuration:
                if interface.bInterfaceNumber == number and interface.bAlternateSetting == 0:
                    selected = interface
                    break
            if selected is not None:
                break
        if selected is None:
            raise DeviceProtocolError(
                f"No control interface {self.interface_numbers} was found on "
                f"{self.detected.product}"
            )

        endpoint_in = None
        endpoint_out = None
        for endpoint in selected:
            if self.endpoint_type is not None:
                transfer_type = endpoint.bmAttributes & 0x03
                if transfer_type != self.endpoint_type:
                    continue
            direction = usb.util.endpoint_direction(endpoint.bEndpointAddress)
            if direction == usb.util.ENDPOINT_IN and endpoint_in is None:
                endpoint_in = endpoint.bEndpointAddress
            elif direction == usb.util.ENDPOINT_OUT and endpoint_out is None:
                endpoint_out = endpoint.bEndpointAddress
        if endpoint_in is None or endpoint_out is None:
            raise DeviceProtocolError(
                f"The control interface of {self.detected.product} lacks IN/OUT endpoints"
            )

        number = selected.bInterfaceNumber
        try:
            if device.is_kernel_driver_active(number):
                device.detach_kernel_driver(number)
                self._detached = True
        except (NotImplementedError, usb.core.USBError):
            pass
        try:
            usb.util.claim_interface(device, number)
        except usb.core.USBError as error:
            raise self.map_usb_error(error) from error

        self._interface_number = number
        self._endpoint_in = endpoint_in
        self._endpoint_out = endpoint_out
        return device, endpoint_in, endpoint_out

    def write(self, payload: bytes) -> None:
        with self._lock:
            device, _, endpoint_out = self._prepare()
            try:
                written = device.write(endpoint_out, payload, timeout=self.timeout_ms)
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if int(written) != len(payload):
                raise DeviceProtocolError(
                    f"Only {written} of {len(payload)} endpoint bytes were sent"
                )

    def read(self, length: int, *, timeout_ms: int | None = None) -> bytes:
        with self._lock:
            device, endpoint_in, _ = self._prepare()
            try:
                response = bytes(
                    device.read(
                        endpoint_in,
                        length,
                        timeout=timeout_ms or self.timeout_ms,
                    )
                )
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if len(response) < length:
                raise DeviceProtocolError(
                    f"Expected {length} endpoint bytes, received {len(response)}"
                )
            return response[:length]

    def exchange(self, payload: bytes, response_length: int) -> bytes:
        with self._lock:
            self.write(payload)
            return self.read(response_length)

    def close(self) -> None:
        with self._lock:
            device = self._device
            number = self._interface_number
            if device is not None and number is not None:
                try:
                    usb.util.release_interface(device, number)
                except Exception:
                    pass
                if self._detached:
                    try:
                        device.attach_kernel_driver(number)
                    except Exception:
                        pass
            self._interface_number = None
            self._endpoint_in = None
            self._endpoint_out = None
            self._detached = False
            self.drop()


class HIDControlInterruptTransport(USBTransport):
    """HID class SET_REPORT writes paired with interrupt-IN replies.

    UA Mini exposes a HID interface with an interrupt input endpoint but sends
    commands through the default control endpoint.  Eddict Player claims that
    HID interface, issues SET_REPORT (0x21/0x09, value 0x0200), then receives a
    16-byte reply from the interrupt endpoint.
    """

    def __init__(
        self,
        detected: DetectedDevice,
        *,
        report_size: int = 16,
        timeout_ms: int = 1500,
    ):
        super().__init__(detected, timeout_ms)
        self.report_size = report_size
        self._interface_number: int | None = None
        self._endpoint_in: int | None = None
        self._detached = False

    def _prepare(self) -> tuple[usb.core.Device, int, int]:
        device = self.device()
        if self._interface_number is not None and self._endpoint_in is not None:
            return device, self._interface_number, self._endpoint_in

        try:
            configuration = device.get_active_configuration()
        except usb.core.USBError:
            try:
                device.set_configuration()
                configuration = device.get_active_configuration()
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error

        selected = None
        endpoint_in = None
        for interface in configuration:
            if interface.bAlternateSetting != 0 or interface.bInterfaceClass != 3:
                continue
            for endpoint in interface:
                transfer_type = endpoint.bmAttributes & 0x03
                direction = usb.util.endpoint_direction(endpoint.bEndpointAddress)
                if (
                    transfer_type == usb.util.ENDPOINT_TYPE_INTR
                    and direction == usb.util.ENDPOINT_IN
                ):
                    selected = interface
                    endpoint_in = endpoint.bEndpointAddress
                    break
            if selected is not None:
                break

        if selected is None or endpoint_in is None:
            raise DeviceProtocolError(
                f"No HID interrupt-IN control interface was found on "
                f"{self.detected.product}"
            )

        number = int(selected.bInterfaceNumber)
        try:
            if device.is_kernel_driver_active(number):
                device.detach_kernel_driver(number)
                self._detached = True
        except (NotImplementedError, usb.core.USBError):
            pass
        try:
            usb.util.claim_interface(device, number)
        except usb.core.USBError as error:
            raise self.map_usb_error(error) from error

        self._interface_number = number
        self._endpoint_in = int(endpoint_in)
        return device, number, int(endpoint_in)

    def write_report(self, payload: bytes) -> None:
        if len(payload) != self.report_size:
            raise ValueError(
                f"HID report must contain {self.report_size} bytes, got {len(payload)}"
            )
        with self._lock:
            device, _interface_number, _endpoint_in = self._prepare()
            try:
                # Android's implementation sends wIndex=0 even though the HID
                # interface itself is usually interface 2. Preserve that wire
                # format for compatibility with both UA Mini USB modes.
                written = device.ctrl_transfer(
                    0x21,
                    0x09,
                    0x0200,
                    0,
                    payload,
                    timeout=self.timeout_ms,
                )
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if int(written) != len(payload):
                raise DeviceProtocolError(
                    f"Only {written} of {len(payload)} HID bytes were sent"
                )

    def read_report(self, length: int | None = None) -> bytes:
        expected = length or self.report_size
        with self._lock:
            device, _interface_number, endpoint_in = self._prepare()
            try:
                result = bytes(
                    device.read(endpoint_in, expected, timeout=self.timeout_ms)
                )
            except usb.core.USBError as error:
                raise self.map_usb_error(error) from error
            if len(result) < expected:
                raise DeviceProtocolError(
                    f"Expected at least {expected} HID reply bytes, received {len(result)}"
                )
            return result[:expected]

    def exchange(self, payload: bytes, response_length: int | None = None) -> bytes:
        with self._lock:
            self.write_report(payload)
            return self.read_report(response_length)

    def bcd_device(self) -> int:
        with self._lock:
            device, _, _ = self._prepare()
            return int(device.bcdDevice)

    def close(self) -> None:
        with self._lock:
            device = self._device
            number = self._interface_number
            if device is not None and number is not None:
                try:
                    usb.util.release_interface(device, number)
                except Exception:
                    pass
                if self._detached:
                    try:
                        device.attach_kernel_driver(number)
                    except Exception:
                        pass
            self._interface_number = None
            self._endpoint_in = None
            self._detached = False
            self.drop()
