"""Floating Action-Center-style GTK3 Quick Panel popup."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from kali_ux.features.focus_tools.service import FocusMode
from kali_ux.features.quick_panel.actions import ACTIONS
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.features.window_switcher.engine.config import load_config
from kali_ux.features.window_switcher.engine.helpers import LayoutEngine
from kali_ux.features.window_switcher.engine.theme import ThemeManager
from kali_ux.platform.gtk import load_gtk3


class QuickPanelPopup:
    """Compact floating Quick Panel anchored to bottom-right of the active monitor."""

    def __init__(
        self,
        Gtk,
        Gdk,
        config,
        service: QuickPanelService | None = None,
        focus: FocusMode | None = None,
        *,
        on_close=None,
        on_focus_toggle=None,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.service = service or QuickPanelService()
        self.focus = focus or FocusMode()
        if not self.focus.active:
            self.focus.sync_from_recovery()
        self.on_close = on_close
        self.on_focus_toggle = on_focus_toggle

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Quick Panel")
        self.window.set_name("kali-ux-popup")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_app_paintable(True)
        self.window.set_default_size(360, -1)

        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None and screen.is_composited():
                self.window.set_visual(rgba)
        except Exception:
            pass

        self._theme = ThemeManager(config)
        self._theme.apply()

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        frame.get_style_context().add_class("frame")

        heading = Gtk.Label(label="Quick Panel")
        heading.set_halign(Gtk.Align.START)
        heading.get_style_context().add_class("heading")
        frame.pack_start(heading, False, False, 0)

        st = self.service.status()
        toggles = Gtk.Grid(column_spacing=8, row_spacing=8)
        toggles.set_column_homogeneous(True)

        self.mute_btn = Gtk.ToggleButton(label="Muted" if st.muted else "Audio")
        self.mute_btn.set_active(bool(st.muted))
        self.mute_btn.set_sensitive(st.volume_percent is not None)
        self.mute_btn.connect("toggled", self._on_mute_toggled)
        toggles.attach(self.mute_btn, 0, 0, 1, 1)

        self.wifi_btn = Gtk.ToggleButton(
            label="Wi-Fi: On" if st.wifi_enabled else "Wi-Fi: Off"
        )
        self.wifi_btn.set_active(bool(st.wifi_enabled))
        self.wifi_btn.set_sensitive(st.wifi_enabled is not None)
        self.wifi_btn.connect("toggled", self._on_wifi_toggled)
        toggles.attach(self.wifi_btn, 1, 0, 1, 1)

        self.bt_btn = Gtk.ToggleButton(
            label="Bluetooth: On" if st.bluetooth_enabled else "Bluetooth: Off"
        )
        self.bt_btn.set_active(bool(st.bluetooth_enabled))
        self.bt_btn.set_sensitive(st.bluetooth_enabled is not None)
        self.bt_btn.connect("toggled", self._on_bt_toggled)
        toggles.attach(self.bt_btn, 0, 1, 1, 1)

        rem_sec = self.focus.remaining_seconds()
        focus_label = (
            f"Focus: On ({max(1, rem_sec // 60)}m)"
            if self.focus.active and rem_sec is not None
            else ("Focus: On" if self.focus.active else "Focus Mode")
        )
        self.dnd_btn = Gtk.ToggleButton(label=focus_label)
        self.dnd_btn.set_active(self.focus.active)
        self.dnd_btn.connect("toggled", self._on_dnd_toggled)
        toggles.attach(self.dnd_btn, 1, 1, 1, 1)

        self.pres_btn = Gtk.ToggleButton(
            label="Keep Awake: On" if st.presentation_mode else "Keep Awake"
        )
        self.pres_btn.set_active(bool(st.presentation_mode))
        self.pres_btn.set_sensitive(st.presentation_mode is not None)
        self.pres_btn.connect("toggled", self._on_presentation_toggled)
        toggles.attach(self.pres_btn, 0, 2, 1, 1)

        self.power_btn = Gtk.Button(
            label=f"Power: {st.power_profile}" if st.power_profile else "Power: N/A"
        )
        self.power_btn.set_sensitive(st.power_profile is not None)
        self.power_btn.connect("clicked", self._on_power_cycle)
        toggles.attach(self.power_btn, 1, 2, 1, 1)
        frame.pack_start(toggles, False, False, 0)

        self._vol_timer_id: int | None = None
        self._br_timer_id: int | None = None

        if st.volume_percent is not None:
            vol_box = Gtk.Box(spacing=8)
            vol_box.pack_start(Gtk.Label(label="Volume"), False, False, 0)
            vol_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
            vol_scale.set_value(st.volume_percent)
            vol_scale.set_draw_value(True)
            vol_scale.connect("value-changed", self._on_volume_changed)
            vol_box.pack_start(vol_scale, True, True, 0)
            frame.pack_start(vol_box, False, False, 0)

        if st.brightness_percent is not None:
            br_box = Gtk.Box(spacing=8)
            br_box.pack_start(Gtk.Label(label="Brightness"), False, False, 0)
            br_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 5, 100, 5)
            br_scale.set_value(st.brightness_percent)
            br_scale.set_draw_value(True)
            br_scale.connect("value-changed", self._on_brightness_changed)
            br_box.pack_start(br_scale, True, True, 0)
            frame.pack_start(br_box, False, False, 0)

        links = Gtk.Box(spacing=6)
        for key in ACTIONS:
            if self.service.action_available(key):
                btn = Gtk.Button(label=key.title())
                btn.connect(
                    "clicked",
                    lambda _b, k=key: (self.service.open_action(k), self.hide()),
                )
                links.pack_start(btn, True, True, 0)
        frame.pack_start(links, False, False, 0)

        self.window.add(frame)
        self.window.connect("key-press-event", self._on_key)
        self.window.connect("focus-out-event", lambda *_: self.hide() or False)

        monitor = LayoutEngine.pick_monitor(Gdk, config)
        rect = (
            monitor.get_workarea()
            if hasattr(monitor, "get_workarea")
            else monitor.get_geometry()
        )
        _min_r, nat_r = self.window.get_preferred_size()
        pw = max(360, nat_r.width)
        ph = max(220, nat_r.height)
        self.window.move(rect.x + rect.width - pw - 16, rect.y + rect.height - ph - 16)

    def _on_volume_changed(self, scale) -> None:
        from gi.repository import GLib

        if self._vol_timer_id is not None:
            GLib.source_remove(self._vol_timer_id)
        val = int(scale.get_value())

        def _apply():
            self._vol_timer_id = None
            self.service.set_volume(val)
            return False

        self._vol_timer_id = GLib.timeout_add(90, _apply)

    def _on_brightness_changed(self, scale) -> None:
        from gi.repository import GLib

        if self._br_timer_id is not None:
            GLib.source_remove(self._br_timer_id)
        val = int(scale.get_value())

        def _apply():
            self._br_timer_id = None
            self.service.set_brightness(val)
            return False

        self._br_timer_id = GLib.timeout_add(90, _apply)

    def _on_mute_toggled(self, btn) -> None:
        self.service.toggle_mute()
        btn.set_label("Muted" if btn.get_active() else "Audio")

    def _on_wifi_toggled(self, btn) -> None:
        active = btn.get_active()
        self.service.set_wifi(active)
        btn.set_label("Wi-Fi: On" if active else "Wi-Fi: Off")

    def _on_bt_toggled(self, btn) -> None:
        active = btn.get_active()
        self.service.set_bluetooth(active)
        btn.set_label("Bluetooth: On" if active else "Bluetooth: Off")

    def _on_dnd_toggled(self, btn) -> None:
        want = btn.get_active()
        if self.on_focus_toggle is not None:
            self.on_focus_toggle(want)
            btn.set_label("Focus: On" if self.focus.active else "Focus Mode")
            return
        if want:
            if self.focus.enable(duration_minutes=25):
                btn.set_label("Focus: On (25m)")
                exe = shutil.which("kali-ux")
                argv = (
                    [exe, "focus", "--timer", "25"]
                    if exe
                    else [sys.executable, "-m", "kali_ux", "focus", "--timer", "25"]
                )
                try:
                    subprocess.Popen(
                        argv,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                        close_fds=True,
                    )
                except OSError:
                    pass
            else:
                btn.set_active(False)
                btn.set_label("Focus Mode")
        else:
            self.focus.disable()
            btn.set_label("Focus Mode")

    def _on_presentation_toggled(self, btn) -> None:
        active = btn.get_active()
        self.service.set_presentation_mode(active)
        btn.set_label("Keep Awake: On" if active else "Keep Awake")

    def _on_power_cycle(self, btn) -> None:
        nxt = self.service.cycle_power_profile()
        if nxt:
            btn.set_label(f"Power: {nxt}")

    def _on_key(self, _w, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def show(self) -> None:
        self.window.show_all()
        self.window.present()

    def hide(self) -> None:
        self.window.hide()
        if self.on_close is not None:
            self.on_close()


def run_quick_panel_popup() -> int:
    if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        print("Quick Panel popup requires an active X11 session.")
        return 1
    Gdk, _GLib, Gtk, _Pango, _Wnck = load_gtk3()
    popup = QuickPanelPopup(Gtk, Gdk, load_config(), on_close=Gtk.main_quit)
    popup.show()
    Gtk.main()
    return 0
