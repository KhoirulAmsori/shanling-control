"""Shanling Control: metadata constants shared by the UI, packaging and tests.

This module must stay import-cheap and dependency-free. ``pyproject.toml`` reads
``APP_VERSION`` from it at build time, so it must never import ``gi`` or ``usb``.
"""

from __future__ import annotations

APP_ID = "io.github.shanlingusbcontrol.ShanlingUSBControl"
APP_NAME = "Shanling USB Control"
APP_VERSION = "1.0.0"
GETTEXT_DOMAIN = "shanling-usb-control"
USB_VENDOR_ID = 0x20B1
USB_VENDOR_TEXT = "20b1"
PROJECT_URL = "https://github.com/shanling-usb-control/shanling-usb-control"
