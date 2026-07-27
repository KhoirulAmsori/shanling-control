"""Install a tiny PyUSB stub only when tests run without PyUSB installed."""

from __future__ import annotations

import importlib.util
import sys
import types


def install() -> None:
    # Idempotent: more than one test module calls this, and once the stub is
    # in place find_spec() would raise ValueError on it (the stub modules
    # carry no __spec__).
    if "usb" in sys.modules:
        return
    if importlib.util.find_spec("usb") is not None:
        return
    usb = types.ModuleType("usb")
    usb.__path__ = []  # type: ignore[attr-defined]
    core = types.ModuleType("usb.core")
    util = types.ModuleType("usb.util")
    backend = types.ModuleType("usb.backend")
    backend.__path__ = []  # type: ignore[attr-defined]
    libusb1 = types.ModuleType("usb.backend.libusb1")

    class USBError(Exception):
        errno = None
        backend_error_code = None

    class NoBackendError(Exception):
        pass

    class Device:
        pass

    core.USBError = USBError
    core.NoBackendError = NoBackendError
    core.Device = Device
    core.find = lambda **_kwargs: None
    util.ENDPOINT_IN = 0x80
    util.ENDPOINT_OUT = 0x00
    util.ENDPOINT_TYPE_BULK = 2
    util.ENDPOINT_TYPE_INTR = 3
    util.endpoint_direction = lambda address: address & 0x80
    util.claim_interface = lambda *_args: None
    util.release_interface = lambda *_args: None
    util.dispose_resources = lambda *_args: None
    libusb1.get_backend = lambda: object()

    usb.core = core
    usb.util = util
    usb.backend = backend
    backend.libusb1 = libusb1
    sys.modules.update(
        {
            "usb": usb,
            "usb.core": core,
            "usb.util": util,
            "usb.backend": backend,
            "usb.backend.libusb1": libusb1,
        }
    )
