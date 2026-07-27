# Implementation audit

## Scope

The release implements every Shanling USB-DAC/AMP family requested for this
release: UA1, UA1 Pro, UA1 II, UA2, UA3, UA4, UA5, UA6, UA6 II, UA Mini, H0,
H7 and EH3. It also includes UA1 Plus, UA1s and UA2 Plus because Eddict Player
routes them through the same recovered UA3-new manager.

## Trust boundaries

- Discovery is read-only and uses sysfs.
- The GUI is never run as root.
- PolicyKit launches a standard-library-only helper installed at
  `/usr/libexec/shanling-control-authorize`, run through its own PolicyKit
  action and a `#!/usr/bin/python3 -I` shebang so it starts in isolated mode.
- The helper validates character-device major/minor, bus/address and VID/PID
  before and after authentication, then runs a root-owned `setfacl` binary.
- All writable setting values are checked against per-model ranges before USB.
- Background USB results carry a device-generation token, preventing stale
  replies from one selected device from updating another device's UI.
- Drivers are retired only after an in-flight transaction completes, avoiding
  libusb-handle closure from the GTK thread during a request.
- A newer queued control value cannot be overwritten by stale readback from an
  earlier write.

## Concurrency

One executor serializes USB requests. Polling is suppressed while writes are
pending. Range writes are debounced. Device changes invalidate in-flight
results, close claimed interfaces and defer the new initial read until the old
operation has completed.

## Known uncertainty

Only UA4 has been exercised against physical hardware during development.
Other protocols are faithful implementations of Eddict Player behavior, but
USB descriptors, endpoint order or firmware fields can differ. Every non-UA4
profile is explicitly marked experimental, and no driver sends out-of-range
values.
