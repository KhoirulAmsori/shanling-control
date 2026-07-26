# Changelog

## 1.0.0

- Replaced the UA4-only application with a capability-driven multi-device UI.
- Added automatic sysfs discovery and selection of multiple attached devices.
- Added drivers for UA1, UA1 Pro, UA1 II, UA2, UA3, UA4, UA5, UA6, UA6 II,
  UA Mini, H0, H7 and EH3.
- Added compatible Eddict-manager profiles for UA1 Plus, UA1s and UA2 Plus.
- Added UA5 old/new firmware auto-detection.
- Added endpoint-zero vendor, claimed bulk and HID interrupt transports.
- Added secure PolicyKit-based temporary ACL grants for the selected USB node.
- Added dynamic GTK4/libadwaita controls for each model's capability set.
- Added gettext localization infrastructure and a local pinned PyUSB `.venv`.
- Added protocol, registry, conversion and project-hygiene regression tests.
- Corrected the dedicated UA4 and EH3 filter orders, UA1s filter choices and
  H7/EH3 playback-mode labels from their Eddict screens.
- Marked every non-UA4 profile experimental until physical verification.
- Hardened device switching and debounced writes against in-flight/stale USB
  results.
- Added generated gettext markers so model-specific settings are localizable.
- Added a complete Russian catalog and expanded protocol/parser regression
  coverage.
