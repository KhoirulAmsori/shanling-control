#!/usr/bin/env python3
"""PolicyKit-backed temporary ACLs for supported Shanling USB devices.

The graphical process remains unprivileged.  A tiny standard-library-only
helper is started through ``pkexec``.  It validates the exact USB character
node, verifies its VID/PID again after authentication, and grants only the
calling UID read/write access to that one dynamic device node.
"""

from __future__ import annotations

import os
import pwd
import re
import shlex
import stat
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Final

from .device_model import DetectedDevice
from .i18n import _

USB_CHARACTER_MAJOR: Final[int] = 189
USB_ADDRESSES_PER_BUS: Final[int] = 128
NODE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^/dev/bus/usb/(?P<bus>\d{3})/(?P<device>\d{3})$"
)
SYSFS_ROOT: Final[Path] = Path("/sys/bus/usb/devices")
AUTH_TIMEOUT: Final[int] = 180

_TRUSTED: Final[dict[str, tuple[str, ...]]] = {
    "pkexec": ("/usr/bin/pkexec", "/bin/pkexec"),
    "setfacl": ("/usr/bin/setfacl", "/bin/setfacl"),
    "getfacl": ("/usr/bin/getfacl", "/bin/getfacl"),
}

_HELPER_NAME: Final[str] = "shanling-control-authorize"
_INSTALLED_HELPER: Final[Path] = Path("/usr/libexec") / _HELPER_NAME
_SOURCE_HELPER: Final[Path] = Path(__file__).resolve().parent.parent / "data" / _HELPER_NAME


class USBAccessError(RuntimeError):
    pass


class USBAccessCancelledError(USBAccessError):
    pass


class USBAccessUnavailableError(USBAccessError):
    pass


@dataclass(frozen=True, slots=True)
class AccessGrant:
    node: str
    uid: int
    username: str
    acl: str


def _debug(message: str) -> None:
    if os.environ.get("SHANLING_CONTROL_DEBUG"):
        print(f"[Shanling USB access] {message}", file=sys.stderr, flush=True)


def _trusted_executable(name: str, *, required: bool = True) -> Path | None:
    for candidate in _TRUSTED.get(name, ()):
        try:
            path = Path(candidate).resolve(strict=True)
            metadata = path.stat()
        except OSError:
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0:
            continue
        if metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            continue
        if os.access(path, os.X_OK):
            return path
    if not required:
        return None
    if name == "setfacl":
        raise USBAccessUnavailableError(
            _("A trusted setfacl executable was not found. Install the acl package")
        )
    raise USBAccessUnavailableError(
        _("A trusted {name} executable was not found").format(name=name)
    )


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii", errors="replace").strip().lower()
    except OSError:
        return None


def _usb_minor(bus: int, device: int) -> int:
    if not 1 <= bus <= 999 or not 1 <= device < USB_ADDRESSES_PER_BUS:
        raise USBAccessError(_("The USB bus or device address is invalid"))
    return (bus - 1) * USB_ADDRESSES_PER_BUS + device - 1


def _matching_sysfs_device(
    bus: int,
    device: int,
    root: Path = SYSFS_ROOT,
) -> Path | None:
    try:
        entries: Iterable[Path] = root.iterdir()
    except OSError:
        return None
    for entry in entries:
        try:
            if int((entry / "busnum").read_text().strip()) != bus:
                continue
            if int((entry / "devnum").read_text().strip()) != device:
                continue
        except (OSError, ValueError):
            continue
        return entry
    return None


def validate_device_node(
    detected: DetectedDevice,
    *,
    sysfs_root: Path = SYSFS_ROOT,
) -> Path:
    node = detected.node
    match = NODE_PATTERN.fullmatch(node)
    if match is None:
        raise USBAccessError(_("Refusing an invalid USB device path: {node}").format(node=node))
    bus = int(match.group("bus"))
    address = int(match.group("device"))
    if (bus, address) != (detected.bus, detected.address):
        raise USBAccessError(_("The selected USB address changed"))
    expected_minor = _usb_minor(bus, address)
    path = Path(node)
    try:
        metadata = path.lstat()
    except OSError as error:
        raise USBAccessError(
            _("Could not inspect {node}: {error}").format(node=node, error=error)
        ) from error
    if not stat.S_ISCHR(metadata.st_mode):
        raise USBAccessError(_("The selected path is not a USB character device"))
    if (
        os.major(metadata.st_rdev) != USB_CHARACTER_MAJOR
        or os.minor(metadata.st_rdev) != expected_minor
    ):
        raise USBAccessError(_("The selected path is not the expected USB device node"))
    entry = _matching_sysfs_device(bus, address, sysfs_root)
    if entry is None:
        raise USBAccessError(_("The selected USB device is no longer connected"))
    vendor = _read_text(entry / "idVendor")
    product = _read_text(entry / "idProduct")
    if vendor != f"{detected.vendor_id:04x}" or product != f"{detected.product_id:04x}":
        raise USBAccessError(_("The USB address now belongs to another device"))
    return path


