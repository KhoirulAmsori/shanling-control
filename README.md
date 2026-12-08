<div align="center">

<img src="data/io.github.pryid.ShanlingControl.svg" width="128" height="128" alt="Shanling Control icon">

# Shanling Control

**A native Linux control panel for Shanling USB DACs and headphone amplifiers.**

Volume, gain, digital filters, display and more, straight from your desktop.

[![CI](https://github.com/pryid/shanling-control/actions/workflows/ci.yml/badge.svg)](https://github.com/pryid/shanling-control/actions/workflows/ci.yml)
[![License: 0BSD](https://img.shields.io/badge/license-0BSD-blue)](LICENSE)
[![Fedora COPR](https://img.shields.io/badge/Fedora-COPR-51A2DA?logo=fedora&logoColor=white)](https://copr.fedorainfracloud.org/coprs/pryid/shanling-control/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![GTK4 + libadwaita](https://img.shields.io/badge/GTK4-libadwaita-4A86CF?logo=gnome&logoColor=white)](https://gnome.pages.gitlab.gnome.org/libadwaita/)

[Install](#-installation) ·
[Supported devices](#-supported-devices) ·
[Usage](#-usage) ·
[Contributing](CONTRIBUTING.md) ·
[Protocol notes](PROTOCOL.md)

</div>

---

Shanling Control is a GTK4 / libadwaita application that talks directly to
supported Shanling USB DACs and amplifiers. Plug a device in and it shows up;
the interface is built at runtime from what that particular model can do.

> [!NOTE]
> The application talks to the **hardware**. Its volume control does not
> attenuate PCM samples in PipeWire or PulseAudio, and it does not resample.

## ✨ Highlights

- **Zero-setup discovery.** Attached devices are found through Linux sysfs, with
  no elevated permissions and without opening USB.
- **Several devices at once.** Switch between connected devices from a selector.
- **Adaptive interface.** Controls are generated from each model's capabilities,
  so there are no dead switches for features a device does not have.
- **Physical buttons stay in sync.** On models with state readback, turning the
  hardware knob or pressing its buttons is reflected in the window.
- **Access that just works.** A udev rule grants the active local user access as
  soon as the device is plugged in, with a PolicyKit fallback for sessions
  without logind.
- **Speaks your language.** Follows the system locale, falls back to English,
  and ships a complete Russian translation.
- **Safe by construction.** Every writable value is validated against per-model
  ranges before it reaches USB.

## 🎛️ What you can control

Depending on the model, the window exposes:

| Group | Settings |
|---|---|
| **Audio** | Hardware volume, gain, digital filter, channel balance, maximum / boot volume |
| **Output** | DAC mode, S/PDIF output, USB charging, sample-rate conversion, output mode |
| **Input** | I²S input mode |
| **Display** | Brightness, screen timeout, orientation, font, screen offset |
| **Behavior** | Hardware button mode, standby / auto power-off, SyncLink, play mode |
| **Theme color** | Per-channel RGB accent color |
| **Device** | Firmware version, sample rate, battery level (read-only) |

## 🔌 Supported devices

All Shanling devices use USB vendor ID `20b1`.

| Model | USB PID | Protocol | Status | Notes |
|---|---:|---|:---:|---|
| **UA4** | `3026` | Vendor control (C7 A3) | ✅ Verified | Tested end-to-end on real hardware |
| UA3 | `302b` | Vendor control (C7 A3) | 🧪 Experimental | |
| UA2 | `303f` | Vendor control (C7 A5) | 🧪 Experimental | State readback |
| UA1 | `302f` | Vendor control (C7 A5) | 🧪 Experimental | Write-only; settings cached locally |
| UA1 Pro | `302e` | Vendor control (C7 A5) | 🧪 Experimental | Write-only; settings cached locally |
| UA1 II | `3033` | Bulk, 41-byte packets | 🧪 Experimental | |
| UA5 | `302d` | Vendor control | 🧪 Experimental | Old and new firmware detected automatically |
| UA6 | `303a` | Bulk, 41-byte packets | 🧪 Experimental | |
| UA6 II | `3039` | Bulk, 41-byte packets | 🧪 Experimental | |
| UA Mini | `3025`, `3024` | HID / EEPROM / I²C | 🧪 Experimental | `3024` is shared with other products |
| H0 | `301f` | Bulk, 8-byte packets | 🧪 Experimental | Identified by USB product name |
| H7 | `301f` | Bulk, 8-byte packets | 🧪 Experimental | Identified by USB product name |
| EH3 | `301f` | Bulk, 8-byte packets | 🧪 Experimental | Identified by USB product name |
| UA1 Plus | `3027` | Vendor control (C7 A3) | 🧪 Experimental | Shares the UA3 manager in Eddict Player |
| UA1s | `301f` | Vendor control (C7 A3) | 🧪 Experimental | Identified by USB product name |
| UA2 Plus | `3028` | Vendor control (C7 A3) | 🧪 Experimental | Shares the UA3 manager in Eddict Player |

Every protocol except UA4's was recovered from the **Eddict Player** APK, and
every non-UA4 profile is labelled *Experimental* in the interface until it has
been confirmed on physical hardware and firmware. The application never writes
a value outside the ranges Eddict Player itself uses.

**Own one of these devices?** Verification reports are the most valuable
contribution you can make. See [Reporting a hardware problem](CONTRIBUTING.md#reporting-a-hardware-problem).

## 📦 Installation

### Fedora

The package is built in [COPR](https://copr.fedorainfracloud.org/coprs/pryid/shanling-control/)
for every supported Fedora release:

```bash
sudo dnf copr enable pryid/shanling-control
sudo dnf install shanling-control
```

Then launch **Shanling Control** from the applications menu, or run
`shanling-control` in a terminal.

### From source

Requires Python 3.10+, GTK 4.12+, libadwaita 1.6+, PyGObject and PyUSB.

```bash
sudo dnf install -y python3-pyusb python3-gobject python3-cairo gtk4 libadwaita acl polkit gettext
git clone https://github.com/pryid/shanling-control
cd shanling-control
./scripts/compile-translations.sh
python3 -m shanling_control
```

See [CONTRIBUTING.md](CONTRIBUTING.md#running-from-a-checkout) for the udev rule
a checkout needs.

## 🔐 Device access

The application never runs as root.

1. **udev rule (automatic).** The package installs a `uaccess` rule that gives
   the active local user read/write access to a supported device the moment it
   is plugged in. A device that was already connected when the package was
   installed needs to be replugged once.
2. **PolicyKit (fallback).** Over SSH, or on a system without logind, click
   **Grant access** and approve the PolicyKit dialog. A small helper then
   grants your user an ACL on that single device node, after re-validating its
   VID/PID.

## 🚀 Usage

```bash
shanling-control                      # start the application
shanling-control --language ru        # force a language
shanling-control --language system    # follow the system locale (default)
```

| Environment variable | Effect |
|---|---|
| `SHANLING_CONTROL_LANGUAGE=ru` | Same as `--language ru` |
| `SHANLING_CONTROL_DEBUG=1` | Print USB and access diagnostics to stderr |

## 🌍 Localization

Source strings are English, and the interface follows the system locale. To add
a language:

```bash
sudo dnf install -y gettext
./scripts/update-pot.sh               # refresh po/shanling-control.pot
./scripts/new-language.sh de          # create po/de.po
# translate po/de.po
./scripts/compile-translations.sh
SHANLING_CONTROL_LANGUAGE=de shanling-control
```

Compiled catalogs are loaded from
`locale/<language>/LC_MESSAGES/shanling-control.mo`. Labels that come from the
per-model driver tables are exported to gettext through generated markers, so
they are translatable too.

## 🧩 How it works

```text
shanling_control/
├── app.py                 GTK4 / libadwaita UI, generated from each driver's settings
├── device_registry.py     Supported USB identities and sysfs discovery
├── device_model.py        Shared setting, profile and error types
├── drivers/               One module per protocol family
│   ├── c7a3.py            Endpoint-zero vendor control (UA3, UA4, UA1 Plus, UA1s, UA2 Plus)
│   ├── c7a5.py            Endpoint-zero vendor control (UA1, UA1 Pro, UA2)
│   ├── ua5.py             UA5, with firmware auto-detection
│   ├── bulk41.py          41-byte bulk protocol (UA1 II, UA6, UA6 II)
│   ├── bulk8.py           8-byte bulk protocol (H0, H7, EH3)
│   └── hid_mini.py        HID / EEPROM / I²C protocol (UA Mini)
├── usb_transport.py       Endpoint-zero, bulk and HID transports
├── usb_access.py          Narrowly scoped PolicyKit / ACL helper client
├── i18n.py                Locale handling and gettext loading
└── translation_catalog.py Generated gettext markers for data-driven labels
```

Every driver sits behind the same capability model, so the UI contains no
model-specific branches. Supporting a new device means adding a profile and a
driver, not touching the interface.

Further reading:

- [PROTOCOL.md](PROTOCOL.md): the recovered wire protocols, one section per family.
- [AUDIT.md](AUDIT.md): trust boundaries, concurrency model and known uncertainty.
- [CHANGELOG.md](CHANGELOG.md): release history.

## ⚠️ Safety and limitations

> [!WARNING]
> This is an independent, unofficial project. **Disconnect your headphones the
> first time you write to an unverified model.** Values are validated before
> transmission, but undocumented firmware behavior can differ between revisions.

- **Only UA4 is verified end-to-end on real hardware.** Discovery, profile
  selection and the protocol parsers of every other model are covered by
  regression tests built from captured or reconstructed frames, but that is not
  the same as running on the device.
- **UA1 and UA1 Pro have no full state readback.** The values shown are a
  per-user cache (`~/.config/shanling-control/state.json`) of commands this
  application sent, not guaranteed hardware state if another application changes
  the device.
- If a model's firmware layout differs from what is expected, please report the
  model, the firmware version and the output of `SHANLING_CONTROL_DEBUG=1
  shanling-control`.

## 🤝 Contributing

Contributions are welcome: new devices, hardware verification reports,
translations and bug fixes. [CONTRIBUTING.md](CONTRIBUTING.md) covers running
from a checkout, adding a device, and translations.

```bash
python3 -m unittest discover -s tests   # runs without PyUSB or hardware
ruff check .
```

## 📄 License

Released under the [0BSD](LICENSE) license.

Shanling Control is not affiliated with or endorsed by Shanling. *Shanling* and
*Eddict Player* are the property of their respective owners.
