"""Window management, Snap Assist, Task View, and shortcut actions mixin for KaliUXWindow."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from kali_ux.features.snap_assist.autostart import (
    is_snap_autostart_enabled,
    set_snap_autostart_enabled,
)
from kali_ux.features.snap_assist.overlay import SnapAssistOverlay
from kali_ux.features.window_peek.service import WindowPeek
from kali_ux.features.window_switcher.engine.activator import activate_window
from kali_ux.features.window_switcher.engine.config import (
    load_config as load_swipeswitch_config,
)
from kali_ux.features.window_switcher.engine.task_view import TaskView


class WindowActionsMixin:
    """Coordinates live window lists, Snap Assist, XFCE shortcuts, Task View, and snap watcher."""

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
