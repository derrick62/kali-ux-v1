"""SwipeSwitch engine control, settings persistence, diagnostics, and polling mixin."""

from __future__ import annotations

import time

from kali_ux.features.window_switcher.autostart import (
    is_autostart_enabled,
    set_autostart_enabled,
)
from kali_ux.features.window_switcher.engine.config import (
    Config as SwipeSwitchConfig,
    save_config as save_swipeswitch_config,
)
from kali_ux.features.window_switcher.engine.listener import detect_touchpad


class SwipeSwitchActionsMixin:
    """Manages SwipeSwitch lifecycle, touchpad detection, config save/reset, logs, and autostart."""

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

    def _stop_swipeswitch_on_exit(self):
        if self._swipeswitch_poll_id is not None:
            self.GLib.source_remove(self._swipeswitch_poll_id)
            self._swipeswitch_poll_id = None
        if not self.swipeswitch_process.owns_process or is_autostart_enabled():
            return
        self.swipeswitch_process.shutdown(timeout=1.5)
        self._set_swipeswitch_button(False)
