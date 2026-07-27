# Changelog

## 1.0.0 - 2026-07-27

First release.

- GTK4/libadwaita application for supported Shanling USB DACs and headphone
  amplifiers, with controls generated from each model's capabilities.
- Permission-free device discovery through sysfs, and switching between
  several attached devices.
- Drivers for UA1, UA1 Pro, UA1 II, UA2, UA3, UA4, UA5, UA6, UA6 II, UA Mini,
  H0, H7 and EH3, plus compatible Eddict-manager profiles for UA1 Plus, UA1s
  and UA2 Plus.
- UA5 old/new firmware auto-detection.
- Endpoint-zero vendor, claimed bulk and HID interrupt transports.
- A udev `uaccess` rule, so a supported device is usable as soon as it is
  plugged in, with a PolicyKit-authorized helper as the fallback for sessions
  that rule does not cover.
- Hardware volume, gain, digital filters, balance, and the display, output,
  charging, SyncLink and playback settings each model exposes.
- Localization that follows the system locale, with a complete Russian
  catalog and generated gettext markers for data-driven labels.
- Packaged for Fedora: the application installs system-wide and needs no
  Python virtual environment.
- Regression tests covering the protocol parsers, the device registry, value
  conversion and the packaging metadata.

Every protocol except the UA4 one was recovered from Eddict Player and is
marked experimental until verified on physical hardware. UA4 is the only model
exercised end-to-end on a real device.
