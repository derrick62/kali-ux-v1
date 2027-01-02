"""Interactive GTK3 dashboard for the Kali UX prototype.

All desktop mutations are explicit user actions. The UI does not elevate privileges,
change xfwm4 configuration, or start an input listener automatically.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

from kali_ux.control_center.controller import ControlCenterController
from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.lifecycle import ProcessLifecycleHandler
from kali_ux.features.snap_assist.autostart import SnapWatcherProcess
from kali_ux.features.snap_assist.service import SnapService
from kali_ux.features.window_switcher.engine.config import (
    load_config as load_swipeswitch_config,
)
from kali_ux.features.window_switcher.process import SwipeSwitchProcess
from kali_ux.platform.gtk import load_gtk3
from kali_ux.ui.files_actions import FilesActionsMixin
from kali_ux.ui.geometry import WindowGeometryMixin
from kali_ux.ui.pages.files import files as build_files_page
from kali_ux.ui.pages.settings import (
    about as build_about_page,
    diagnostics_page as build_diagnostics_page,
    gestures as build_gestures_page,
)
from kali_ux.ui.pages.windows import windows as build_windows_page
from kali_ux.ui.pages.writer import writer as build_writer_page
from kali_ux.ui.swipeswitch_actions import SwipeSwitchActionsMixin
from kali_ux.ui.widgets import WindowWidgetsMixin
from kali_ux.ui.window_state import MIN_HEIGHT, MIN_WIDTH
from kali_ux.ui.windows_actions import WindowActionsMixin
from kali_ux.ui.writer_actions import WriterActionsMixin


def _gtk():
    return load_gtk3()


class KaliUXWindow(
    WindowWidgetsMixin,
    WindowGeometryMixin,
    WindowActionsMixin,
    SwipeSwitchActionsMixin,
    FilesActionsMixin,
    WriterActionsMixin,
):
    def __init__(self, Gtk, Gdk, GLib, Pango, Wnck, application=None):
        self.Gtk, self.Gdk, self.GLib, self.Pango, self.Wnck = Gtk, Gdk, GLib, Pango, Wnck
        self.application = application
        self.model = ControlCenterModel()
        self.controller = ControlCenterController(self.model)
        self.config = self.model.config
        self._feature_controls = {}
        src_root = str(Path(__file__).resolve().parents[2])
        child_env = os.environ.copy()
        existing_pp = child_env.get("PYTHONPATH", "")
        if src_root not in existing_pp.split(os.pathsep):
            child_env["PYTHONPATH"] = (
                f"{src_root}{os.pathsep}{existing_pp}" if existing_pp else src_root
            )
        self.swipeswitch_process = SwipeSwitchProcess(
            fallback_argv=[sys.executable, "-m", "kali_ux.features.window_switcher.engine"],
            env=child_env,
        )
        self.model.register_lifecycle_handler(
            "window_switcher",
            ProcessLifecycleHandler(
                "window_switcher",
                self.swipeswitch_process,
                owner_name="control_center",
            ),
        )
        self._swipeswitch_poll_id = None
        self._swipeswitch_stop_deadline = None
        self._swipeswitch_stop_requested = False
        self.swipeswitch_button = None
        self.swipeswitch_config = load_swipeswitch_config()
        self.snap = SnapService()
        self.snap_watcher_process = SnapWatcherProcess(
            fallback_argv=[sys.executable, "-m", "kali_ux", "snap", "--watch"],
            env=child_env,
        )
        self.snap_watcher_button = None
        if application is not None:
            self.window = Gtk.ApplicationWindow(
                application=application, title="Kali UX · Desktop Control Center"
            )
        else:
            self.window = Gtk.Window(title="Kali UX · Desktop Control Center")
        local_icon = Path(__file__).resolve().parents[3] / "packaging" / "icons" / "kali-ux.svg"
        if local_icon.exists():
            try:
                self.window.set_icon_from_file(str(local_icon))
            except Exception:
                self.window.set_icon_name("kali-ux")
        else:
            self.window.set_icon_name("kali-ux")
        if hasattr(self.window, "set_wmclass"):
            self.window.set_wmclass("kali-ux", "Kali UX Control Center")
        self.window.set_size_request(MIN_WIDTH, MIN_HEIGHT)
        self.window.set_border_width(0)
        self._window_maximized = False
        self._last_normal_geometry = None
        self._geometry_save_timer_id = None
        self._restoring_geometry = True
        self._restore_window_geometry()
        self.window.connect("configure-event", self._on_window_configure)
        self.window.connect("window-state-event", self._on_window_state)
        self.window.connect("delete-event", self._on_delete_event)
        self.window.connect("destroy", self._on_destroy)
        self._install_accelerators()
        self.tokens = self._detect_design_tokens()
        self._style()
        self._notify_timer_id = None

        shell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.window.add(shell)

        # Left navigation rail
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sidebar_box.get_style_context().add_class("nav-sidebar")
        sidebar_box.set_size_request(215, -1)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.set_border_width(6)
        brand_icon = (
            Gtk.Image.new_from_file(str(local_icon))
            if local_icon.exists()
            else Gtk.Image.new_from_icon_name("kali-ux", Gtk.IconSize.LARGE_TOOLBAR)
        )
        if local_icon.exists():
            try:
                from gi.repository import GdkPixbuf

                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(local_icon), 28, 28, True)
                brand_icon = Gtk.Image.new_from_pixbuf(pb)
            except Exception:
                pass
        brand_lbl = Gtk.Label()
        brand_lbl.set_markup('<b>Kali UX</b>\n<span size="small" alpha="65%">Control Center</span>')
        brand_lbl.set_halign(Gtk.Align.START)
        brand.pack_start(brand_icon, False, False, 0)
        brand.pack_start(brand_lbl, True, True, 0)
        sidebar_box.pack_start(brand, False, False, 0)

        self.nav_list = Gtk.ListBox()
        self.nav_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.nav_list.get_style_context().add_class("nav-list")
        self._nav_rows: dict[str, object] = {}
        self.nav_list.connect("row-selected", self._on_nav_selected)
        sidebar_box.pack_start(self.nav_list, True, True, 0)
        shell.pack_start(sidebar_box, False, False, 0)

        # Right content area
        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        shell.pack_start(right_col, True, True, 0)

        self.info_bar = Gtk.InfoBar()
        self.info_bar.set_message_type(Gtk.MessageType.INFO)
        self.info_bar.set_show_close_button(True)
        self.info_label = Gtk.Label(label="")
        self.info_label.set_line_wrap(True)
        self.info_label.set_halign(Gtk.Align.START)
        self.info_bar.get_content_area().pack_start(self.info_label, True, True, 0)
        self.info_bar.connect("response", lambda bar, *_: bar.hide())
        self.info_bar.set_no_show_all(True)
        right_col.pack_start(self.info_bar, False, False, 0)

        self.stack = Gtk.Stack()
        if self.tokens.reduced_motion:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.stack.set_transition_duration(0)
        else:
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self.stack.set_transition_duration(self.tokens.effective_transition_ms)

        stack_scroll = Gtk.ScrolledWindow()
        stack_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        stack_scroll.add(self.stack)
        right_col.pack_start(stack_scroll, True, True, 0)

        build_gestures_page(self)
        build_windows_page(self)
        build_files_page(self)
        build_writer_page(self)
        build_diagnostics_page(self)
        build_about_page(self)
        self._apply_feature_preferences()
        self._set_swipeswitch_button(self.swipeswitch_process.running)
        self._set_snap_watcher_button(self.snap_watcher_process.running)
        if "gestures" in self._nav_rows:
            self.nav_list.select_row(self._nav_rows["gestures"])
        self.window.show_all()
        self.GLib.idle_add(self._finish_geometry_restore)


def main(argv=None):
    Gdk, GLib, Gtk, Pango, Wnck = _gtk()
    GLib.set_prgname("kali-ux")
    GLib.set_application_name("Kali UX Control Center")
    app = Gtk.Application(application_id="org.kali.KaliUX")
    holder = {"window": None}

    def _on_activate(gtk_app):
        win = holder["window"]
        if win is None:
            win = KaliUXWindow(Gtk, Gdk, GLib, Pango, Wnck, application=gtk_app)
            holder["window"] = win
        win.window.present()

    app.connect("activate", _on_activate)
    if hasattr(GLib, "unix_signal_add"):
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *_: app.quit() or True)
    return int(app.run(argv if argv is not None else []))
