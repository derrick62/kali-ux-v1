"""Interactive GTK3 dashboard for the Kali UX prototype.

All desktop mutations are explicit user actions. The UI does not elevate privileges,
change xfwm4 configuration, or start an input listener automatically.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

from kali_ux.control_center.controller import ControlCenterController
from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.lifecycle import ProcessLifecycleHandler
from kali_ux.core.paths import CONFIG_HOME
from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.diagnostics.report import build_report
from kali_ux.features.focus_tools.service import (
    FocusLifecycleHandler,
    FocusMode,
    spawn_focus_timer,
)
from kali_ux.features.quick_panel.autostart import (
    QuickPanelTrayProcess,
    is_panel_tray_autostart_enabled,
    set_panel_tray_autostart_enabled,
)
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.features.snap_assist.autostart import (
    SnapWatcherProcess,
    is_snap_autostart_enabled,
    set_snap_autostart_enabled,
)
from kali_ux.features.snap_assist.overlay import SnapAssistOverlay
from kali_ux.features.snap_assist.service import SnapService
from kali_ux.features.window_peek.service import WindowPeek
from kali_ux.features.window_switcher.autostart import (
    is_autostart_enabled,
    set_autostart_enabled,
)
from kali_ux.features.window_switcher.engine.activator import activate_window
from kali_ux.features.window_switcher.engine.config import (
    Config as SwipeSwitchConfig,
    load_config as load_swipeswitch_config,
    save_config as save_swipeswitch_config,
)
from kali_ux.features.window_switcher.engine.listener import detect_touchpad
from kali_ux.features.window_switcher.engine.task_view import TaskView
from kali_ux.features.window_switcher.process import SwipeSwitchProcess
from kali_ux.platform.commands import start_command
from kali_ux.platform.gtk import load_gtk3
from kali_ux.ui.pages.settings import (
    about as build_about_page,
    diagnostics_page as build_diagnostics_page,
    gestures as build_gestures_page,
    quick_panel_focus as build_quick_panel_focus_page,
)
from kali_ux.ui.pages.windows import windows as build_windows_page


def _gtk():
    return load_gtk3()


class KaliUXWindow:
    def __init__(self, Gtk, Gdk, GLib, Pango, Wnck, application=None):
        self.Gtk, self.Gdk, self.GLib, self.Pango, self.Wnck = Gtk, Gdk, GLib, Pango, Wnck
        self.application = application
        self.model = ControlCenterModel()
        self.controller = ControlCenterController(self.model)
        self.config = self.model.config
        self._feature_controls = {}
        self.focus = FocusMode()
        self.focus.sync_from_recovery()
        self.controller.recover_unclean_focus(self.focus)
        self.model.register_lifecycle_handler(
            "focus_tools",
            FocusLifecycleHandler(self.focus, owner_name="control_center"),
        )
        self._focus_timer_id = None
        self._focus_countdown_id = None
        rem = self.focus.remaining_seconds()
        self._focus_end_monotonic = (
            time.monotonic() + rem if self.focus.active and rem is not None else None
        )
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
        self.quick_panel = QuickPanelService()
        self.panel_tray_process = QuickPanelTrayProcess(
            fallback_argv=[sys.executable, "-m", "kali_ux", "panel", "--tray"],
            env=child_env,
        )
        self.panel_tray_button = None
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
        self.window.set_default_size(960, 680)
        self.window.set_size_request(720, 480)
        self.window.set_border_width(0)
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

        quick_btn = Gtk.Button(label="Open Quick Panel")
        quick_btn.get_style_context().add_class("suggested-action")
        quick_btn.connect("clicked", lambda *_: self.open_quick_panel())
        self._bind_feature_control("quick_panel", quick_btn)
        sidebar_box.pack_end(quick_btn, False, False, 0)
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
        build_quick_panel_focus_page(self)
        build_diagnostics_page(self)
        build_about_page(self)
        self._apply_feature_preferences()
        self._set_swipeswitch_button(self.swipeswitch_process.running)
        self._set_snap_watcher_button(self.snap_watcher_process.running)
        self._set_panel_tray_button(self.panel_tray_process.running)
        if self.focus.active and self._focus_end_monotonic is not None:
            self._focus_countdown_id = self.GLib.timeout_add_seconds(
                1, self._tick_focus_countdown
            )
        if "gestures" in self._nav_rows:
            self.nav_list.select_row(self._nav_rows["gestures"])
        self.window.show_all()

    def _detect_design_tokens(self):
        reduced = False
        settings = self.Gtk.Settings.get_default()
        if settings is not None:
            try:
                reduced = not bool(settings.get_property("gtk-enable-animations"))
            except Exception:
                reduced = False
        return DesignTokens(reduced_motion=reduced)

    def _install_accelerators(self):
        accel = self.Gtk.AccelGroup()
        self.window.add_accel_group(accel)
        key, mods = self.Gtk.accelerator_parse("<Control>q")
        if key:
            accel.connect(key, mods, self.Gtk.AccelFlags.VISIBLE, lambda *_: self.window.close())

    def _style(self):
        css = self.Gtk.CssProvider()
        base_css = build_css(self.tokens).encode("utf-8")
        css.load_from_data(base_css + b"""
            window { background-color: @theme_bg_color; color: @theme_fg_color; }
            stack { background-color: transparent; }
            .nav-sidebar {
                background-color: shade(@theme_bg_color, 0.94);
                border-right: 1px solid alpha(@theme_fg_color, 0.10);
                padding: 14px 10px;
            }
            .nav-list { background-color: transparent; }
            .nav-row {
                border-radius: 8px;
                padding: 9px 10px;
                margin-bottom: 2px;
            }
            .page-title { font-size: 20px; font-weight: 700; }
            .section-title { font-size: 13px; font-weight: 700; margin-top: 6px; }
            .settings-group {
                background-color: @theme_base_color;
                color: @theme_text_color;
                border: 1px solid alpha(@theme_fg_color, 0.13);
                border-radius: 12px;
            }
            .settings-row {
                padding: 11px 14px;
                border-bottom: 1px solid alpha(@theme_fg_color, 0.08);
            }
            .settings-group row:last-child .settings-row {
                border-bottom: none;
            }
            .status-pill {
                border-radius: 999px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            .status-running {
                background-color: rgba(46, 160, 67, 0.18);
                color: #3fb950;
                border: 1px solid rgba(46, 160, 67, 0.45);
            }
            .status-stopped {
                background-color: alpha(@theme_fg_color, 0.08);
                color: alpha(@theme_fg_color, 0.72);
                border: 1px solid alpha(@theme_fg_color, 0.15);
            }
            .status-warn {
                background-color: rgba(210, 153, 34, 0.18);
                color: #d29922;
                border: 1px solid rgba(210, 153, 34, 0.45);
            }
            button { padding: 7px 12px; border-radius: 8px; }
            entry, textview, treeview {
                background-color: @theme_base_color;
                color: @theme_text_color;
            }
            .panel {
                background-color: @theme_base_color;
                color: @theme_text_color;
                border: 1px solid alpha(@theme_fg_color, 0.13);
                border-radius: 12px;
                padding: 14px;
            }
            .muted { color: alpha(@theme_fg_color, 0.68); }
        """)
        self.Gtk.StyleContext.add_provider_for_screen(
            self.Gdk.Screen.get_default(), css, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _on_nav_selected(self, _listbox, row):
        if row is None:
            return
        for key, nav_row in self._nav_rows.items():
            if nav_row is row:
                self.stack.set_visible_child_name(key)
                break

    def _page(self, name, key=None, *, icon_name="preferences-system-symbolic", subtitle=None):
        page_key = key or name.lower().replace(" ", "-")
        outer = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_border_width(24)
        col = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=14)
        col.set_halign(self.Gtk.Align.CENTER)
        col.set_size_request(640, -1)
        outer.pack_start(col, False, False, 0)

        header = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=4)
        title_lbl = self.Gtk.Label(label=name)
        title_lbl.set_halign(self.Gtk.Align.START)
        title_lbl.get_style_context().add_class("page-title")
        header.pack_start(title_lbl, False, False, 0)
        if subtitle:
            sub_lbl = self.Gtk.Label(label=subtitle)
            sub_lbl.set_halign(self.Gtk.Align.START)
            sub_lbl.set_line_wrap(True)
            sub_lbl.get_style_context().add_class("muted")
            header.pack_start(sub_lbl, False, False, 0)
        col.pack_start(header, False, False, 0)

        self.stack.add_titled(outer, page_key, name)

        nav_row = self.Gtk.ListBoxRow()
        nav_box = self.Gtk.Box(spacing=10)
        nav_box.get_style_context().add_class("nav-row")
        nav_icon = self.Gtk.Image.new_from_icon_name(icon_name, self.Gtk.IconSize.MENU)
        nav_lbl = self.Gtk.Label(label=name)
        nav_lbl.set_halign(self.Gtk.Align.START)
        nav_box.pack_start(nav_icon, False, False, 0)
        nav_box.pack_start(nav_lbl, True, True, 0)
        nav_row.add(nav_box)
        self._nav_rows[page_key] = nav_row
        self.nav_list.add(nav_row)
        return col

    def show_page(self, key):
        self.stack.set_visible_child_name(key)
        row = self._nav_rows.get(key)
        if row is not None:
            self.nav_list.select_row(row)

    def _group(self, parent, title=None):
        if title:
            lbl = self.Gtk.Label(label=title)
            lbl.set_halign(self.Gtk.Align.START)
            lbl.get_style_context().add_class("section-title")
            parent.pack_start(lbl, False, False, 0)
        lb = self.Gtk.ListBox()
        lb.set_selection_mode(self.Gtk.SelectionMode.NONE)
        lb.get_style_context().add_class("settings-group")
        parent.pack_start(lb, False, False, 0)
        return lb

    def _row(self, group, title, subtitle=None, control=None):
        lb_row = self.Gtk.ListBoxRow()
        box = self.Gtk.Box(spacing=12)
        box.get_style_context().add_class("settings-row")
        text_box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=2)
        t_lbl = self.Gtk.Label(label=title)
        t_lbl.set_halign(self.Gtk.Align.START)
        text_box.pack_start(t_lbl, False, False, 0)
        if subtitle:
            s_lbl = self.Gtk.Label(label=subtitle)
            s_lbl.set_halign(self.Gtk.Align.START)
            s_lbl.set_line_wrap(True)
            s_lbl.get_style_context().add_class("muted")
            text_box.pack_start(s_lbl, False, False, 0)
        box.pack_start(text_box, True, True, 0)
        if control is not None:
            control.set_valign(self.Gtk.Align.CENTER)
            box.pack_end(control, False, False, 0)
        lb_row.add(box)
        group.add(lb_row)
        return box

    def _status_pill(self, text="Stopped", running=False):
        pill = self.Gtk.Label(label=f"● {text}")
        pill.set_valign(self.Gtk.Align.CENTER)
        ctx = pill.get_style_context()
        ctx.add_class("status-pill")
        ctx.add_class("status-running" if running else "status-stopped")
        return pill

    @staticmethod
    def _update_pill(pill, text, state="stopped"):
        if pill is None:
            return
        pill.set_text(f"● {text}")
        ctx = pill.get_style_context()
        ctx.remove_class("status-running")
        ctx.remove_class("status-stopped")
        ctx.remove_class("status-warn")
        ctx.add_class(f"status-{state}")

    @staticmethod
    def _style_toggle_action(btn, running):
        if btn is None:
            return
        ctx = btn.get_style_context()
        ctx.remove_class("suggested-action")
        ctx.remove_class("destructive-action")
        ctx.add_class("destructive-action" if running else "suggested-action")

    def _button(self, parent, label, callback, *args):
        button = self.Gtk.Button(label=label)
        button.connect("clicked", lambda *_: callback(*args))
        parent.pack_start(button, False, False, 0)
        return button

    def _bind_feature_control(self, key, widget):
        base_sensitive = bool(widget.get_sensitive())
        self._feature_controls.setdefault(key, []).append((widget, base_sensitive))
        feature = self.model.get_feature(key)
        widget.set_sensitive(base_sensitive and bool(feature["enabled"] and feature["available"]))
        return widget

    def _apply_feature_preferences(self):
        for key, widgets in self._feature_controls.items():
            feature = self.model.get_feature(key)
            active = bool(feature["enabled"] and feature["available"])
            for widget, base_sensitive in widgets:
                widget.set_sensitive(base_sensitive and active)

    def _card(self, parent, title, description):
        box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=7)
        box.get_style_context().add_class("panel")
        heading = self.Gtk.Label()
        heading.set_markup(f"<b>{title}</b>")
        heading.set_halign(self.Gtk.Align.START)
        body = self.Gtk.Label(label=description)
        body.set_line_wrap(True)
        body.set_halign(self.Gtk.Align.START)
        body.get_style_context().add_class("muted")
        box.pack_start(heading, False, False, 0)
        box.pack_start(body, False, False, 0)
        parent.pack_start(box, False, False, 0)
        return box

    def _on_feature_switch(self, widget, _pspec, key):
        self.set_feature_enabled(key, bool(widget.get_active()), widget)

    def set_feature_enabled(self, key, enabled, widget):
        try:
            self.model.set_enabled(key, enabled)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            current = self.model.get_feature(key)["enabled"]
            widget.set_active(current)
            self.notify(str(exc))
            return
        self.config = self.model.config
        if not enabled and key == "quick_panel" and self.panel_tray_process.running:
            self.panel_tray_process.stop()
            self._set_panel_tray_button(False)
        if not enabled and key == "snap_assist" and self.snap_watcher_process.running:
            self.snap_watcher_process.stop()
            self._set_snap_watcher_button(False)
        if not enabled and key == "focus_tools" and self.focus.active:
            self._cancel_focus_timer()
            if not self.focus.disable():
                self.notify("Focus Mode could not restore the previous notification setting.")
        if not enabled and key == "window_switcher":
            self.stop_swipeswitch()
        elif key in {"window_overview", "window_peek"} and self.swipeswitch_process.running:
            if not self.swipeswitch_process.reload():
                self.notify("SwipeSwitch could not reload the updated feature preferences.")
        self._apply_feature_preferences()
        self.notify("Feature preference saved.")

    def refresh_diagnostics(self):
        try:
            self.model.refresh_capabilities()
            self._apply_feature_preferences()
            if hasattr(self, "render_diagnostics"):
                self.render_diagnostics()
        except (OSError, ValueError) as exc:
            self.notify(f"Capability refresh failed: {exc}")
            return
        self.notify("Platform capability checks refreshed.")

    def _screen(self):
        """Return the active window monitor's usable work area when possible."""
        display = self.Gdk.Display.get_default()
        x = y = 0
        wnck_screen = self.Wnck.Screen.get_default()
        active = wnck_screen.get_active_window() if wnck_screen else None
        if active is not None:
            wx, wy, ww, wh = active.get_geometry()
            x, y = wx + max(0, ww // 2), wy + max(0, wh // 2)
        monitor = display.get_monitor_at_point(x, y) if display else None
        if monitor:
            rect = (
                monitor.get_workarea()
                if hasattr(monitor, "get_workarea")
                else monitor.get_geometry()
            )
            return rect.x, rect.y, rect.width, rect.height
        screen = self.Gdk.Screen.get_default()
        if screen is None:
            return 0, 0, 0, 0
        if screen.get_n_monitors() > 0:
            rect = screen.get_monitor_workarea(0)
            return rect.x, rect.y, rect.width, rect.height
        return 0, 0, screen.get_width(), screen.get_height()

    def snap_active(self, preset):
        target_combo = getattr(self, "snap_target_combo", None)
        target_xids = getattr(self, "_snap_target_xids", [])
        if target_combo is not None:
            idx = target_combo.get_active()
            if 0 <= idx < len(target_xids) and target_xids[idx] is not None:
                xid_hex, title = target_xids[idx]
                self.snap_target_window(xid_hex, preset, title)
                return
        x, y, w, h = self._screen()
        ok = self.snap.snap_active(preset, w, h, x, y)
        if ok:
            self._render_snap_suggestions(preset, x, y, w, h)
            self.notify(f"Snapped active window ({preset}).")
        else:
            self.notify(
                "Snap failed. Check that wmctrl is installed and an active X11 window exists."
            )

    def snap_target_window(self, window_id, preset, label=None, *, show_overlay=True):
        x, y, w, h = self._screen()
        ok = self.snap.snap_window(window_id, preset, w, h, x, y)
        if ok:
            self.snap.window_service.activate(window_id)
            self._render_snap_suggestions(preset, x, y, w, h, exclude_window_id=window_id)
            target = label or window_id
            self.notify(f"Snapped {target} ({preset}).")
            if show_overlay:
                self._show_snap_assist_overlay(preset, (x, y, w, h), exclude_xid=int(window_id, 16))
        else:
            self.notify("Could not snap that window; check wmctrl and window state.")

    def _show_snap_assist_overlay(self, preset, work_area, exclude_xid=None):
        candidates = [
            win
            for win in self._window_objects()
            if exclude_xid is None or int(win.get_xid()) != exclude_xid
        ]
        if not candidates:
            return
        if not hasattr(self, "snap_overlay"):
            def _on_pick(xid, target_preset, wa):
                self.snap.snap_window(hex(xid), target_preset, wa[2], wa[3], wa[0], wa[1])
                screen = self.Wnck.Screen.get_default()
                if screen is not None:
                    screen.force_update()
                    live = next(
                        (w for w in (screen.get_windows() or []) if int(w.get_xid()) == xid),
                        None,
                    )
                    if live is not None:
                        activate_window(live, self.Gdk)

            self.snap_overlay = SnapAssistOverlay(
                self.Gtk,
                self.Gdk,
                self.swipeswitch_config,
                _on_pick,
                thumbnails_enabled=bool(self.swipeswitch_config.thumbnails),
            )
        self.snap_overlay.show(preset, candidates, work_area)

    def _kali_ux_cli_prefix(self) -> str:
        installed = shutil.which("kali-ux")
        if installed:
            return installed
        src_root = str(Path(__file__).resolve().parents[2])
        return f"env PYTHONPATH={src_root} {sys.executable} -m kali_ux"

    def _bind_xfce_shortcuts(self, bindings: dict[str, str], label: str) -> None:
        prefix = self._kali_ux_cli_prefix()
        resolved = {accel: f"{prefix} {subcmd}".strip() for accel, subcmd in bindings.items()}
        existing = self.controller.shortcuts.xfce_bindings()
        conflicts = [
            f"{accel} ({existing[prop]})"
            for accel, cmd in resolved.items()
            for prop in existing
            if prop.lower().endswith(f"/{accel.lower()}") and "kali_ux" not in existing[prop] and "kali-ux" not in existing[prop]
        ]
        if conflicts:
            self.notify(
                "Skipped binding because XFCE already uses: "
                + ", ".join(conflicts)
                + ". Remove those in XFCE Keyboard Settings first."
            )
            return
        from kali_ux.platform.commands import run_command

        applied = 0
        for accel, cmd in resolved.items():
            res = run_command(
                [
                    "xfconf-query",
                    "-c",
                    "xfce4-keyboard-shortcuts",
                    "-p",
                    f"/commands/custom/{accel}",
                    "-n",
                    "-t",
                    "string",
                    "-s",
                    cmd,
                ]
            )
            if res.available and res.returncode == 0:
                applied += 1
        self.notify(
            f"Bound {applied} shortcut(s) for {label}."
            if applied
            else "Could not bind shortcuts; check xfconf-query."
        )

    def bind_snap_shortcuts(self):
        from kali_ux.platform.commands import run_command

        applied = 0
        xfwm_bindings = {
            "<Super>Left": "tile_left_key",
            "<Super>Right": "tile_right_key",
            "<Super>Up": "tile_up_key",
            "<Super>Down": "tile_down_key",
        }
        for combo, action in xfwm_bindings.items():
            res = run_command(
                [
                    "xfconf-query",
                    "-c",
                    "xfce4-keyboard-shortcuts",
                    "-p",
                    f"/xfwm4/custom/{combo}",
                    "-n",
                    "-t",
                    "string",
                    "-s",
                    action,
                ]
            )
            if res.available and res.returncode == 0:
                applied += 1
        exe = shutil.which("kali-ux") or f"{sys.executable} -m kali_ux"
        res = run_command(
            [
                "xfconf-query",
                "-c",
                "xfce4-keyboard-shortcuts",
                "-p",
                "/commands/custom/<Super>z",
                "-n",
                "-t",
                "string",
                "-s",
                f"{exe} snap",
            ]
        )
        if res.available and res.returncode == 0:
            applied += 1
        self.notify(
            f"Bound {applied} shortcut(s) for Snap Assist (native xfwm4 tiling + Super+Z)."
            if applied
            else "Could not bind shortcuts; check xfconf-query."
        )

    def bind_quick_panel_shortcut(self):
        self._bind_xfce_shortcuts({"<Super>a": "panel"}, "Quick Panel")

    def _render_snap_suggestions(self, preset, x, y, w, h, exclude_window_id=None):
        box = getattr(self, "snap_suggestions", None)
        if box is None:
            return
        for child in box.get_children():
            box.remove(child)
        active_id = exclude_window_id or self.snap.window_service.active_window_id()
        targets, candidates = self.snap.suggest_complementary(
            preset, exclude_window_id=active_id, limit=4
        )
        if not targets or not candidates:
            box.hide()
            return
        primary_target = targets[0]
        header = self.Gtk.Label(
            label=f"Fill remaining space ({primary_target.replace('-', ' ').title()}):"
        )
        header.set_halign(self.Gtk.Align.START)
        header.get_style_context().add_class("muted")
        box.pack_start(header, False, False, 0)
        row = self.Gtk.Box(spacing=8)
        for win in candidates:
            app_name = win.wm_class.split(".")[0] if win.wm_class else win.window_id
            btn = self.Gtk.Button(label=f"{app_name} → {primary_target.replace('-', ' ').title()}")
            btn.connect(
                "clicked",
                lambda _b, wid=win.window_id, tp=primary_target, nm=app_name: (
                    self.snap_target_window(wid, tp, nm, show_overlay=False)
                ),
            )
            row.pack_start(btn, False, False, 0)
        box.pack_start(row, False, False, 0)
        box.show_all()

    def _window_objects(self):
        screen = self.Wnck.Screen.get_default()
        if not screen:
            return []
        screen.force_update()
        return [
            w
            for w in screen.get_windows()
            if not w.is_skip_tasklist()
            and w.get_window_type() in (self.Wnck.WindowType.NORMAL, self.Wnck.WindowType.DIALOG)
        ]

    def refresh_windows(self):
        for child in self.window_list.get_children():
            self.window_list.remove(child)
        windows = self._window_objects()
        target_combo = getattr(self, "snap_target_combo", None)
        self._snap_target_xids = []
        if target_combo is not None:
            target_combo.remove_all()
        own_title = self.window.get_title() if hasattr(self, "window") else ""
        for win in windows:
            name = win.get_name() or "Untitled"
            xid_hex = hex(int(win.get_xid()))
            if target_combo is not None and name != own_title:
                target_combo.append_text(f"{name[:48]} ({xid_hex})")
                self._snap_target_xids.append((xid_hex, name))
            row = self.Gtk.ListBoxRow()
            box = self.Gtk.Box(spacing=10)
            box.set_border_width(6)
            label = self.Gtk.Label(label=win.get_name() or "Untitled")
            label.set_halign(self.Gtk.Align.START)
            activate = self.Gtk.Button(label="Activate")
            activate.connect(
                "clicked",
                lambda _b, w=win: (self._activate_live_window(w), self.window.present()),
            )
            xid_hex = hex(int(win.get_xid()))
            snap_left = self.Gtk.Button(label="Left")
            snap_left.connect(
                "clicked",
                lambda _b, wid=xid_hex, nm=win.get_name() or "Window": (
                    self.snap_target_window(wid, "left", nm)
                ),
            )
            snap_right = self.Gtk.Button(label="Right")
            snap_right.connect(
                "clicked",
                lambda _b, wid=xid_hex, nm=win.get_name() or "Window": (
                    self.snap_target_window(wid, "right", nm)
                ),
            )
            self._bind_feature_control("snap_assist", snap_left)
            self._bind_feature_control("snap_assist", snap_right)
            box.pack_start(label, True, True, 0)
            box.pack_end(activate, False, False, 0)
            box.pack_end(snap_right, False, False, 0)
            box.pack_end(snap_left, False, False, 0)
            row.add(box)
            self.window_list.add(row)
        self.window_list.show_all()
        if target_combo is not None:
            if not self._snap_target_xids:
                target_combo.append_text("Active window")
                self._snap_target_xids.append(None)
            target_combo.set_active(0)

    def _activate_live_xid(self, xid):
        screen = self.Wnck.Screen.get_default()
        if screen is None:
            return False
        screen.force_update()
        live = next(
            (window for window in (screen.get_windows() or []) if int(window.get_xid()) == int(xid)),
            None,
        )
        if live is None:
            self.notify("That window has already closed.")
            return False
        return activate_window(live, self.Gdk)

    def _activate_live_window(self, selected):
        return self._activate_live_xid(int(selected.get_xid()))

    def show_task_view(self):
        try:
            if not hasattr(self, "window_peek"):
                self.window_peek = WindowPeek()
            swipeswitch_config = load_swipeswitch_config()
            peek_feature = self.model.get_feature("window_peek")
            swipeswitch_config.thumbnails = (
                swipeswitch_config.thumbnails
                and peek_feature["enabled"]
                and peek_feature["available"]
            )
            if not hasattr(self, "task_view"):
                self.task_view = TaskView(
                    swipeswitch_config,
                    self._activate_live_xid,
                )
            else:
                self.task_view.update_config(swipeswitch_config)
            self.task_view.show(self._window_objects())
        except Exception as exc:
            self.notify(f"Task View unavailable: {exc}")

    def show_gesture_conflicts(self):
        from kali_ux.features.gesture_control.conflicts import (
            format_conflict_report,
            inspect_gesture_providers,
        )

        self._dialog(
            "Gesture service conflicts", format_conflict_report(inspect_gesture_providers())
        )

    def _on_destroy(self, *_args):
        self._cancel_focus_timer()
        self._stop_swipeswitch_on_exit()
        if self.snap_watcher_process.owns_process and not is_snap_autostart_enabled():
            self.snap_watcher_process.stop()
        qp = getattr(self, "_quick_panel_popup", None)
        if qp is not None:
            try:
                qp.window.destroy()
            except Exception:
                pass
            self._quick_panel_popup = None
        self.Gtk.main_quit()

    def _cancel_focus_timer(self):
        if self._focus_timer_id is not None:
            self.GLib.source_remove(self._focus_timer_id)
            self._focus_timer_id = None
        if getattr(self, "_focus_countdown_id", None) is not None:
            self.GLib.source_remove(self._focus_countdown_id)
            self._focus_countdown_id = None
        self._focus_end_monotonic = None
        self._update_focus_status_label()

    def _update_focus_status_label(self):
        label = getattr(self, "focus_status_label", None)
        if label is None:
            return
        if not self.focus.active:
            self._update_pill(label, "Notifications active", "stopped")
            return
        if self._focus_end_monotonic is not None:
            remaining = max(0, int(self._focus_end_monotonic - time.monotonic()))
            mins, secs = divmod(remaining, 60)
            self._update_pill(label, f"Do Not Disturb ({mins:02d}:{secs:02d})", "running")
        else:
            self._update_pill(label, "Do Not Disturb active", "running")

    def _tick_focus_countdown(self):
        if not self.focus.active or self._focus_end_monotonic is None:
            self._focus_countdown_id = None
            self._update_focus_status_label()
            return self.GLib.SOURCE_REMOVE
        self._update_focus_status_label()
        return True

    def start_focus_session(self):
        self._cancel_focus_timer()
        if self.focus.active and not self.focus.disable():
            self.notify(
                "Could not restore the previous notification setting before restarting focus mode."
            )
            return
        minutes = self.focus_duration.get_value_as_int()
        if not self.focus.enable(duration_minutes=minutes):
            self.notify(
                "Could not enable focus mode; XFCE notification settings may be unavailable."
            )
            return
        spawn_focus_timer(minutes, self.focus.session_id)
        self._focus_end_monotonic = time.monotonic() + minutes * 60
        self._focus_timer_id = self.GLib.timeout_add_seconds(
            minutes * 60, self._finish_focus_session
        )
        self._focus_countdown_id = self.GLib.timeout_add_seconds(
            1, self._tick_focus_countdown
        )
        self._update_focus_status_label()
        self.notify(f"Focus mode enabled for {minutes} minutes.")

    def _finish_focus_session(self):
        self._focus_timer_id = None
        if getattr(self, "_focus_countdown_id", None) is not None:
            self.GLib.source_remove(self._focus_countdown_id)
            self._focus_countdown_id = None
        self._focus_end_monotonic = None
        restored = self.focus.disable()
        self._update_focus_status_label()
        if self.window.get_visible():
            self.notify(
                "Focus session complete. Notifications restored."
                if restored
                else (
                    "Focus session ended, but XFCE could not restore the previous "
                    "notification setting."
                )
            )
        return self.GLib.SOURCE_REMOVE

    def disable_focus(self):
        self._cancel_focus_timer()
        self.notify(
            "Previous notification setting restored."
            if self.focus.disable()
            else "No saved focus-mode state to restore."
        )

    def open_quick_panel(self):
        from kali_ux.features.quick_panel.popup import QuickPanelPopup

        prev = getattr(self, "_quick_panel_popup", None)
        if prev is not None:
            try:
                prev.window.destroy()
            except Exception:
                pass
            self._quick_panel_popup = None

        def _cleanup():
            p = getattr(self, "_quick_panel_popup", None)
            if p is not None:
                self._quick_panel_popup = None
                try:
                    p.window.destroy()
                except Exception:
                    pass

        popup = QuickPanelPopup(
            self.Gtk,
            self.Gdk,
            self.swipeswitch_config,
            service=self.quick_panel,
            focus=self.focus,
            on_close=_cleanup,
            on_focus_toggle=lambda on: self.start_focus_session() if on else self.disable_focus(),
        )
        self._quick_panel_popup = popup
        popup.show()

    def refresh_quick_status(self):
        label = getattr(self, "quick_status_label", None)
        if label is None:
            return
        st = self.quick_panel.status()
        parts = []
        if st.volume_percent is not None:
            parts.append(f"Vol: {st.volume_percent}%{' (muted)' if st.muted else ''}")
        if st.wifi_enabled is not None:
            parts.append(f"Wi-Fi: {'On' if st.wifi_enabled else 'Off'}")
        if st.brightness_percent is not None:
            parts.append(f"Brightness: {st.brightness_percent}%")
        label.set_text(" · ".join(parts) if parts else "Inline status unavailable")

    def open_config_folder(self):
        try:
            CONFIG_HOME.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.notify(f"Could not create the configuration folder: {exc}")
            return
        result = start_command(["xdg-open", str(CONFIG_HOME)])
        if not result.started:
            self.notify(
                "Could not open the configuration folder; check that xdg-open is installed."
            )

    def start_swipeswitch(self):
        started, message = self.swipeswitch_process.start()
        if not started:
            self.notify(message)
            return
        self._swipeswitch_stop_requested = False
        self._swipeswitch_stop_deadline = None
        self._set_swipeswitch_button(True)
        if self._swipeswitch_poll_id is None:
            self._swipeswitch_poll_id = self.GLib.timeout_add(300, self._poll_swipeswitch)
        self.notify(message)

    def toggle_swipeswitch(self):
        if self.swipeswitch_process.running:
            self.stop_swipeswitch()
        else:
            self.start_swipeswitch()

    def stop_swipeswitch(self):
        process = self.swipeswitch_process
        if not process.running:
            process.collect_exit_code()
            self._set_swipeswitch_button(False)
            return
        if self._swipeswitch_stop_deadline is None:
            self._swipeswitch_stop_requested = True
            self._swipeswitch_stop_deadline = time.monotonic() + 2.0
            process.terminate()
            self.notify("Stopping SwipeSwitch…")
        if self._swipeswitch_poll_id is None:
            self._swipeswitch_poll_id = self.GLib.timeout_add(200, self._poll_swipeswitch)

    def available_touchpad_devices(self):
        devices = ["auto"]
        try:
            detected = detect_touchpad("auto")
            if detected and detected not in devices:
                devices.append(detected)
        except Exception:
            pass
        return devices

    def _mark_swipeswitch_dirty(self, dirty: bool):
        label = getattr(self, "ss_dirty_label", None)
        if label is not None:
            label.set_text("Unsaved changes" if dirty else "")

    def restart_swipeswitch(self):
        if self.swipeswitch_process.running:
            self.swipeswitch_process.shutdown(timeout=1.5)
            self._set_swipeswitch_button(False)
        self.start_swipeswitch()

    def reset_swipeswitch_settings(self):
        defaults = SwipeSwitchConfig(config_path=self.swipeswitch_config.config_path)
        self.swipeswitch_config = defaults
        self.ss_invert.set_active(defaults.invert_direction)
        self.ss_workspace.set_active(defaults.current_workspace_only)
        self.ss_wrap.set_active(defaults.workspace_wrap)
        self.ss_thumbnails.set_active(defaults.thumbnails)
        self.ss_unaccel.set_active(defaults.use_unaccelerated)
        self.ss_step.set_value(defaults.step_px)
        self.ss_threshold.set_value(defaults.show_threshold_px)
        self.ss_flick.set_value(defaults.flick_min_px)
        self.ss_timeout.set_value(defaults.gesture_timeout)
        self.ss_thumb_budget.set_value(defaults.thumb_budget_ms)
        self.ss_order.set_active(0 if defaults.order == "mru" else 1)
        self.ss_theme.set_active(["auto", "dark", "light"].index(defaults.theme))
        self.ss_monitor.set_active(0 if defaults.monitor == "primary" else 1)
        self.ss_device.set_active(0)
        self._mark_swipeswitch_dirty(True)
        self.notify("SwipeSwitch settings reset to defaults. Click Save & reload to apply.")

    def save_swipeswitch_settings(self):
        cfg = self.swipeswitch_config
        device = self.ss_device.get_active_text()
        if device:
            cfg.touchpad_device = device
        cfg.invert_direction = bool(self.ss_invert.get_active())
        cfg.current_workspace_only = bool(self.ss_workspace.get_active())
        cfg.workspace_wrap = bool(self.ss_wrap.get_active())
        cfg.thumbnails = bool(self.ss_thumbnails.get_active())
        cfg.use_unaccelerated = bool(self.ss_unaccel.get_active())
        cfg.step_px = int(self.ss_step.get_value_as_int())
        cfg.show_threshold_px = int(self.ss_threshold.get_value_as_int())
        cfg.flick_min_px = int(self.ss_flick.get_value_as_int())
        cfg.gesture_timeout = float(self.ss_timeout.get_value())
        cfg.thumb_budget_ms = int(self.ss_thumb_budget.get_value_as_int())
        order = self.ss_order.get_active_text()
        if order in {"mru", "fixed"}:
            cfg.order = order
        theme = self.ss_theme.get_active_text()
        if theme in {"auto", "dark", "light"}:
            cfg.theme = theme
        monitor = self.ss_monitor.get_active_text()
        if monitor in {"primary", "pointer"}:
            cfg.monitor = monitor
        try:
            save_swipeswitch_config(cfg)
        except (OSError, ValueError) as exc:
            self.notify(f"Could not save SwipeSwitch config: {exc}")
            return
        self._mark_swipeswitch_dirty(False)
        if self.swipeswitch_process.running and self.swipeswitch_process.reload():
            self.notify("SwipeSwitch settings saved and reloaded live.")
        else:
            self.notify("SwipeSwitch settings saved.")

    def check_swipeswitch_environment(self):
        caps = self.model.refresh_capabilities()
        checks = {
            "x11": bool(caps.get("x11")),
            "gtk3": bool(caps.get("gtk3")),
            "libwnck": bool(caps.get("libwnck")),
            "libinput": bool(caps.get("libinput")),
            "input_access": bool(caps.get("input_access")),
        }
        missing = [k for k, ok in checks.items() if not ok]
        if not missing:
            self.notify("Touchpad & X11/GTK3 environment checks passed.")
        else:
            self.notify(
                "Missing SwipeSwitch requirements: "
                + ", ".join(missing)
                + ". See Diagnostics for remediation."
            )

    def show_swipeswitch_log(self):
        log_path = self.swipeswitch_process.log_path
        if not log_path.exists():
            self.notify("No SwipeSwitch log file yet. Start SwipeSwitch first.")
            return
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            tail = "\n".join(lines[-120:]) or "(Log is empty)"
        except OSError as exc:
            self.notify(f"Could not read SwipeSwitch log: {exc}")
            return
        self._dialog("SwipeSwitch log (latest)", tail)

    def _poll_swipeswitch(self):
        process = self.swipeswitch_process
        if not process.has_process:
            self._swipeswitch_poll_id = None
            return self.GLib.SOURCE_REMOVE
        returncode = process.collect_exit_code()
        if returncode is None and process.has_process:
            if process.running:
                if (
                    self._swipeswitch_stop_deadline is not None
                    and time.monotonic() >= self._swipeswitch_stop_deadline
                ):
                    process.kill()
                    self._swipeswitch_stop_deadline = time.monotonic() + 1.0
                return True
            returncode = process.collect_exit_code()
            if returncode is None and process.has_process:
                return True
        self._swipeswitch_stop_deadline = None
        self._set_swipeswitch_button(False)
        self._swipeswitch_poll_id = None
        if self._swipeswitch_stop_requested:
            self.notify("SwipeSwitch stopped.")
        elif returncode != 0:
            self.notify(f"SwipeSwitch exited with status {returncode}. Review the SwipeSwitch log.")
        self._swipeswitch_stop_requested = False
        return self.GLib.SOURCE_REMOVE

    def _set_swipeswitch_button(self, running):
        if self.swipeswitch_button is not None:
            self.swipeswitch_button.set_label(
                "Stop SwipeSwitch" if running else "Start SwipeSwitch"
            )
            self._style_toggle_action(self.swipeswitch_button, running)
        self._update_pill(
            getattr(self, "swipeswitch_status_label", None),
            "Running" if running else "Stopped",
            "running" if running else "stopped",
        )

    def toggle_swipeswitch_autostart(self, widget=None):
        desired = (
            bool(widget.get_active())
            if widget is not None
            else not is_autostart_enabled()
        )
        try:
            enabled = set_autostart_enabled(desired)
        except OSError as exc:
            if widget is not None:
                widget.set_active(is_autostart_enabled())
            self.notify(f"Could not update SwipeSwitch startup setting: {exc}")
            return
        if enabled:
            self.notify("SwipeSwitch will start automatically when you log in.")
        else:
            self.notify("SwipeSwitch startup launch disabled.")

    def toggle_panel_tray(self):
        if self.panel_tray_process.running:
            self.panel_tray_process.stop()
            self._set_panel_tray_button(False)
            self.notify("Quick Panel icon removed from the Kali panel tray.")
        else:
            _ok, msg = self.panel_tray_process.start()
            self._set_panel_tray_button(self.panel_tray_process.running)
            self.notify(msg)

    def toggle_panel_tray_autostart(self, widget=None):
        desired = (
            bool(widget.get_active())
            if widget is not None
            else not is_panel_tray_autostart_enabled()
        )
        try:
            enabled = set_panel_tray_autostart_enabled(desired)
        except OSError as exc:
            if widget is not None:
                widget.set_active(is_panel_tray_autostart_enabled())
            self.notify(f"Could not update Quick Panel startup setting: {exc}")
            return
        self.notify(
            "Quick Panel icon will appear on your Kali panel when you log in."
            if enabled
            else "Quick Panel login tray icon disabled."
        )

    def _set_panel_tray_button(self, running):
        if getattr(self, "panel_tray_button", None) is not None:
            self.panel_tray_button.set_label(
                "Hide Panel Icon" if running else "Show Panel Icon"
            )
            self._style_toggle_action(self.panel_tray_button, running)
        self._update_pill(
            getattr(self, "panel_tray_status_label", None),
            "Active in Kali panel" if running else "Stopped",
            "running" if running else "stopped",
        )

    def toggle_snap_watcher(self):
        if self.snap_watcher_process.running:
            self.snap_watcher_process.stop()
            self._set_snap_watcher_button(False)
            self.notify("Snap Assist edge watcher stopped.")
        else:
            ok, msg = self.snap_watcher_process.start()
            self._set_snap_watcher_button(self.snap_watcher_process.running)
            self.notify(msg if ok else msg)

    def toggle_snap_autostart(self, widget=None):
        desired = (
            bool(widget.get_active())
            if widget is not None
            else not is_snap_autostart_enabled()
        )
        try:
            enabled = set_snap_autostart_enabled(desired)
        except OSError as exc:
            if widget is not None:
                widget.set_active(is_snap_autostart_enabled())
            self.notify(f"Could not update Snap Assist startup setting: {exc}")
            return
        self.notify(
            "Snap Assist edge watcher will start automatically when you log in."
            if enabled
            else "Snap Assist startup launch disabled."
        )

    def _set_snap_watcher_button(self, running):
        if getattr(self, "snap_watcher_button", None) is not None:
            self.snap_watcher_button.set_label(
                "Stop Edge Watcher" if running else "Start Edge Watcher"
            )
            self._style_toggle_action(self.snap_watcher_button, running)
        self._update_pill(
            getattr(self, "snap_watcher_status_label", None),
            "Running" if running else "Stopped",
            "running" if running else "stopped",
        )

    def _stop_swipeswitch_on_exit(self):
        if self._swipeswitch_poll_id is not None:
            self.GLib.source_remove(self._swipeswitch_poll_id)
            self._swipeswitch_poll_id = None
        if not self.swipeswitch_process.owns_process or is_autostart_enabled():
            return
        self.swipeswitch_process.shutdown(timeout=1.5)
        self._set_swipeswitch_button(False)

    def show_diagnostics(self, *_):
        try:
            report = build_report()
        except (OSError, ValueError) as exc:
            self.notify(f"Diagnostics unavailable: {exc}")
            return
        self._dialog("System diagnostics", json.dumps(report, indent=2))

    def show_status(self):
        self.show_diagnostics()

    def _dialog(self, title, content):
        dialog = self.Gtk.Dialog(
            title=title, transient_for=self.window, flags=self.Gtk.DialogFlags.MODAL
        )
        dialog.add_button("Close", self.Gtk.ResponseType.CLOSE)
        view = self.Gtk.TextView()
        view.set_editable(False)
        view.set_monospace(True)
        view.get_buffer().set_text(content)
        scroll = self.Gtk.ScrolledWindow()
        scroll.set_size_request(760, 480)
        scroll.add(view)
        dialog.get_content_area().pack_start(scroll, True, True, 8)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def copy_diagnostics(self):
        try:
            report = build_report()
            cb = self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD)
            cb.set_text(json.dumps(report, indent=2), -1)
            self.notify("Diagnostics report copied to clipboard.")
        except Exception as exc:
            self.notify(f"Could not copy diagnostics: {exc}")

    def notify(self, message, *, message_type=None):
        if getattr(self, "info_bar", None) is not None and getattr(self, "info_label", None) is not None:
            if getattr(self, "_notify_timer_id", None) is not None:
                self.GLib.source_remove(self._notify_timer_id)
                self._notify_timer_id = None
            self.info_bar.set_message_type(message_type or self.Gtk.MessageType.INFO)
            self.info_label.set_text(str(message))
            self.info_bar.show()
            self._notify_timer_id = self.GLib.timeout_add_seconds(
                4, lambda: (self.info_bar.hide(), setattr(self, "_notify_timer_id", None), False)[2]
            )
            return
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=message_type or self.Gtk.MessageType.INFO,
            buttons=self.Gtk.ButtonsType.OK,
            text=message,
        )
        dialog.run()
        dialog.destroy()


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
