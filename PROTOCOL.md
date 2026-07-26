# Recovered Shanling USB-control protocols

This document summarizes the protocol families implemented by Shanling USB
Control 1.0.0. The information is unofficial and was recovered from Eddict
Player, then cross-checked against the real UA4 exchange.

All listed Shanling devices use USB vendor ID `20b1`.

## 1. C7 A3 endpoint-zero vendor control

Used by UA3, UA4, the newer UA5 protocol, UA1 Plus, UA1s and UA2 Plus.
The UI keeps model-specific filter tables rather than assuming one common ESS
order. In particular, UA4 starts with Minimum phase and EH3 uses a separate
seven-filter order.

Typical transfer pair:

```text
OUT bmRequestType=43 bRequest=A0 wValue=0000 wIndex=09A0
IN  bmRequestType=C3 bRequest=A1 wValue=0000 wIndex=09A0
```

Packets begin with `C7 A3`. UA4 uses seven-byte commands and twelve-byte
responses. Its setting command is:

```text
C7 A3 CC VV 00 00 00
```

The real UA4 version response observed for firmware/protocol 01.00.05 is:

```text
00 FF FF 01 00 05 00 1E 00 00 04 04
```

The `00 FF FF` prefix is valid in the context of command `05`; it is only a
transient/status frame when received while requesting the complete state.

## 2. C7 A5 endpoint-zero vendor control

Used by UA1, UA1 Pro, UA2 and the older UA5 protocol. Packets are seven bytes.
Some models put an 8-bit checksum in the last byte. UA1/UA1 Pro expose writes
but not a reliable complete-state page, so the application caches values.

UA5 is probed at runtime: the application tries the newer C7 A3 state page and
falls back to the older C7 A5 page layout only when necessary.

## 3. 41-byte bulk protocol

Used by UA1 II, UA6 and UA6 II on USB interface 2. Host packets contain:

```text
offset 0    01
offset 1-3  AA 55 10
offset 4    command
offset 5    value
offset 6    01
offset 40   one's-complement checksum
```

State is returned as several nine-byte pages. The UI reconstructs capabilities
from those pages and keeps model-specific setting ranges.

## 4. Eight-byte bulk protocol

Used by H0, H7 and EH3 on USB interface 4. Commands are:

```text
C7 A3 CC VV XX 00 00 00
```

`F0` and `F1` request two state pages. The same interrupt/bulk input stream can
also contain asynchronous button and status frames, so the driver drains a
bounded number of frames until the requested page is found.

- H0: volume, filter, gain, balance, brightness, orientation, screen timeout.
- H7: the above plus SyncLink, playback mode, auto power-off and battery code.
- EH3: volume/audio settings plus SyncLink, SRC, output mode and I²S mode.

H7 and EH3 playback values are interpreted as sequential, single track,
shuffle and list loop, matching the dedicated Eddict screens.

## 5. UA Mini HID/EEPROM/I²C protocol

UA Mini sends sixteen-byte HID class reports with:

```text
bmRequestType=21 bRequest=09 wValue=0200 wIndex=0000
```

Replies arrive through the HID interrupt-IN endpoint. A sequence byte in the
request and reply correlates transactions.

Recovered EEPROM offsets:

```text
16   channel attenuation / volume and balance
32   current sample rate
71   USB Audio Class mode
72   gain
514  digital filter
```

Live DAC updates use I²C addresses `589824` (filter) and `589825` (volume).
The driver writes EEPROM first, waits as Eddict Player does, and then updates
the live I²C register. This driver is marked experimental.

## 6. Discovery and shared product IDs

Most models have unique PIDs and can be recognized without opening USB. PID
`301f` is reused by several products; H0, H7, EH3 and UA1s therefore require a
matching USB product string. PID `3024` is also treated cautiously because it
is reused by other Shanling products.

Discovery reads only:

```text
/sys/bus/usb/devices/*/{idVendor,idProduct,product,busnum,devnum,serial}
```

Actual libusb access begins only after the user selects a detected profile.

## 7. Verification status

UA4 read/write, physical-button synchronization, screen updates and version
format were tested on real hardware. Other drivers mirror Eddict Player's
command construction and state parsing but need community verification on
physical devices and firmware revisions.
