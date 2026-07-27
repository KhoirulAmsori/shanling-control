# Shanling Control

A GTK4/libadwaita desktop application for controlling supported Shanling USB
DACs and headphone amplifiers directly from Linux. It discovers attached
supported devices automatically, allows switching between multiple devices,
and builds the controls dynamically from each model's capabilities.

The application talks to the hardware. Its volume controls do **not** attenuate
PCM samples in PipeWire and do not perform resampling.

## Supported models

| Family | USB PID | Driver / notes |
|---|---:|---|
| UA1 | `302f` | C7 A5 vendor control; write-only settings are cached locally |
| UA1 Pro | `302e` | C7 A5 vendor control; write-only settings are cached locally |
| UA1 II | `3033` | 41-byte bulk protocol |
| UA2 | `303f` | C7 A5 vendor control with state readback |
| UA3 | `302b` | C7 A3 vendor control |
| UA4 | `3026` | C7 A3 vendor control; extensively tested on real hardware |
| UA5 | `302d` | Old/new firmware protocol is detected automatically |
| UA6 | `303a` | 41-byte bulk protocol |
| UA6 II | `3039` | 41-byte bulk protocol |
| UA Mini | `3025`, `3024` | HID/EEPROM/I²C protocol; experimental |
| H0 | `301f` | 8-byte bulk protocol; selected by USB product name |
| H7 | `301f` | 8-byte bulk protocol; selected by USB product name |
| EH3 | `301f` | 8-byte bulk protocol; selected by USB product name |
| UA1 Plus | `3027` | Same manager family used by Eddict Player |
| UA1s | `301f` | Same manager family used by Eddict Player |
| UA2 Plus | `3028` | Same manager family used by Eddict Player |

All protocols except UA4 were recovered from the inspected Eddict Player APK
and are marked **Experimental** in the interface until verified on physical
hardware and each firmware revision. The application never writes values
outside the ranges used by Eddict Player.

## Features

- automatic, permission-free discovery through Linux sysfs;
- multiple attached devices and an automatic device selector;
- model-specific controls generated at runtime;
- physical-button synchronization on devices with state readback;
- hardware volume, gain, digital filters and balance;
- display, output, charging, SyncLink and playback settings where supported;
- UA5 firmware-revision auto-detection;
- automatic device access through a udev rule, with a PolicyKit fallback for
  sessions without logind;
- follows the system locale (falling back to English when no catalog
  matches), a complete Russian catalog, and gettext-ready localization for
  both static and model-specific controls.

## Install on Fedora

```bash
sudo dnf copr enable pryid/shanling-control
sudo dnf install shanling-control
```

Launch **Shanling Control** from the applications menu, or run
`shanling-control` in a terminal.

Access to the device is granted automatically: the package installs a udev rule
that gives the active local user read/write access to a supported device as soon
as it is plugged in. A device that was already connected when the package was
installed needs to be replugged once.

If a device is still not accessible — over SSH, or on a system without logind —
click **Grant access** and approve the PolicyKit dialog.

## Options

```bash
shanling-control --language ru        # force a language
shanling-control --language system    # follow the system locale (default)
SHANLING_CONTROL_LANGUAGE=ru shanling-control
SHANLING_CONTROL_DEBUG=1 shanling-control
```

## Localization

The source strings are English. To add a language:

```bash
sudo dnf install -y gettext
./scripts/update-pot.sh
./scripts/new-language.sh de
# edit po/de.po
./scripts/compile-translations.sh
SHANLING_CONTROL_LANGUAGE=de shanling-control
```

`po/shanling-control.pot` is the translation template. Compiled catalogs
are loaded from `locale/<language>/LC_MESSAGES/shanling-control.mo`.

## Design

- `shanling_control/device_registry.py` — supported USB identities and sysfs discovery;
- `shanling_control/drivers/` — one module per protocol family;
- `shanling_control/translation_catalog.py` — generated gettext markers for data-driven labels;
- `shanling_control/usb_transport.py` — endpoint-zero, bulk and HID transports;
- `shanling_control/usb_access.py` — narrowly scoped PolicyKit/ACL helper;
- `shanling_control/app.py` — generic GTK4/libadwaita UI;
- `PROTOCOL.md` — protocol and coverage notes.

## Safety and limitations

This is an independent, unofficial project. Keep headphones disconnected when
first testing an unverified model. Values are validated before transmission,
but undocumented firmware behavior can differ between revisions.

UA1 and UA1 Pro do not expose a complete state readback through the recovered
manager. Their displayed values are a per-user cache of commands sent by this
application, not guaranteed hardware state after another application changes
the device.

## Verification status

The automatic discovery, profile selection and protocol parsers are covered by
regression tests with captured or reconstructed frames. **UA4 is the only model
verified end-to-end on real hardware.** Keep headphones disconnected for the
first write on every other
model and report the model, firmware version and debug output if its firmware
layout differs.
