"""System-tray / XFCE panel status icon for 1-click Quick Panel access."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.features.focus_tools.service import FocusMode, spawn_focus_timer
from kali_ux.features.quick_panel.popup import QuickPanelPopup
from kali_ux.features.window_switcher.engine.config import load_config
from kali_ux.platform.gtk import load_gtk3


class QuickPanelTray:
    """Hosts a Gtk.StatusIcon on the XFCE panel that toggles QuickPanelPopup."""

    def __init__(self, Gtk, Gdk, GLib):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GLib = GLib
        self._popup: QuickPanelPopup | None = None
        self.icon = Gtk.StatusIcon()
        local_svg = Path(__file__).resolve().parents[4] / "packaging" / "icons" / "kali-ux.svg"
        if local_svg.is_file():
            self.icon.set_from_file(str(local_svg))
        else:
            self.icon.set_from_icon_name("kali-ux")
        self.icon.set_tooltip_text("Kali UX Quick Panel")
        self.icon.set_visible(True)
        self.icon.connect("activate", lambda *_a: self.toggle_popup())
        self.icon.connect("popup-menu", self._on_popup_menu)

    def _close_popup(self) -> None:
        popup = self._popup
        self._popup = None
        if popup is not None:
            try:
                popup.window.destroy()
            except Exception:
                pass

    def toggle_popup(self) -> None:
        if self._popup is not None and self._popup.window.get_visible():
            self._close_popup()
            return
        self._close_popup()
        popup = QuickPanelPopup(
            self.Gtk,
            self.Gdk,
            load_config(),
            on_close=self._close_popup,
        )
        self._position_near_tray(popup)
        self._popup = popup
        popup.show()

    def _position_near_tray(self, popup: QuickPanelPopup) -> None:
        try:
            ok, _screen, area, _orient = self.icon.get_geometry()
        except Exception:
            return
        if not ok:
            return
        _min_r, nat_r = popup.window.get_preferred_size()
        pw = max(360, nat_r.width)
        ph = max(240, nat_r.height)
        display = self.Gdk.Display.get_default()
        monitor = (
            display.get_monitor_at_point(area.x, area.y)
            if display is not None
            else None
        )
        if monitor is None and display is not None:
            monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is None:
            return
        wa = (
            monitor.get_workarea()
            if hasattr(monitor, "get_workarea")
            else monitor.get_geometry()
        )
        px = max(wa.x + 8, min(area.x + area.width - pw, wa.x + wa.width - pw - 8))
        # Place below top panel or above bottom panel
        if area.y < wa.y + wa.height // 2:
            py = max(wa.y + 8, area.y + area.height + 6)
        else:
            py = max(wa.y + 8, area.y - ph - 6)
        popup.window.move(px, py)

    def _on_popup_menu(self, _icon, button: int, activate_time: int) -> None:
        menu = self.Gtk.Menu()

        open_item = self.Gtk.MenuItem(label="Open Quick Panel")
        open_item.connect("activate", lambda *_a: self.toggle_popup())
        menu.append(open_item)

        fm = FocusMode()
        fm.sync_from_recovery()
        if fm.active:
            focus_item = self.Gtk.MenuItem(label="Restore Notifications (Focus Off)")
            focus_item.connect("activate", lambda *_a: fm.disable())
        else:
            focus_item = self.Gtk.MenuItem(label="Start Focus Mode (25m)")

            def _start_focus(*_a):
                if fm.enable(duration_minutes=25):
                    spawn_focus_timer(25, fm.session_id)

            focus_item.connect("activate", _start_focus)
        menu.append(focus_item)

        gui_item = self.Gtk.MenuItem(label="Open Kali UX Settings")
        gui_item.connect("activate", lambda *_a: self._launch_gui())
        menu.append(gui_item)

        menu.append(self.Gtk.SeparatorMenuItem())
        quit_item = self.Gtk.MenuItem(label="Quit Panel Icon")
        quit_item.connect("activate", lambda *_a: self.Gtk.main_quit())
        menu.append(quit_item)

        menu.show_all()
        menu.popup(None, None, None, None, button, activate_time)

    @staticmethod
    def _launch_gui() -> None:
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


def run_quick_panel_tray() -> int:
    if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        print("Quick Panel tray icon requires an active X11 session.")
        return 1
    Gdk, GLib, Gtk, _Pango, _Wnck = load_gtk3()
    tray = QuickPanelTray(Gtk, Gdk, GLib)
    pid_file = DATA_HOME / "panel_tray.pid"
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        os.chmod(pid_file, 0o600)
    except OSError:
        pid_file = None

    signal.signal(signal.SIGINT, lambda *_: Gtk.main_quit())
    signal.signal(signal.SIGTERM, lambda *_: Gtk.main_quit())
    try:
        Gtk.main()
    finally:
        tray._close_popup()
        if isinstance(pid_file, Path):
            try:
                if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(
                    os.getpid()
                ):
                    pid_file.unlink()
            except OSError:
                pass
    return 0
