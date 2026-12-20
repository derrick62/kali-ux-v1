"""Modernized Action-Center-style GTK3 Quick Panel popup matching Control Center design."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from kali_ux.features.focus_tools.service import FocusMode, spawn_focus_timer
from kali_ux.features.quick_panel.actions import ACTIONS
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.features.window_switcher.engine.config import load_config
from kali_ux.features.window_switcher.engine.helpers import LayoutEngine
from kali_ux.platform.gtk import load_gtk3


def _build_quick_panel_css() -> bytes:
    return b"""
window#kali-ux-quick-panel {
    background-color: transparent;
}
.qp-frame {
    background-color: @theme_bg_color;
    color: @theme_fg_color;
    border: 1px solid alpha(@theme_fg_color, 0.16);
    border-radius: 16px;
    padding: 16px;
}
.qp-title {
    font-size: 15px;
    font-weight: 700;
}
.qp-card {
    background-color: @theme_base_color;
    color: @theme_text_color;
    border: 1px solid alpha(@theme_fg_color, 0.12);
    border-radius: 12px;
    padding: 10px 12px;
}
.qp-tile {
    border-radius: 10px;
    padding: 10px 8px;
}
.qp-pill {
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}
.qp-pill-active {
    background-color: rgba(46, 160, 67, 0.18);
    color: #3fb950;
    border: 1px solid rgba(46, 160, 67, 0.45);
}
.qp-pill-idle {
    background-color: alpha(@theme_fg_color, 0.08);
    color: alpha(@theme_fg_color, 0.72);
    border: 1px solid alpha(@theme_fg_color, 0.14);
}
.qp-muted {
    color: alpha(@theme_fg_color, 0.68);
    font-size: 11px;
}
"""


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
        self.window.set_name("kali-ux-quick-panel")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_app_paintable(True)
        self.window.set_default_size(380, -1)

        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None and screen.is_composited():
                self.window.set_visual(rgba)
        except Exception:
            pass

        css = Gtk.CssProvider()
        css.load_from_data(_build_quick_panel_css())
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        self._ignore_focus_out_until = 0.0
        self._focus_duration_min: int | None = 25
        self._countdown_timer_id: int | None = None

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        frame.get_style_context().add_class("qp-frame")

        # Header
        header = Gtk.Box(spacing=8)
        local_svg = Path(__file__).resolve().parents[4] / "packaging" / "icons" / "kali-ux.svg"
        if local_svg.is_file():
            try:
                from gi.repository import GdkPixbuf

                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(local_svg), 18, 18, True)
                header.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
            except Exception:
                pass
        heading = Gtk.Label(label="Quick Panel")
        heading.set_halign(Gtk.Align.START)
        heading.get_style_context().add_class("qp-title")
        header.pack_start(heading, True, True, 0)

        self._status_pill = Gtk.Label(label="● Ready")
        self._status_pill.get_style_context().add_class("qp-pill")
        self._status_pill.get_style_context().add_class("qp-pill-idle")
        header.pack_start(self._status_pill, False, False, 0)

        settings_btn = Gtk.Button()
        settings_btn.set_tooltip_text("Open Kali UX Control Center")
        settings_btn.add(
            Gtk.Image.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.MENU)
        )
        settings_btn.connect("clicked", lambda *_: (self._open_control_center(), self.hide()))
        header.pack_end(settings_btn, False, False, 0)
        frame.pack_start(header, False, False, 0)

        # Quick Tiles Grid
        st = self.service.status()
        toggles = Gtk.Grid(column_spacing=8, row_spacing=8)
        toggles.set_column_homogeneous(True)

        self._mute_icon, self._mute_lbl, self.mute_btn = self._make_tile(
            True,
            "audio-volume-muted-symbolic" if st.muted else "audio-volume-high-symbolic",
            "Muted" if st.muted else "Audio",
        )
        self.mute_btn.set_active(bool(st.muted))
        self.mute_btn.set_sensitive(st.volume_percent is not None)
        self._sync_tile_style(self.mute_btn, bool(st.muted))
        self.mute_btn.connect("toggled", self._on_mute_toggled)
        toggles.attach(self.mute_btn, 0, 0, 1, 1)

        self._wifi_icon, self._wifi_lbl, self.wifi_btn = self._make_tile(
            True,
            "network-wireless-symbolic",
            "Wi-Fi: On" if st.wifi_enabled else "Wi-Fi: Off",
        )
        self.wifi_btn.set_active(bool(st.wifi_enabled))
        self.wifi_btn.set_sensitive(st.wifi_enabled is not None)
        self._sync_tile_style(self.wifi_btn, bool(st.wifi_enabled))
        self.wifi_btn.connect("toggled", self._on_wifi_toggled)
        toggles.attach(self.wifi_btn, 1, 0, 1, 1)

        self._bt_icon, self._bt_lbl, self.bt_btn = self._make_tile(
            True,
            "bluetooth-symbolic",
            "Bluetooth: On" if st.bluetooth_enabled else "Bluetooth: Off",
        )
        self.bt_btn.set_active(bool(st.bluetooth_enabled))
        self.bt_btn.set_sensitive(st.bluetooth_enabled is not None)
        self._sync_tile_style(self.bt_btn, bool(st.bluetooth_enabled))
        self.bt_btn.connect("toggled", self._on_bt_toggled)
        toggles.attach(self.bt_btn, 0, 1, 1, 1)

        self._dnd_icon, self._dnd_lbl, self.dnd_btn = self._make_tile(
            True,
            "preferences-system-notifications-symbolic",
            self._format_focus_label(),
        )
        self.dnd_btn.set_active(self.focus.active)
        self._sync_tile_style(self.dnd_btn, self.focus.active)
        self.dnd_btn.connect("toggled", self._on_dnd_toggled)
        toggles.attach(self.dnd_btn, 1, 1, 1, 1)

        self._pres_icon, self._pres_lbl, self.pres_btn = self._make_tile(
            True,
            "video-display-symbolic",
            "Keep Awake: On" if st.presentation_mode else "Keep Awake",
        )
        self.pres_btn.set_active(bool(st.presentation_mode))
        self.pres_btn.set_sensitive(st.presentation_mode is not None)
        self._sync_tile_style(self.pres_btn, bool(st.presentation_mode))
        self.pres_btn.connect("toggled", self._on_presentation_toggled)
        toggles.attach(self.pres_btn, 0, 2, 1, 1)

        self._power_icon, self._power_lbl, self.power_btn = self._make_tile(
            False,
            "battery-good-symbolic",
            f"Power: {st.power_profile}" if st.power_profile else "Power: N/A",
        )
        self.power_btn.set_sensitive(st.power_profile is not None)
        self.power_btn.connect("clicked", self._on_power_cycle)
        toggles.attach(self.power_btn, 1, 2, 1, 1)
        frame.pack_start(toggles, False, False, 0)

        # Focus Timer Card
        focus_card = Gtk.Box(spacing=6)
        focus_card.get_style_context().add_class("qp-card")
        dur_lbl = Gtk.Label(label="Focus timer")
        dur_lbl.get_style_context().add_class("qp-muted")
        focus_card.pack_start(dur_lbl, False, False, 0)
        self._dur_buttons: list[tuple[int | None, object]] = []
        for mins, title in ((15, "15m"), (25, "25m"), (45, "45m"), (None, "∞")):
            db = Gtk.Button(label=title)
            if mins == self._focus_duration_min:
                db.get_style_context().add_class("suggested-action")
            db.connect("clicked", lambda _b, m=mins: self._select_focus_duration(m))
            focus_card.pack_start(db, True, True, 0)
            self._dur_buttons.append((mins, db))
        frame.pack_start(focus_card, False, False, 0)

        self._vol_timer_id: int | None = None
        self._br_timer_id: int | None = None

        # Sliders Card
        if st.volume_percent is not None or st.brightness_percent is not None:
            sliders_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            sliders_card.get_style_context().add_class("qp-card")

            if st.volume_percent is not None:
                vol_box = Gtk.Box(spacing=8)
                vol_box.pack_start(
                    Gtk.Image.new_from_icon_name("audio-volume-medium-symbolic", Gtk.IconSize.MENU),
                    False,
                    False,
                    0,
                )
                vol_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
                vol_scale.set_value(st.volume_percent)
                vol_scale.set_draw_value(False)
                self._vol_val_lbl = Gtk.Label(label=f"{st.volume_percent}%")
                self._vol_val_lbl.set_width_chars(4)
                self._vol_val_lbl.get_style_context().add_class("qp-muted")
                vol_scale.connect("value-changed", self._on_volume_changed)
                vol_box.pack_start(vol_scale, True, True, 0)
                vol_box.pack_end(self._vol_val_lbl, False, False, 0)
                sliders_card.pack_start(vol_box, False, False, 0)

            if st.brightness_percent is not None:
                br_box = Gtk.Box(spacing=8)
                br_box.pack_start(
                    Gtk.Image.new_from_icon_name("display-brightness-symbolic", Gtk.IconSize.MENU),
                    False,
                    False,
                    0,
                )
                br_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 5, 100, 5)
                br_scale.set_value(st.brightness_percent)
                br_scale.set_draw_value(False)
                self._br_val_lbl = Gtk.Label(label=f"{st.brightness_percent}%")
                self._br_val_lbl.set_width_chars(4)
                self._br_val_lbl.get_style_context().add_class("qp-muted")
                br_scale.connect("value-changed", self._on_brightness_changed)
                br_box.pack_start(br_scale, True, True, 0)
                br_box.pack_end(self._br_val_lbl, False, False, 0)
                sliders_card.pack_start(br_box, False, False, 0)

            frame.pack_start(sliders_card, False, False, 0)

        # Settings shortcuts
        links = Gtk.Box(spacing=6)
        for key in ACTIONS:
            if self.service.action_available(key):
                btn = Gtk.Button(label=key.title())
                btn.connect(
                    "clicked",
                    lambda _b, k=key: (self.service.open_action(k), self.hide()),
                )
                links.pack_start(btn, True, True, 0)
        if links.get_children():
            frame.pack_start(links, False, False, 0)

        self.window.add(frame)
        self.window.connect("key-press-event", self._on_key)
        self.window.connect("focus-out-event", self._on_focus_out)

        self._refresh_header_pill()
        monitor = LayoutEngine.pick_monitor(Gdk, config)
        rect = (
            monitor.get_workarea()
            if hasattr(monitor, "get_workarea")
            else monitor.get_geometry()
        )
        _min_r, nat_r = self.window.get_preferred_size()
        pw = max(380, nat_r.width)
        ph = max(240, nat_r.height)
        self.window.move(rect.x + rect.width - pw - 16, rect.y + rect.height - ph - 16)

    def _make_tile(self, toggle: bool, icon_name: str, text: str):
        btn = self.Gtk.ToggleButton() if toggle else self.Gtk.Button()
        btn.get_style_context().add_class("qp-tile")
        box = self.Gtk.Box(spacing=8)
        img = self.Gtk.Image.new_from_icon_name(icon_name, self.Gtk.IconSize.MENU)
        lbl = self.Gtk.Label(label=text)
        lbl.set_halign(self.Gtk.Align.START)
        box.pack_start(img, False, False, 0)
        box.pack_start(lbl, True, True, 0)
        btn.add(box)
        return img, lbl, btn

    @staticmethod
    def _sync_tile_style(btn, active: bool) -> None:
        ctx = btn.get_style_context()
        if active:
            ctx.add_class("suggested-action")
        else:
            ctx.remove_class("suggested-action")

    def _refresh_header_pill(self) -> None:
        ctx = self._status_pill.get_style_context()
        ctx.remove_class("qp-pill-active")
        ctx.remove_class("qp-pill-idle")
        if self.focus.active:
            rem_sec = self.focus.remaining_seconds()
            if rem_sec is not None:
                mins, secs = divmod(rem_sec, 60)
                self._status_pill.set_text(f"● Focus {mins:02d}:{secs:02d}")
            else:
                self._status_pill.set_text("● Focus On")
            ctx.add_class("qp-pill-active")
        else:
            self._status_pill.set_text("● Ready")
            ctx.add_class("qp-pill-idle")

    def _format_focus_label(self) -> str:
        if not self.focus.active:
            return "Focus Mode"
        rem_sec = self.focus.remaining_seconds()
        if rem_sec is not None:
            mins, secs = divmod(rem_sec, 60)
            return f"Focus: {mins:02d}:{secs:02d}"
        return "Focus: On"

    def _select_focus_duration(self, mins: int | None) -> None:
        self._focus_duration_min = mins
        for m, btn in self._dur_buttons:
            self._sync_tile_style(btn, m == mins)

    def _tick_countdown(self) -> bool:
        if not self.focus.active:
            self._countdown_timer_id = None
            self._dnd_lbl.set_text("Focus Mode")
            self._sync_tile_style(self.dnd_btn, False)
            self._refresh_header_pill()
            return False
        self._dnd_lbl.set_text(self._format_focus_label())
        self._refresh_header_pill()
        return True

    def _on_volume_changed(self, scale) -> None:
        from gi.repository import GLib

        if self._vol_timer_id is not None:
            GLib.source_remove(self._vol_timer_id)
        val = int(scale.get_value())
        if hasattr(self, "_vol_val_lbl"):
            self._vol_val_lbl.set_text(f"{val}%")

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
        if hasattr(self, "_br_val_lbl"):
            self._br_val_lbl.set_text(f"{val}%")

        def _apply():
            self._br_timer_id = None
            self.service.set_brightness(val)
            return False

        self._br_timer_id = GLib.timeout_add(90, _apply)

    def _on_mute_toggled(self, btn) -> None:
        self.service.toggle_mute()
        active = bool(btn.get_active())
        self._mute_lbl.set_text("Muted" if active else "Audio")
        self._mute_icon.set_from_icon_name(
            "audio-volume-muted-symbolic" if active else "audio-volume-high-symbolic",
            self.Gtk.IconSize.MENU,
        )
        self._sync_tile_style(btn, active)

    def _on_wifi_toggled(self, btn) -> None:
        active = bool(btn.get_active())
        self.service.set_wifi(active)
        self._wifi_lbl.set_text("Wi-Fi: On" if active else "Wi-Fi: Off")
        self._sync_tile_style(btn, active)

    def _on_bt_toggled(self, btn) -> None:
        active = bool(btn.get_active())
        self.service.set_bluetooth(active)
        self._bt_lbl.set_text("Bluetooth: On" if active else "Bluetooth: Off")
        self._sync_tile_style(btn, active)

    def _on_dnd_toggled(self, btn) -> None:
        want = bool(btn.get_active())
        if self.on_focus_toggle is not None:
            self.on_focus_toggle(want)
            self._sync_tile_style(btn, self.focus.active)
            self._dnd_lbl.set_text(self._format_focus_label())
            self._refresh_header_pill()
            return
        if want:
            dur = self._focus_duration_min
            if self.focus.enable(duration_minutes=dur):
                self._sync_tile_style(btn, True)
                self._dnd_lbl.set_text(self._format_focus_label())
                self._refresh_header_pill()
                if dur is not None:
                    spawn_focus_timer(dur, self.focus.session_id)
                self._start_countdown_if_needed()
            else:
                btn.set_active(False)
                self._sync_tile_style(btn, False)
                self._dnd_lbl.set_text("Focus Mode")
                self._refresh_header_pill()
        else:
            self.focus.disable()
            self._sync_tile_style(btn, False)
            self._dnd_lbl.set_text("Focus Mode")
            self._refresh_header_pill()

    def _on_presentation_toggled(self, btn) -> None:
        active = bool(btn.get_active())
        self.service.set_presentation_mode(active)
        self._pres_lbl.set_text("Keep Awake: On" if active else "Keep Awake")
        self._sync_tile_style(btn, active)

    def _on_power_cycle(self, _btn) -> None:
        nxt = self.service.cycle_power_profile()
        if nxt:
            self._power_lbl.set_text(f"Power: {nxt}")

    @staticmethod
    def _open_control_center() -> None:
        exe = shutil.which("kali-ux-gui") or shutil.which("kali-ux")
        if exe and exe.endswith("kali-ux-gui"):
            argv = [exe]
        elif exe:
            argv = [exe, "gui"]
        else:
            argv = [sys.executable, "-m", "kali_ux", "gui"]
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

    def _on_key(self, _w, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _on_focus_out(self, *_args) -> bool:
        if time.monotonic() < self._ignore_focus_out_until:
            return False
        self.hide()
        return False

    def _start_countdown_if_needed(self) -> None:
        if self.focus.active and self.focus.remaining_seconds() is not None:
            if self._countdown_timer_id is None:
                from gi.repository import GLib

                self._countdown_timer_id = GLib.timeout_add_seconds(1, self._tick_countdown)

    def show(self) -> None:
        self._ignore_focus_out_until = time.monotonic() + 0.35
        self._start_countdown_if_needed()
        self.window.show_all()
        self.window.present()

    def hide(self) -> None:
        if self._countdown_timer_id is not None:
            from gi.repository import GLib

            GLib.source_remove(self._countdown_timer_id)
            self._countdown_timer_id = None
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
