#!/usr/bin/env python3
"""GTK4/libadwaita controller for supported Shanling USB DACs and amplifiers."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event
from typing import Any


def _consume_language_argument(argv: list[str]) -> list[str]:
    """Apply the locale override before importing the gettext catalog."""

    result = [argv[0]]
    index = 1
    while index < len(argv):
        value = argv[index]
        if value == "--language" and index + 1 < len(argv):
            os.environ["SHANLING_CONTROL_LANGUAGE"] = argv[index + 1]
            index += 2
            continue
        if value.startswith("--language="):
            os.environ["SHANLING_CONTROL_LANGUAGE"] = value.split("=", 1)[1]
            index += 1
            continue
        result.append(value)
        index += 1
    return result


sys.argv = _consume_language_argument(sys.argv)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, APP_VERSION, PROJECT_URL  # noqa: E402
from .device_model import (  # noqa: E402
    DetectedDevice,
    DeviceBusyError,
    DeviceError,
    DeviceNotFoundError,
    DevicePermissionError,
    DeviceSnapshot,
    DeviceTimeoutError,
    DeviceTransientError,
    SettingKind,
    SettingSpec,
)
from .device_registry import (  # noqa: E402
    discover_supported_devices,
    supported_device_summary,
)
from .drivers import DeviceDriver, create_driver  # noqa: E402
from .i18n import _  # noqa: E402
from .usb_access import (  # noqa: E402
    USBAccessCancelledError,
    USBAccessError,
    grant_temporary_access,
)

GROUP_ORDER = ("Audio", "Output", "Input", "Display", "Behavior", "Theme color", "Device")


@dataclass(slots=True)
class _TaskResult:
    generation: int
    kind: str
    payload: Any = None
    error: BaseException | None = None


class ScaleRow(Adw.PreferencesRow):
    """A full-width Adwaita row with title, value and a scale."""

    def __init__(self, spec: SettingSpec):
        super().__init__()
        self.spec = spec
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(12)
        outer.set_margin_bottom(12)
        outer.set_margin_start(12)
        outer.set_margin_end(12)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=_(spec.title), xalign=0)
        title.add_css_class("heading")
        title_box.append(title)
        if spec.description:
            subtitle = Gtk.Label(label=_(spec.description), xalign=0, wrap=True)
            subtitle.add_css_class("dim-label")
            title_box.append(subtitle)
        title_box.set_hexpand(True)
        header.append(title_box)
        self.value_label = Gtk.Label(xalign=1)
        self.value_label.add_css_class("numeric")
        self.value_label.add_css_class("title-3" if spec.prominent else "heading")
        header.append(self.value_label)
        outer.append(header)

        adjustment = Gtk.Adjustment(
            value=spec.minimum,
            lower=spec.minimum,
            upper=spec.maximum,
            step_increment=spec.step,
            page_increment=max(spec.step, (spec.maximum - spec.minimum) // 10 or 1),
        )
        self.scale = Gtk.Scale(
            orientation=Gtk.Orientation.HORIZONTAL,
            adjustment=adjustment,
            draw_value=False,
            hexpand=True,
        )
        self.scale.set_digits(0)
        self.scale.set_round_digits(0)
        self.scale.set_size_request(-1, 34 if spec.prominent else 28)
        if spec.prominent:
            self.add_css_class("volume-card")
            self.scale.add_css_class("volume-scale")
        outer.append(self.scale)
        self.set_child(outer)
        self.update_value(spec.minimum)

    def update_value(self, value: int) -> None:
        suffix = f" {_(self.spec.unit)}" if self.spec.unit else ""
        if self.spec.key == "balance":
            text = "Center" if value == 0 else (f"L{abs(value)}" if value < 0 else f"R{value}")
            self.value_label.set_label(_(text))
        else:
            self.value_label.set_label(f"{value}{suffix}")


class ShanlingWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application):
        super().__init__(application=application)
        self.set_title(APP_NAME)
        self.set_default_size(820, 820)
        self.set_size_request(560, 560)

        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shanling-usb")
        self._cancel_event = Event()
        self._shutting_down = False
        self._devices: list[DetectedDevice] = []
        self._selected: DetectedDevice | None = None
        self._driver: DeviceDriver | None = None
        self._retired_drivers: list[DeviceDriver] = []
        self._generation = 0
        self._io_inflight = False
        self._connected = False
        self._scan_signature: tuple[Any, ...] = ()
        self._poll_source = 0
        self._scan_source = 0
        self._updating_device_model = False
        self._updating_controls = False
        self._controls: dict[str, Any] = {}
        self._write_sources: dict[str, int] = {}
        self._pending_values: dict[str, int] = {}
        self._settings_signature: tuple[Any, ...] = ()
        self._last_error: tuple[str, float] = ("", 0.0)
        self._initial_pending = False

        self._install_css()
        self._build_ui()
        self._scan_devices(force=True)
        self._scan_source = GLib.timeout_add_seconds(1, self._scan_devices)

    # ----- UI -------------------------------------------------------------

    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_string(
            """
            .status-pill {
              border-radius: 999px;
              padding: 5px 11px;
              font-weight: 700;
            }
            .status-connected { background: alpha(@success_color, .18); color: @success_color; }
            .status-warning { background: alpha(@warning_color, .18); color: @warning_color; }
            .status-error { background: alpha(@error_color, .18); color: @error_color; }
            .volume-card { padding: 6px; }
            .volume-scale trough { min-height: 12px; border-radius: 999px; }
            .volume-scale highlight { min-height: 12px; border-radius: 999px; }
            .volume-scale slider { min-width: 22px; min-height: 22px; }
            .device-hero { padding: 18px; border-radius: 16px; }
            .device-icon { font-size: 42px; }
            """
        )
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _build_ui(self) -> None:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(label=APP_NAME)
        title.add_css_class("heading")
        subtitle = Gtk.Label(label=_("Hardware control for Shanling USB audio devices"))
        subtitle.add_css_class("caption")
        subtitle.add_css_class("dim-label")
        title_box.append(title)
        title_box.append(subtitle)
        header.set_title_widget(title_box)

        self.status_label = Gtk.Label(label=_("Scanning"))
        self.status_label.add_css_class("status-pill")
        self.status_label.add_css_class("status-warning")
        header.pack_end(self.status_label)

        menu = Gio.Menu()
        menu.append(_("Refresh devices"), "win.refresh")
        menu.append(_("About"), "app.about")
        menu.append(_("Quit"), "app.quit")
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        header.pack_end(menu_button)
        toolbar.add_top_bar(header)

        refresh = Gio.SimpleAction.new("refresh", None)
        refresh.connect("activate", lambda *_args: self._scan_devices(force=True))
        self.add_action(refresh)

        self.toast_overlay = Adw.ToastOverlay()
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=620)
        self.main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.main_box.set_margin_top(18)
        self.main_box.set_margin_bottom(32)
        self.main_box.set_margin_start(18)
        self.main_box.set_margin_end(18)
        clamp.set_child(self.main_box)
        scrolled.set_child(clamp)
        self.toast_overlay.set_child(scrolled)
        toolbar.set_content(self.toast_overlay)
        self.set_content(toolbar)

        self.access_banner = Adw.Banner()
        self.access_banner.set_title(_("USB access is required to control this device"))
        self.access_banner.set_button_label(_("Grant access"))
        self.access_banner.connect("button-clicked", self._grant_access)
        self.access_banner.set_revealed(False)
        self.main_box.append(self.access_banner)

        self.info_banner = Adw.Banner()
        self.info_banner.set_revealed(False)
        self.main_box.append(self.info_banner)

        device_group = Adw.PreferencesGroup(title=_("Connected device"))
        self.device_row = Adw.ComboRow(title=_("Device"))
        self.device_row.set_subtitle(_("Supported devices are detected automatically"))
        self.device_row.connect("notify::selected", self._device_selection_changed)
        device_group.add(self.device_row)
        self.main_box.append(device_group)

        self.empty_page = Adw.StatusPage(
            icon_name="audio-card-symbolic",
            title=_("No supported Shanling device found"),
            description=_(
                "Connect a supported USB DAC or amplifier. The list refreshes automatically."
            ),
        )
        self.empty_page.set_vexpand(True)
        self.main_box.append(self.empty_page)

        self.device_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.device_content.set_visible(False)
        self.main_box.append(self.device_content)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        hero.add_css_class("card")
        hero.add_css_class("device-hero")
        icon = Gtk.Image.new_from_icon_name("audio-card-symbolic")
        icon.set_pixel_size(48)
        hero.append(icon)
        hero_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        hero_text.set_hexpand(True)
        self.model_label = Gtk.Label(xalign=0)
        self.model_label.add_css_class("title-2")
        self.transport_label = Gtk.Label(xalign=0, wrap=True)
        self.transport_label.add_css_class("dim-label")
        hero_text.append(self.model_label)
        hero_text.append(self.transport_label)
        hero.append(hero_text)
        self.device_content.append(hero)

        self.dynamic_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.device_content.append(self.dynamic_box)

        self.details_group = Adw.PreferencesGroup(title=_("Device information"))
        self.usb_id_row = Adw.ActionRow(title=_("USB identifier"))
        self.usb_id_value = Gtk.Label(xalign=1, selectable=True)
        self.usb_id_value.add_css_class("monospace")
        self.usb_id_row.add_suffix(self.usb_id_value)
        self.details_group.add(self.usb_id_row)
        self.version_row = Adw.ActionRow(title=_("Firmware / protocol version"))
        self.version_value = Gtk.Label(label="—", xalign=1, selectable=True)
        self.version_row.add_suffix(self.version_value)
        self.details_group.add(self.version_row)
        self.node_row = Adw.ActionRow(title=_("USB device node"))
        self.node_value = Gtk.Label(xalign=1, selectable=True)
        self.node_value.add_css_class("monospace")
        self.node_row.add_suffix(self.node_value)
        self.details_group.add(self.node_row)
        self.device_content.append(self.details_group)

    def _set_status(self, text: str, state: str) -> None:
        for css in ("status-connected", "status-warning", "status-error"):
            self.status_label.remove_css_class(css)
        self.status_label.add_css_class(
            {
                "connected": "status-connected",
                "warning": "status-warning",
                "error": "status-error",
            }.get(state, "status-warning")
        )
        self.status_label.set_label(text)

    def _toast(self, message: str) -> None:
        now = time.monotonic()
        if self._last_error[0] == message and now - self._last_error[1] < 3:
            return
        self._last_error = (message, now)
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    # ----- discovery and selection --------------------------------------

    @staticmethod
    def _identity(device: DetectedDevice) -> tuple[str, str]:
        return device.profile.key, device.serial or device.sysfs_name

    def _scan_devices(self, force: bool = False) -> bool:
        if self._shutting_down:
            return GLib.SOURCE_REMOVE
        devices = discover_supported_devices()
        signature = tuple(
            (device.profile.key, device.bus, device.address, device.serial, device.sysfs_name)
            for device in devices
        )
        if not force and signature == self._scan_signature:
            return GLib.SOURCE_CONTINUE
        self._scan_signature = signature

        previous = self._identity(self._selected) if self._selected else None
        self._devices = devices
        self._updating_device_model = True
        self.device_row.set_model(Gtk.StringList.new([device.label for device in devices]))
        if devices:
            index = 0
            if previous is not None:
                for candidate, device in enumerate(devices):
                    if self._identity(device) == previous:
                        index = candidate
                        break
            self.device_row.set_selected(index)
        else:
            self.device_row.set_selected(Gtk.INVALID_LIST_POSITION)
        self._updating_device_model = False

        self.empty_page.set_visible(not devices)
        self.device_content.set_visible(bool(devices))
        self.device_row.set_sensitive(len(devices) > 1)
        if not devices:
            self._select_device(None)
            self._set_status(_("No device"), "warning")
        else:
            selected_index = self.device_row.get_selected()
            if selected_index >= len(devices):
                selected_index = 0
            self._select_device(devices[selected_index])
        return GLib.SOURCE_CONTINUE

    def _device_selection_changed(self, row: Adw.ComboRow, _param: Any) -> None:
        if self._updating_device_model:
            return
        index = row.get_selected()
        if 0 <= index < len(self._devices):
            self._select_device(self._devices[index])

    def _select_device(self, detected: DetectedDevice | None) -> None:
        if detected == self._selected:
            return
        self._generation += 1
        self._connected = False
        self._initial_pending = False
        self.access_banner.set_revealed(False)
        self._cancel_debounces()
        if self._poll_source:
            GLib.source_remove(self._poll_source)
            self._poll_source = 0
        if self._driver is not None:
            if self._io_inflight:
                # A worker may still be using this driver. Keep it alive until
                # that future completes instead of closing its libusb handle
                # from the GTK thread in the middle of a transaction.
                self._retired_drivers.append(self._driver)
            else:
                try:
                    self._driver.close()
                except Exception:
                    pass
        self._driver = None
        self._selected = detected
        self._clear_dynamic_controls()

        if detected is None:
            return
        self.model_label.set_label(detected.product or detected.profile.display_name)
        self.transport_label.set_label(_(detected.profile.transport_label))
        self.usb_id_value.set_label(f"{detected.vendor_id:04x}:{detected.product_id:04x}")
        self.node_value.set_label(detected.node)
        self.version_value.set_label("—")
        try:
            self._driver = create_driver(detected)
        except Exception as error:
            self._show_error(error)
            return
        self._rebuild_controls()
        self._update_profile_banner()
        self._set_controls_sensitive(False)
        self._set_status(_("Connecting"), "warning")
        self._initial_pending = True
        GLib.idle_add(self._ensure_initial)

    def _update_profile_banner(self) -> None:
        if self._selected is None or self._driver is None:
            self.info_banner.set_revealed(False)
            return
        messages: list[str] = []
        if self._selected.profile.experimental:
            messages.append(
                _("This device driver is experimental and was recovered from Eddict Player")
            )
        if not self._driver.readback:
            messages.append(
                _("This firmware is write-only; displayed values are cached locally")
            )
        if self._selected.profile.notes:
            messages.append(_(self._selected.profile.notes))
        self.info_banner.set_title(" · ".join(messages))
        self.info_banner.set_revealed(bool(messages))

    def _close_retired_drivers(self) -> None:
        retired, self._retired_drivers = self._retired_drivers, []
        for driver in retired:
            try:
                driver.close()
            except Exception:
                pass

    # ----- dynamic controls ---------------------------------------------

    def _clear_dynamic_controls(self) -> None:
        child = self.dynamic_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self.dynamic_box.remove(child)
            child = next_child
        self._controls.clear()
        self._settings_signature = ()

    def _settings_key(self) -> tuple[Any, ...]:
        if self._driver is None:
            return ()
        return tuple(
            (spec.key, spec.kind, spec.minimum, spec.maximum, spec.choices)
            for spec in self._driver.settings
        )

    def _rebuild_controls(self) -> None:
        if self._driver is None:
            return
        signature = self._settings_key()
        if signature == self._settings_signature:
            return
        self._clear_dynamic_controls()
        self._settings_signature = signature

        groups: dict[str, Adw.PreferencesGroup] = {}
        group_counts: dict[str, int] = {}
        for name in GROUP_ORDER:
            groups[name] = Adw.PreferencesGroup(title=_(name))
            group_counts[name] = 0

        for spec in self._driver.settings:
            if spec.kind == SettingKind.RANGE:
                control = ScaleRow(spec)
                control.scale.connect(
                    "value-changed",
                    self._scale_changed,
                    spec,
                    control,
                )
            elif spec.kind == SettingKind.ENUM:
                control = Adw.ComboRow(title=_(spec.title))
                if spec.description:
                    control.set_subtitle(_(spec.description))
                control.set_model(
                    Gtk.StringList.new([_(choice.label) for choice in spec.choices])
                )
                control.connect("notify::selected", self._enum_changed, spec)
            elif spec.kind == SettingKind.BOOL:
                control = Adw.SwitchRow(title=_(spec.title))
                if spec.description:
                    control.set_subtitle(_(spec.description))
                control.connect("notify::active", self._bool_changed, spec)
            else:
                control = Adw.ActionRow(title=_(spec.title))
                if spec.description:
                    control.set_subtitle(_(spec.description))
                value_label = Gtk.Label(label="—", xalign=1, selectable=True)
                value_label.add_css_class("dim-label")
                control.add_suffix(value_label)
                control._shanling_value_label = value_label  # type: ignore[attr-defined]
            self._controls[spec.key] = control
            if spec.group not in groups:
                groups[spec.group] = Adw.PreferencesGroup(title=_(spec.group))
                group_counts[spec.group] = 0
            group = groups[spec.group]
            group.add(control)
            group_counts[spec.group] += 1

        for name in GROUP_ORDER:
            if group_counts.get(name, 0):
                self.dynamic_box.append(groups[name])
        for name, group in groups.items():
            if name not in GROUP_ORDER and group_counts.get(name, 0):
                self.dynamic_box.append(group)
        self._set_controls_sensitive(self._connected)

    def _set_controls_sensitive(self, sensitive: bool) -> None:
        for key, control in self._controls.items():
            if self._driver is None:
                control.set_sensitive(False)
                continue
            try:
                spec = self._driver.setting(key)
            except KeyError:
                control.set_sensitive(False)
                continue
            control.set_sensitive(sensitive and spec.writable)

    def _scale_changed(
        self,
        scale: Gtk.Scale,
        spec: SettingSpec,
        row: ScaleRow,
    ) -> None:
        value = int(round(scale.get_value()))
        row.update_value(value)
        if not self._updating_controls:
            self._schedule_write(spec.key, value)

    def _enum_changed(self, row: Adw.ComboRow, _param: Any, spec: SettingSpec) -> None:
        if self._updating_controls:
            return
        index = row.get_selected()
        if 0 <= index < len(spec.choices):
            self._schedule_write(spec.key, spec.choices[index].value)

    def _bool_changed(self, row: Adw.SwitchRow, _param: Any, spec: SettingSpec) -> None:
        if not self._updating_controls:
            self._schedule_write(spec.key, int(row.get_active()))

    def _apply_snapshot(self, snapshot: DeviceSnapshot, version: str | None = None) -> None:
        if self._driver is None:
            return
        if self._settings_key() != self._settings_signature:
            self._rebuild_controls()
            self._update_profile_banner()
        self._updating_controls = True
        try:
            for spec in self._driver.settings:
                if spec.key not in snapshot.values or spec.key not in self._controls:
                    continue
                value = snapshot.values[spec.key]
                control = self._controls[spec.key]
                if spec.kind == SettingKind.RANGE:
                    assert isinstance(control, ScaleRow)
                    numeric = int(value)
                    control.scale.set_value(numeric)
                    control.update_value(numeric)
                elif spec.kind == SettingKind.ENUM:
                    selected = next(
                        (
                            index
                            for index, choice in enumerate(spec.choices)
                            if choice.value == int(value)
                        ),
                        Gtk.INVALID_LIST_POSITION,
                    )
                    control.set_selected(selected)
                elif spec.kind == SettingKind.BOOL:
                    control.set_active(bool(int(value)))
                else:
                    label = control._shanling_value_label  # type: ignore[attr-defined]
                    label.set_label(str(value))
        finally:
            self._updating_controls = False
        actual_version = version or snapshot.version
        if actual_version:
            self.version_value.set_label(actual_version)
        self._connected = True
        self.access_banner.set_revealed(False)
        self._set_status(_("Connected"), "connected")
        self._set_controls_sensitive(True)

    # ----- background USB tasks -----------------------------------------

    def _ensure_initial(self) -> bool:
        if self._shutting_down or not self._initial_pending:
            return GLib.SOURCE_REMOVE
        if self._selected is None or self._driver is None:
            self._initial_pending = False
            return GLib.SOURCE_REMOVE
        if self._io_inflight:
            GLib.timeout_add(100, self._ensure_initial)
            return GLib.SOURCE_REMOVE
        if self._submit("initial", self._initial_read):
            self._initial_pending = False
        return GLib.SOURCE_REMOVE

    def _submit(self, kind: str, operation: Callable[[], Any]) -> bool:
        if self._shutting_down or self._io_inflight:
            return False
        generation = self._generation
        self._io_inflight = True
        future = self._executor.submit(operation)
        future.add_done_callback(
            lambda item: self._future_done(item, generation, kind)
        )
        return True

    def _future_done(self, future: Future[Any], generation: int, kind: str) -> None:
        try:
            payload = future.result()
            result = _TaskResult(generation, kind, payload=payload)
        except BaseException as error:
            result = _TaskResult(generation, kind, error=error)
        GLib.idle_add(self._finish_task, result)

    def _finish_task(self, result: _TaskResult) -> bool:
        self._io_inflight = False
        self._close_retired_drivers()
        if self._shutting_down:
            return GLib.SOURCE_REMOVE
        if result.generation != self._generation:
            if self._initial_pending:
                GLib.idle_add(self._ensure_initial)
            return GLib.SOURCE_REMOVE
        if result.error is not None:
            self._handle_task_error(result.kind, result.error)
            return GLib.SOURCE_REMOVE
        if result.kind == "grant":
            if self._driver is not None:
                self._driver.close()
            self._set_status(_("Connecting"), "warning")
            self._initial_pending = True
            GLib.idle_add(self._ensure_initial)
            return GLib.SOURCE_REMOVE
        payload = result.payload
        if result.kind == "initial":
            snapshot, version = payload
            self._apply_snapshot(snapshot, version)
            self._start_polling()
        elif result.kind == "poll":
            self._apply_snapshot(payload)
        elif result.kind.startswith("write:"):
            key = result.kind.split(":", 1)[1]
            # A newer slider/selector value may have been queued while this
            # write was in progress. Do not let the older readback visibly
            # roll the control back before the newer write is sent.
            if payload is not None and key not in self._pending_values:
                self._apply_snapshot(payload)
        return GLib.SOURCE_REMOVE

    def _initial_read(self) -> tuple[DeviceSnapshot, str | None]:
        if self._driver is None:
            raise DeviceNotFoundError("No selected driver")
        snapshot = self._driver.read_state()
        version = snapshot.version
        if not version:
            try:
                version = self._driver.query_version()
            except DeviceTransientError:
                version = None
            except DeviceError as error:
                if os.environ.get("SHANLING_CONTROL_DEBUG"):
                    print(f"[Shanling USB] version query failed: {error}", file=sys.stderr)
        return snapshot, version

    def _start_polling(self) -> None:
        if self._poll_source:
            GLib.source_remove(self._poll_source)
        interval = 750
        if self._driver is not None:
            interval = max(250, int(self._driver.poll_interval * 1000))
        self._poll_source = GLib.timeout_add(interval, self._poll)

    def _poll(self) -> bool:
        if self._shutting_down or self._driver is None:
            return GLib.SOURCE_REMOVE
        if self._connected and not self._io_inflight and not self._pending_values:
            self._submit("poll", self._driver.read_state)
        return GLib.SOURCE_CONTINUE

    def _schedule_write(self, key: str, value: int) -> None:
        if not self._connected or self._driver is None:
            return
        self._pending_values[key] = value
        source = self._write_sources.pop(key, 0)
        if source:
            GLib.source_remove(source)
        self._write_sources[key] = GLib.timeout_add(180, self._begin_write, key)

    def _begin_write(self, key: str) -> bool:
        self._write_sources.pop(key, None)
        if self._shutting_down or self._driver is None:
            return GLib.SOURCE_REMOVE
        if self._io_inflight:
            self._write_sources[key] = GLib.timeout_add(100, self._begin_write, key)
            return GLib.SOURCE_REMOVE
        value = self._pending_values.pop(key, None)
        if value is None:
            return GLib.SOURCE_REMOVE
        driver = self._driver
        if not self._submit(
            f"write:{key}",
            lambda: driver.set_setting(key, value),
        ):
            # Preserve the user's latest value if shutdown/device switching
            # raced with this timeout callback.
            self._pending_values.setdefault(key, value)
            if not self._shutting_down:
                self._write_sources[key] = GLib.timeout_add(
                    100,
                    self._begin_write,
                    key,
                )
        return GLib.SOURCE_REMOVE

    def _cancel_debounces(self) -> None:
        for source in self._write_sources.values():
            GLib.source_remove(source)
        self._write_sources.clear()
        self._pending_values.clear()

    # ----- access and errors --------------------------------------------

    def _grant_access(self, _banner: Adw.Banner) -> None:
        if self._selected is None or self._io_inflight:
            return
        detected = self._selected
        self._set_status(_("Authorizing"), "warning")
        self._submit(
            "grant",
            lambda: grant_temporary_access(detected, cancel_event=self._cancel_event),
        )

    def _handle_task_error(self, kind: str, error: BaseException) -> None:
        if isinstance(error, DeviceTransientError):
            if kind == "initial" and not self._shutting_down:
                self._initial_pending = True
                GLib.timeout_add(180, self._ensure_initial)
            return
        if isinstance(error, USBAccessCancelledError):
            self._set_status(_("No access"), "warning")
            return
        if isinstance(error, DevicePermissionError):
            self._connected = False
            self._set_controls_sensitive(False)
            self.access_banner.set_revealed(True)
            self._set_status(_("No access"), "warning")
            return
        if isinstance(error, DeviceNotFoundError):
            self._connected = False
            self._set_controls_sensitive(False)
            self._set_status(_("Disconnected"), "warning")
            self._scan_devices(force=True)
            return
        if isinstance(error, (DeviceTimeoutError, DeviceBusyError)):
            self._set_status(_("USB busy"), "warning")
            self._toast(str(error))
            return
        if isinstance(error, USBAccessError):
            self._set_status(_("No access"), "warning")
            self._toast(str(error))
            return
        self._show_error(error)

    def _show_error(self, error: BaseException) -> None:
        self._set_status(_("Error"), "error")
        self._toast(str(error) or error.__class__.__name__)
        if os.environ.get("SHANLING_CONTROL_DEBUG"):
            print(f"[Shanling USB] {type(error).__name__}: {error}", file=sys.stderr)

    # ----- lifetime ------------------------------------------------------

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._cancel_event.set()
        self._cancel_debounces()
        for source in (self._poll_source, self._scan_source):
            if source:
                try:
                    GLib.source_remove(source)
                except Exception:
                    pass
        if self._driver is not None:
            try:
                self._driver.close()
            except Exception:
                pass
        self._driver = None
        self._close_retired_drivers()
        self._executor.shutdown(wait=False, cancel_futures=True)


class ShanlingApplication(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window: ShanlingWindow | None = None
        self.connect("activate", self._activate)

        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", self._about)
        self.add_action(about)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_args: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<primary>q"])

    def _activate(self, _application: Adw.Application) -> None:
        if self.window is None:
            self.window = ShanlingWindow(self)
        self.window.present()

    def _about(self, _action: Gio.SimpleAction, _parameter: Any) -> None:
        if self.window is None:
            return
        about = Adw.AboutWindow(
            transient_for=self.window,
            application_name=APP_NAME,
            application_icon="audio-card-symbolic",
            version=APP_VERSION,
            developer_name="Open-source Shanling USB protocol project",
            website=PROJECT_URL,
            license_type=getattr(Gtk.License, "0BSD", Gtk.License.CUSTOM),
            comments=_(
                "Controls supported Shanling USB DACs using protocols recovered from "
                "Eddict Player. Non-UA4 drivers should be treated as experimental until "
                "verified on each hardware revision."
            ),
        )
        about.set_issue_url(PROJECT_URL + "/issues")
        about.set_developers(["Shanling Control contributors"])
        about.set_release_notes(
            "<p>Supported models:</p><p>" + ", ".join(supported_device_summary()) + "</p>"
        )
        about.present()

    def do_shutdown(self) -> None:
        if self.window is not None:
            self.window.shutdown()
        Gio.Application.do_shutdown(self)


def main() -> int:
    Adw.init()
    return ShanlingApplication().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
