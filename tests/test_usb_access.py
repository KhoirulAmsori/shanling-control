from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from tests._usb_stub import install

install()

from shanling_control import usb_access  # noqa: E402
from shanling_control.device_model import DetectedDevice, DeviceProfile  # noqa: E402

PROFILE = DeviceProfile(
    "ua4", "Shanling UA4", (0x3026,), ("Shanling UA4",), "ua4", "x"
)
DEVICE = DetectedDevice(
    PROFILE, 0x20B1, 0x3026, 1, 2, "Shanling UA4", "Shanling", "S", "1-2"
)


class GrantErrorPathTests(unittest.TestCase):
    """Every failure path must surface a translated USBAccessError.

    A `for _ in range(...)` loop in this function used to shadow the gettext
    function imported at module level, turning `_` into a function-local. That
    made every _("...") call raise UnboundLocalError before the loop and
    TypeError after it, so no failure ever reported its real cause.
    """

    def test_user_lookup_failure_reports_cleanly(self) -> None:
        node = Path("/dev/bus/usb/001/002")
        with (
            patch.object(usb_access, "validate_device_node", return_value=node),
            patch.object(usb_access.pwd, "getpwuid", side_effect=KeyError("no uid")),
        ):
            with self.assertRaises(usb_access.USBAccessError) as caught:
                usb_access.grant_temporary_access(DEVICE)
        self.assertIn("login user", str(caught.exception))

    def test_device_still_inaccessible_reports_cleanly(self) -> None:
        class Done:
            returncode = 0

            def poll(self):
                return 0

            def communicate(self):
                return "", ""

        node = Path("/dev/bus/usb/001/002")
        denied = OSError(13, "Permission denied")
        with (
            patch.object(usb_access, "validate_device_node", return_value=node),
            patch.object(usb_access, "_open_rw_error", return_value=denied),
            patch.object(usb_access, "_authorization_command", return_value=["/bin/true"]),
            patch.object(usb_access.subprocess, "Popen", return_value=Done()),
            patch.object(usb_access.time, "sleep", lambda _seconds: None),
        ):
            with self.assertRaises(usb_access.USBAccessError) as caught:
                usb_access.grant_temporary_access(DEVICE)
        self.assertIn("still not accessible", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
