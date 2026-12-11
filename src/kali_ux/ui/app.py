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
from datetime import datetime
from pathlib import Path

from kali_ux.control_center.controller import ControlCenterController
from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.lifecycle import ProcessLifecycleHandler
from kali_ux.core.paths import CONFIG_HOME
from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.diagnostics.report import build_report
from kali_ux.features.clipboard_history.service import ClipboardHistory
from kali_ux.features.focus_tools.service import FocusLifecycleHandler, FocusMode
from kali_ux.features.launcher.service import ApplicationLauncher
from kali_ux.features.layout_memory.service import LayoutMemory
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.features.snap_assist.overlay import SnapAssistOverlay
from kali_ux.features.snap_assist.service import SnapService
from kali_ux.features.window_peek.service import WindowPeek
from kali_ux.features.window_switcher.engine.activator import activate_window
from kali_ux.features.window_switcher.autostart import (
    is_autostart_enabled,
    set_autostart_enabled,
)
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
from kali_ux.ui.pages.applications import launcher as build_launcher_page
from kali_ux.ui.pages.clipboard import clipboard as build_clipboard_page
from kali_ux.ui.pages.features import features as build_features_page
from kali_ux.ui.pages.home import home as build_home_page
from kali_ux.ui.pages.productivity import productivity as build_productivity_page
from kali_ux.ui.pages.settings import (
    about as build_about_page,
)
from kali_ux.ui.pages.settings import (
    appearance as build_appearance_page,
)
from kali_ux.ui.pages.settings import (
    diagnostics_page as build_diagnostics_page,
)
from kali_ux.ui.pages.settings import (
    gestures as build_gestures_page,
)
from kali_ux.ui.pages.settings import (
    privacy as build_privacy_page,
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
        clipboard_config = self.config.get("clipboard", {})
        self.clipboard = ClipboardHistory(
            max_items=clipboard_config.get("max_items", 50),
            max_item_bytes=clipboard_config.get("max_item_bytes", 65536),
        )
        self.focus = FocusMode()
        self.controller.recover_unclean_focus(self.focus)
        self.model.register_lifecycle_handler(
            "focus_tools",
            FocusLifecycleHandler(self.focus, owner_name="control_center"),
        )
        self._focus_timer_id = None
        self._focus_countdown_id = None
        self._focus_end_monotonic = None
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
        self.layouts = LayoutMemory()
        self.launcher = ApplicationLauncher()
        self.snap = SnapService()
        self.quick_panel = QuickPanelService()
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
        self.window.set_default_size(1000, 720)
        self.window.set_size_request(680, 480)
        self.window.set_border_width(18)
        self.window.connect("destroy", self._on_destroy)
        self._install_accelerators()
        self.tokens = self._detect_design_tokens()
        self._style()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.window.add(root)
        self.info_bar = Gtk.InfoBar()
        self.info_bar.set_message_type(Gtk.MessageType.INFO)
        self.info_bar.set_show_close_button(True)
        self.info_label = Gtk.Label(label="")
        self.info_label.set_line_wrap(True)
        self.info_label.set_halign(Gtk.Align.START)
        self.info_bar.get_content_area().pack_start(self.info_label, True, True, 0)
        self.info_bar.connect("response", lambda bar, *_: bar.hide())
        self.info_bar.set_no_show_all(True)
        root.pack_start(self.info_bar, False, False, 0)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        title = Gtk.Label()
        title.set_markup(
            '<span size="xx-large" weight="bold">Kali UX</span>  '
            '<span alpha="65%">Desktop Control Center</span>'
        )
        title.set_halign(Gtk.Align.START)
        header.pack_start(title, True, True, 0)
        status = Gtk.Button(label="System status")
        status.connect("clicked", self.show_diagnostics)
        header.pack_end(status, False, False, 0)
        quick_btn = Gtk.Button(label="Quick Panel")
        quick_btn.connect("clicked", lambda *_: self.open_quick_panel())
        self._bind_feature_control("quick_panel", quick_btn)
        header.pack_end(quick_btn, False, False, 0)
        root.pack_start(header, False, False, 0)
        subtitle = Gtk.Label(
            label="A unified set of thoughtful desktop interactions for XFCE on X11."
        )
        subtitle.set_halign(Gtk.Align.START)
        subtitle.get_style_context().add_class("muted")
        root.pack_start(subtitle, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        root.pack_start(content, True, True, 0)
        self.stack = Gtk.Stack()
        if self.tokens.reduced_motion:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.stack.set_transition_duration(0)
        else:
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self.stack.set_transition_duration(self.tokens.effective_transition_ms)
        self.sidebar = Gtk.StackSidebar()
        self.sidebar.set_stack(self.stack)
        self.sidebar.set_size_request(190, -1)
        self.sidebar.get_style_context().add_class("navigation-sidebar")
        content.pack_start(self.sidebar, False, False, 0)
        stack_scroll = Gtk.ScrolledWindow()
        stack_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        stack_scroll.add(self.stack)
        content.pack_start(stack_scroll, True, True, 0)

        build_home_page(self)
        build_features_page(self)
        build_windows_page(self)
        build_clipboard_page(self)
        build_launcher_page(self)
        build_productivity_page(self)
        build_appearance_page(self)
        build_gestures_page(self)
        build_privacy_page(self)
        build_diagnostics_page(self)
        build_about_page(self)
        self._apply_feature_preferences()
        self._set_swipeswitch_button(self.swipeswitch_process.running)
        footer = Gtk.Label(
            label=(
                "Prototype · X11 / XFCE · Window manager remains xfwm4 · "
                "No background listeners started automatically"
            )
        )
        footer.get_style_context().add_class("muted")
        footer.set_halign(Gtk.Align.START)
        root.pack_start(footer, False, False, 0)
        self.window.show_all()
        self.clipboard_backend = self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD)
        self.clipboard_backend.connect("owner-change", self._clipboard_changed)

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
            .navigation-sidebar {
                background-color: shade(@theme_bg_color, 0.96);
                border: 1px solid alpha(@theme_fg_color, 0.12);
                border-radius: 10px;
                padding: 8px;
            }
            .navigation-sidebar list { background-color: transparent; }
            .navigation-sidebar row { border-radius: 7px; padding: 5px; }
            button { padding: 8px 12px; border-radius: 8px; }
            entry, textview, treeview {
                background-color: @theme_base_color;
                color: @theme_text_color;
            }
            .panel {
                background-color: @theme_base_color;
                color: @theme_text_color;
                border: 1px solid alpha(@theme_fg_color, 0.14);
                border-radius: 12px;
                padding: 16px;
            }
            .muted { color: alpha(@theme_fg_color, 0.72); }
            .metric { font-size: 24px; font-weight: bold; }
        """)
        self.Gtk.StyleContext.add_provider_for_screen(
            self.Gdk.Screen.get_default(), css, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _page(self, name, key=None):
        page = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=12)
        page.set_border_width(16)
        page.set_homogeneous(False)
        self.stack.add_titled(page, key or name.lower().replace(" ", "-"), name)
        return page

    def show_page(self, key):
        self.stack.set_visible_child_name(key)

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

    def render_features(self):
        if not hasattr(self, "feature_rows"):
            return
        for child in self.feature_rows.get_children():
            self.feature_rows.remove(child)
        feature_pages = {
            "window_switcher": "gestures",
            "window_overview": "windows",
            "snap_assist": "windows",
            "window_peek": "windows",
            "clipboard_history": "clipboard",
            "launcher": "applications",
            "quick_panel": "productivity",
            "focus_tools": "productivity",
            "layout_memory": "productivity",
        }
        status_labels = {
            "running": "Active",
            "enabled": "Ready",
            "available": "Off",
            "unavailable": "Needs setup",
            "enabled · unavailable": "Needs setup",
            "unhealthy": "Needs attention",
            "running · unhealthy": "Needs attention",
            "planned": "Planned",
        }
        for feature in self.model.rows():
            card = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=12)
            card.get_style_context().add_class("panel")
            details = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=4)
            title = self.Gtk.Label(label=feature["title"])
            title.set_halign(self.Gtk.Align.START)
            title.set_markup(f"<b>{feature['title']}</b>")
            description = self.Gtk.Label(label=feature["description"])
            description.set_line_wrap(True)
            description.set_halign(self.Gtk.Align.START)
            description.get_style_context().add_class("muted")
            friendly = status_labels.get(feature["state"], feature["state"])
            status_text = f"Status: {friendly}"
            if feature["missing_requirements"]:
                status_text += " · Missing: " + ", ".join(feature["missing_requirements"])
            status = self.Gtk.Label(label=status_text)
            status.set_halign(self.Gtk.Align.START)
            status.get_style_context().add_class("muted")
            details.pack_start(title, False, False, 0)
            details.pack_start(description, False, False, 0)
            details.pack_start(status, False, False, 0)
            toggle = self.Gtk.Switch()
            toggle.set_active(feature["enabled"])
            toggle.set_sensitive(feature["can_enable"])
            toggle.set_valign(self.Gtk.Align.CENTER)
            toggle.connect(
                "notify::active",
                lambda widget, _pspec, key=feature["key"]: self.set_feature_enabled(
                    key, widget.get_active(), widget
                ),
            )
            card.pack_start(details, True, True, 0)
            card.pack_end(toggle, False, False, 0)
            target_page = feature_pages.get(feature["key"])
            if target_page and feature["enabled"] and feature["available"]:
                configure = self.Gtk.Button(label="Configure")
                configure.set_valign(self.Gtk.Align.CENTER)
                configure.connect("clicked", lambda _b, p=target_page: self.show_page(p))
                card.pack_end(configure, False, False, 0)
            self.feature_rows.pack_start(card, False, False, 0)
        self.feature_rows.show_all()

    def set_feature_enabled(self, key, enabled, widget):
        try:
            self.model.set_enabled(key, enabled)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            current = self.model.get_feature(key)["enabled"]
            widget.set_active(current)
            self.notify(str(exc))
            return
        self.config = self.model.config
        if not enabled and key == "clipboard_history":
            if hasattr(self, "capture_toggle"):
                self.capture_toggle.set_active(False)
            self.clipboard.clear()
            if hasattr(self, "clip_list"):
                self.render_clipboard()
        if not enabled and key == "focus_tools" and self.focus.active:
            self._cancel_focus_timer()
            if not self.focus.disable():
                self.notify("Focus Mode could not restore the previous notification setting.")
        if not enabled and key == "window_switcher":
            self.stop_swipeswitch()
        elif key in {"window_overview", "window_peek"} and self.swipeswitch_process.running:
            if not self.swipeswitch_process.reload():
                self.notify("SwipeSwitch could not reload the updated feature preferences.")
        self.render_features()
        self._apply_feature_preferences()
        self.notify("Feature preference saved. No background service was started.")

    def refresh_diagnostics(self):
        try:
            self.model.refresh_capabilities()
            self.render_features()
            self._apply_feature_preferences()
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
        self._bind_xfce_shortcuts(
            {
                "<Super>Left": "snap left",
                "<Super>Right": "snap right",
                "<Super>Up": "snap top",
                "<Super>Down": "snap bottom",
                "<Super>z": "snap",
            },
            "Snap Assist",
        )

    def bind_launcher_shortcut(self):
        self._bind_xfce_shortcuts({"<Super>space": "launcher"}, "Quick Launcher")

    def bind_clipboard_shortcut(self):
        self._bind_xfce_shortcuts({"<Super>v": "clipboard"}, "Clipboard History")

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

    def _clipboard_changed(self, clipboard, _event):
        if not hasattr(self, "capture_toggle") or not self.capture_toggle.get_active():
            return
        feature = self.model.get_feature("clipboard_history")
        if not feature["enabled"] or not feature["available"]:
            return
        clipboard.request_text(self._on_clipboard_text, None)

    def _on_clipboard_text(self, _clipboard, text, _user_data=None):
        if not text or not hasattr(self, "capture_toggle"):
            return
        if not self.capture_toggle.get_active():
            return
        if self.clipboard.add(text):
            self.render_clipboard()

    def render_clipboard(self):
        if not hasattr(self, "clip_list"):
            return
        for child in self.clip_list.get_children():
            self.clip_list.remove(child)
        query = self.clip_query.get_text() if hasattr(self, "clip_query") else ""
        clips = self.clipboard.search(query)
        if not clips:
            empty = self.Gtk.Label(label="No clipboard entries yet.")
            empty.set_halign(self.Gtk.Align.START)
            empty.get_style_context().add_class("muted")
            row = self.Gtk.ListBoxRow()
            row.add(empty)
            self.clip_list.add(row)
        for clip in clips:
            row = self.Gtk.ListBoxRow()
            content = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=10)
            content.set_border_width(8)
            details = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=3)
            preview = clip.text.replace("\n", " ").replace("\r", " ")[:220]
            label = self.Gtk.Label(label=preview)
            label.set_halign(self.Gtk.Align.START)
            label.set_xalign(0)
            label.set_line_wrap(True)
            label.set_max_width_chars(72)
            details.pack_start(label, False, False, 0)
            timestamp = datetime.fromtimestamp(clip.captured_at).strftime("%H:%M:%S")
            badge = f"{timestamp} · Pinned" if clip.pinned else timestamp
            time_label = self.Gtk.Label(label=badge)
            time_label.set_halign(self.Gtk.Align.START)
            time_label.get_style_context().add_class("muted")
            details.pack_start(time_label, False, False, 0)
            pin_button = self.Gtk.Button(label="Unpin" if clip.pinned else "Pin")
            pin_button.connect(
                "clicked",
                lambda _b, d=clip.digest, p=not clip.pinned: (
                    self.clipboard.pin(d, p),
                    self.render_clipboard(),
                ),
            )
            copy_button = self.Gtk.Button(label="Copy")
            copy_button.connect(
                "clicked", lambda _button, value=clip.text: self.copy_clipboard(value)
            )
            content.pack_start(details, True, True, 0)
            content.pack_end(copy_button, False, False, 0)
            content.pack_end(pin_button, False, False, 0)
            row.add(content)
            self.clip_list.add(row)
        self.clip_list.show_all()

    def clear_clipboard(self, *, keep_pinned: bool = False):
        self.clipboard.clear(keep_pinned=keep_pinned)
        self.render_clipboard()

    def update_clipboard_exclusions(self):
        raw = self.clip_exclusions.get_text() if hasattr(self, "clip_exclusions") else ""
        classes = tuple(part.strip().casefold() for part in raw.split(",") if part.strip())
        self.clipboard.excluded_classes = classes
        self.notify(
            "Updated excluded apps: " + (", ".join(classes) if classes else "none")
        )
        self.notify("Clipboard history cleared.")

    def copy_clipboard(self, text):
        self.clipboard_backend.set_text(text, -1)
        self.notify("Clipboard entry copied.")

    def refresh_apps(self):
        count = self.launcher.refresh()
        self.render_apps()
        self.notify(f"Application list refreshed: {count} application(s) found.")

    def render_apps(self):
        if not hasattr(self, "app_list"):
            return
        for child in self.app_list.get_children():
            self.app_list.remove(child)
        self._app_row_entries = {}
        query = self.app_search.get_text() if hasattr(self, "app_search") else ""
        matches = self.launcher.search(query)[:80]
        if not matches:
            empty = self.Gtk.Label(label="No matching applications found.")
            empty.set_halign(self.Gtk.Align.START)
            empty.get_style_context().add_class("muted")
            row = self.Gtk.ListBoxRow()
            row.add(empty)
            self.app_list.add(row)
        for entry in matches:
            row = self.Gtk.ListBoxRow()
            self._app_row_entries[row] = entry
            content = self.Gtk.Box(spacing=10)
            content.set_border_width(6)
            if entry.icon:
                icon_path = Path(entry.icon).expanduser()
                if icon_path.is_absolute() and icon_path.is_file():
                    image = self.Gtk.Image.new_from_file(str(icon_path))
                else:
                    image = self.Gtk.Image.new_from_icon_name(entry.icon, self.Gtk.IconSize.DIALOG)
                content.pack_start(image, False, False, 0)
            labels = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=2)
            name = self.Gtk.Label(label=entry.name)
            name.set_halign(self.Gtk.Align.START)
            name.set_xalign(0)
            labels.pack_start(name, False, False, 0)
            if entry.description:
                description = self.Gtk.Label(label=entry.description)
                description.set_halign(self.Gtk.Align.START)
                description.set_xalign(0)
                description.set_ellipsize(self.Pango.EllipsizeMode.END)
                description.get_style_context().add_class("muted")
                labels.pack_start(description, False, False, 0)
            launch = self.Gtk.Button(label="Launch")
            launch.connect("clicked", lambda _button, item=entry: self.launch_app(item))
            content.pack_start(labels, True, True, 0)
            content.pack_end(launch, False, False, 0)
            row.add(content)
            self.app_list.add(row)
        self.app_list.show_all()

    def _launch_first_app(self, *_args):
        matches = self.launcher.search(self.app_search.get_text())
        if matches:
            self.launch_app(matches[0])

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

    def _launch_app_row(self, _listbox, row):
        entry = self._app_row_entries.get(row)
        if entry is not None:
            self.launch_app(entry)

    def launch_app(self, entry):
        if not self.launcher.launch(entry):
            self.notify(
                f"Could not start {entry.name}. Check that gio is installed and "
                "the desktop entry is valid."
            )
        else:
            self.notify(f"Launch requested: {entry.name}")

    def _on_destroy(self, *_args):
        self._cancel_focus_timer()
        self._stop_swipeswitch_on_exit()
        qp = getattr(self, "_quick_panel_popup", None)
        if qp is not None:
            try:
                qp.window.destroy()
            except Exception:
                pass
            self._quick_panel_popup = None
        if self.focus.active and not self.focus.disable():
            import logging

            logging.getLogger(__name__).error(
                "Kali UX closed while focus mode could not restore the previous XFCE setting"
            )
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
            label.set_text("Status: Notifications active")
            return
        if self._focus_end_monotonic is not None:
            remaining = max(0, int(self._focus_end_monotonic - time.monotonic()))
            mins, secs = divmod(remaining, 60)
            label.set_text(f"Status: Do-Not-Disturb active ({mins:02d}:{secs:02d} remaining)")
        else:
            label.set_text("Status: Do-Not-Disturb active")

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
        if not self.focus.enable():
            self.notify(
                "Could not enable focus mode; XFCE notification settings may be unavailable."
            )
            return
        minutes = self.focus_duration.get_value_as_int()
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

    def enable_focus(self):
        self.notify(
            "Focus mode enabled."
            if self.focus.enable()
            else "Could not enable focus mode; XFCE notification property may be unavailable."
        )

    def disable_focus(self):
        self._cancel_focus_timer()
        self.notify(
            "Previous notification setting restored."
            if self.focus.disable()
            else "No saved focus-mode state to restore."
        )

    def capture_layout(self):
        name = self.layout_name.get_text().strip()
        ok = self.layouts.capture(name)
        self.refresh_layouts(name if ok else None)
        self.notify(
            "Layout saved." if ok else "Could not save layout; check wmctrl and the layout name."
        )

    def refresh_layouts(self, preferred=None):
        selected = preferred or self.layout_combo.get_active_text()
        names = self.layouts.names()
        self.layout_combo.remove_all()
        for name in names:
            self.layout_combo.append_text(name)
        if selected in names:
            self.layout_combo.set_active(names.index(selected))
        elif names:
            self.layout_combo.set_active(0)

        cards_box = getattr(self, "layout_cards_box", None)
        if cards_box is None:
            return
        for child in cards_box.get_children():
            cards_box.remove(child)
        data = self.layouts._read()
        for name in names:
            entry = data.get(name)
            win_list = entry.get("windows", []) if isinstance(entry, dict) else entry
            count = len(win_list) if isinstance(win_list, list) else 0
            card = self.Gtk.Box(spacing=8)
            card.get_style_context().add_class("panel")
            lbl = self.Gtk.Label(label=f"{name} ({count} window{'s' if count != 1 else ''})")
            lbl.set_halign(self.Gtk.Align.START)
            card.pack_start(lbl, True, True, 0)
            restore_btn = self.Gtk.Button(label="Restore")
            restore_btn.connect("clicked", lambda _b, n=name: self.restore_layout(n))
            delete_btn = self.Gtk.Button(label="Delete")
            delete_btn.connect("clicked", lambda _b, n=name: self.delete_layout(n))
            self._bind_feature_control("layout_memory", restore_btn)
            self._bind_feature_control("layout_memory", delete_btn)
            card.pack_end(delete_btn, False, False, 0)
            card.pack_end(restore_btn, False, False, 0)
            cards_box.pack_start(card, False, False, 0)
        cards_box.show_all()

    def restore_layout(self, target_name=None):
        name = target_name or self.layout_combo.get_active_text()
        count = self.layouts.restore(name) if name else 0
        self.notify(f"Requested geometry restoration for {count} matching window(s).")

    def delete_layout(self, target_name=None):
        name = target_name or self.layout_combo.get_active_text()
        deleted = self.layouts.delete(name) if name else False
        self.refresh_layouts()
        self.notify("Layout deleted." if deleted else "Select a saved layout to delete.")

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

    def toggle_quick_mute(self):
        self.quick_panel.toggle_mute()
        self.refresh_quick_status()

    def toggle_quick_wifi(self):
        current = self.quick_panel.wifi_status()
        if current is not None:
            self.quick_panel.set_wifi(not current)
        self.refresh_quick_status()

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
        if getattr(self, "swipeswitch_status_label", None) is not None:
            self.swipeswitch_status_label.set_text(
                "Status: Running (listening for gestures)" if running else "Status: Stopped"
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

    def notify(self, message, *, message_type=None):
        if getattr(self, "info_bar", None) is not None and getattr(self, "info_label", None) is not None:
            self.info_bar.set_message_type(message_type or self.Gtk.MessageType.INFO)
            self.info_label.set_text(str(message))
            self.info_bar.show()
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
