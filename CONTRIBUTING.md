# Contributing

## Running from a checkout

Install the runtime dependencies once, then run the module directly:

```bash
sudo dnf install -y python3-pyusb python3-gobject python3-cairo gtk4 libadwaita acl polkit gettext
git clone https://github.com/pryid/shanling-control
cd shanling-control
./scripts/compile-translations.sh
python3 -m shanling_control
```

There is no virtual environment and no launcher script. Catalogs compiled into
`locale/` are picked up automatically in a checkout; an installed package reads
them from `/usr/share/locale`.

Device access from a checkout is not automatic, because the udev rule ships with
the package. Either install the built RPM, or copy the rule once:

```bash
sudo install -Dpm0644 data/70-shanling-control.rules /usr/lib/udev/rules.d/70-shanling-control.rules
sudo udevadm control --reload
```

## Tests

```bash
python3 -m unittest discover -s tests
ruff check .
```

The suite runs without PyUSB installed: `tests/_usb_stub.py` substitutes a stub
`usb` module, so protocol parsers are exercised against captured and
reconstructed frames rather than hardware.

## Adding a device

1. Add a `DeviceProfile` to `PROFILES` in `shanling_control/device_registry.py`.
   Set `experimental=True` until the model is confirmed on real hardware.
2. Add or extend a driver in `shanling_control/drivers/`, choosing the module
   for its protocol family. `PROTOCOL.md` describes each family.
3. Register the driver in `DRIVER_CLASSES` in
   `shanling_control/drivers/__init__.py`.
4. Regenerate the udev rule and commit it:

   ```bash
   ./scripts/generate-udev-rules.py
   ```

5. Add regression tests with captured frames to `tests/test_drivers.py`.

**A driver must never send a value outside the range Eddict Player uses.** Every
writable setting is validated against per-model ranges before it reaches USB;
keep it that way. Undocumented firmware behaviour differs between revisions, and
an out-of-range write is the one mistake that can leave a device in a bad state.

## Translations

```bash
./scripts/update-pot.sh
./scripts/new-language.sh de
# edit po/de.po
./scripts/compile-translations.sh
SHANLING_CONTROL_LANGUAGE=de python3 -m shanling_control
```

Compiled `.mo` files are build output and are not committed.

## Reporting a hardware problem

Include the model, the firmware version shown in the application, and the output
of:

```bash
SHANLING_CONTROL_DEBUG=1 shanling-control
```

State whether the model is marked experimental. Only UA4 has been verified
end-to-end on physical hardware.