def _open_rw_error(path: Path) -> OSError | None:
    try:
        fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
    except OSError as error:
        return error
    os.close(fd)
    return None


def _acl_snapshot(path: Path) -> str:
    getfacl = _trusted_executable("getfacl", required=False)
    if getfacl is None:
        return ""
    try:
        result = subprocess.run(
            [str(getfacl), "-cp", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip()


def _authorization_helper() -> Path:
    """Locate the privileged helper, preferring the packaged system copy.

    A root-executed program that an unprivileged user can rewrite would be a
    privilege-escalation hole, so a candidate is rejected unless it is a
    regular file that is not group- or world-writable. The system copy must
    additionally be owned by root; the in-tree copy is accepted without that
    check so the application still works when run from a git checkout.
    """

    for candidate, require_root in ((_INSTALLED_HELPER, True), (_SOURCE_HELPER, False)):
        try:
            path = candidate.resolve(strict=True)
            metadata = path.stat()
        except OSError:
            continue
        if not stat.S_ISREG(metadata.st_mode):
            continue
        if metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            continue
        if require_root and metadata.st_uid != 0:
            continue
        if os.access(path, os.X_OK):
            return path
    raise USBAccessUnavailableError(
        _("The privileged authorization helper was not found")
    )


def _authorization_command(detected: DetectedDevice) -> list[str]:
    pkexec = _trusted_executable("pkexec")
    _trusted_executable("setfacl")
    return [
        str(pkexec),
        str(_authorization_helper()),
        detected.node,
        f"{detected.vendor_id:04x}",
        f"{detected.product_id:04x}",
    ]


def make_permission_command(detected: DetectedDevice) -> str:
    validate_device_node(detected)
    return shlex.join(_authorization_command(detected))


def _terminate(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=2)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            process.kill()
        except ProcessLookupError:
            pass


def grant_temporary_access(
    detected: DetectedDevice,
    *,
    cancel_event: Event | None = None,
) -> AccessGrant:
    path = validate_device_node(detected)
    uid = os.getuid()
    try:
        username = pwd.getpwuid(uid).pw_name
    except KeyError as error:
        raise USBAccessError(_("Could not determine the current login user")) from error

    if _open_rw_error(path) is None:
        return AccessGrant(str(path), uid, username, _acl_snapshot(path))

    try:
        process = subprocess.Popen(
            _authorization_command(detected),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as error:
        raise USBAccessError(
            _("Could not start PolicyKit: {error}").format(error=error)
        ) from error

    deadline = time.monotonic() + AUTH_TIMEOUT
    while process.poll() is None:
        if cancel_event is not None and cancel_event.is_set():
            _terminate(process)
            raise USBAccessCancelledError(_("Authorization was cancelled"))
        if time.monotonic() >= deadline:
            _terminate(process)
            raise USBAccessError(_("The authorization request timed out"))
        time.sleep(0.1)

    stdout, stderr = process.communicate()
    _debug(f"pkexec exit={process.returncode}; stdout={stdout!r}; stderr={stderr!r}")
    if process.returncode == 126:
        raise USBAccessCancelledError(_("Authorization was cancelled"))
    if process.returncode != 0:
        detail = stderr.strip() or stdout.strip()
        message = _("Could not grant USB access")
        raise USBAccessError(f"{message}: {detail}" if detail else message)

    path = validate_device_node(detected)
    last_error: OSError | None = None
    # Must not be named `_`: that is the gettext function imported above, and
    # binding it here would make it a local for this whole function, breaking
    # every _("...") call in it.
    for _attempt in range(30):
        last_error = _open_rw_error(path)
        if last_error is None:
            return AccessGrant(str(path), uid, username, _acl_snapshot(path))
        time.sleep(0.05)
    message = _("PolicyKit completed, but the USB device is still not accessible")
    if last_error is not None:
        message = f"{message}: {last_error}"
    raise USBAccessError(message)
