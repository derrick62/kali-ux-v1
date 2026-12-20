"""Kali UX command-line interface."""

from __future__ import annotations

import argparse
import json

from kali_ux import __version__
from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.config import write_default_config
from kali_ux.diagnostics.report import build_report
from kali_ux.features.snap_assist.service import PRESETS


def build_parser():
    p = argparse.ArgumentParser(prog="kali-ux", description="Kali UX desktop enhancement suite")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("status", help="Show platform and feature capability report")
    sub.add_parser("init", help="Create a private default configuration")
    sub.add_parser("features", help="List bundled features")
    panel_p = sub.add_parser("panel", help="Open the floating Quick Panel or run its panel tray icon")
    panel_p.add_argument(
        "--tray",
        action="store_true",
        help="Run the XFCE panel/system-tray icon for 1-click Quick Panel access",
    )
    focus = sub.add_parser("focus", help="Enable, disable, or recover Focus Mode (DND)")
    focus.add_argument(
        "minutes",
        nargs="?",
        type=int,
        default=None,
        help="Optional timed focus session duration in minutes",
    )
    focus.add_argument("--off", action="store_true", help="Restore notifications")
    focus.add_argument(
        "--recover",
        action="store_true",
        help="Recover Focus Mode state after an unclean exit",
    )
    focus.add_argument(
        "--timer",
        type=int,
        default=None,
        help="Internal background timer: wait N minutes then restore notifications if still active",
    )
    focus.add_argument(
        "--session",
        default=None,
        help="Internal session token paired with --timer",
    )
    snap = sub.add_parser("snap", help="Snap the active window or open Snap Layout Picker")
    snap.add_argument(
        "preset",
        nargs="?",
        default=None,
        choices=tuple(PRESETS),
        help="Target snap region (omit to open the visual Snap Layout Picker)",
    )
    snap.add_argument(
        "--no-assist",
        action="store_true",
        help="Snap without opening the floating Snap Assist picker",
    )
    snap.add_argument(
        "--watch",
        action="store_true",
        help="Watch for xfwm4 edge-tiles and offer Snap Assist",
    )
    swipe = sub.add_parser("swipeswitch", help="Start or check the SwipeSwitch X11/GTK3 interface")
    swipe.add_argument("--check", action="store_true", help="Check X11, GTK and touchpad access")
    swipe.add_argument("--debug", action="store_true", help="Enable diagnostic logging")
    swipe.add_argument("--config", help="Use an alternate SwipeSwitch TOML configuration")
    swipe.add_argument(
        "--autostart",
        choices=("on", "off", "status"),
        default=None,
        help="Enable, disable, or inspect SwipeSwitch XDG login autostart",
    )
    sub.add_parser("gui", help="Open the Kali UX GTK3 Control Center")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if a.command == "init":
        print(write_default_config())
        return 0
    if a.command == "features":
        try:
            features = ControlCenterModel().rows()
        except (OSError, ValueError) as exc:
            print(f"Cannot load feature preferences: {exc}")
            return 1
        for feature in features:
            enabled = "enabled" if feature["enabled"] else "disabled"
            print(
                f"{feature['key']:20} {feature['implementation']:12} "
                f"{feature['state']:24} {enabled:8} {feature['title']}"
            )
        return 0
    if a.command == "swipeswitch":
        if a.autostart is not None:
            from kali_ux.features.window_switcher.autostart import (
                autostart_desktop_path,
                is_autostart_enabled,
                set_autostart_enabled,
            )

            if a.autostart == "status":
                state = "enabled" if is_autostart_enabled() else "disabled"
                print(f"SwipeSwitch login autostart: {state} ({autostart_desktop_path()})")
                return 0
            enabled = set_autostart_enabled(a.autostart == "on")
            state = "enabled" if enabled else "disabled"
            print(f"SwipeSwitch login autostart {state}: {autostart_desktop_path()}")
            return 0
        from kali_ux.features.window_switcher.engine.__main__ import main as run_switcher

        forwarded = []
        if a.check:
            forwarded.append("--check")
        if a.debug:
            forwarded.append("--debug")
        if a.config:
            forwarded.extend(("--config", a.config))
        return run_switcher(forwarded)
    if a.command == "panel":
        if a.tray:
            from kali_ux.features.quick_panel.tray import run_quick_panel_tray

            return run_quick_panel_tray()
        from kali_ux.features.quick_panel.popup import run_quick_panel_popup

        return run_quick_panel_popup()
    if a.command == "focus":
        import time

        from kali_ux.features.focus_tools.service import FocusMode

        fm = FocusMode()
        if a.timer is not None:
            if a.timer <= 0:
                return 2
            time.sleep(a.timer * 60)
            restored = (
                fm.disable_if_session(a.session)
                if a.session
                else (fm.sync_from_recovery() and fm.disable())
            )
            if restored:
                from kali_ux.services.notifications import NotificationService

                NotificationService().send(
                    "Focus session complete",
                    "Desktop notifications have been restored.",
                )
            return 0
        if a.recover:
            ok = fm.recover_if_needed()
            print("Focus Mode recovered." if ok else "Could not recover Focus Mode.")
            return 0 if ok else 1
        if a.off:
            ok = fm.disable()
            print("Focus Mode disabled." if ok else "No active Focus Mode state to restore.")
            return 0 if ok else 1
        if a.minutes is not None and a.minutes <= 0:
            print("Focus duration must be a positive number of minutes.")
            return 2
        ok = fm.enable(duration_minutes=a.minutes)
        if not ok:
            print("Could not enable Focus Mode (xfconf-query).")
            return 1
        if a.minutes is not None:
            print(f"Focus Mode enabled for {a.minutes} minute(s) (Ctrl+C to end early)...")
            try:
                time.sleep(a.minutes * 60)
            except KeyboardInterrupt:
                pass
            finally:
                fm.disable()
            print("Focus session complete. Notifications restored.")
            return 0
        print("Focus Mode enabled.")
        return 0
    if a.command == "snap":
        from kali_ux.features.snap_assist.overlay import run_snap_command, run_snap_watcher

        if a.watch:
            return run_snap_watcher()
        return run_snap_command(a.preset, assist=not a.no_assist)
    if a.command == "gui":
        from kali_ux.ui.app import main as run_gui

        try:
            return run_gui()
        except (RuntimeError, ValueError, OSError) as exc:
            print(exc)
            return 1
    if a.command == "status" or a.command is None:
        try:
            print(json.dumps(build_report(), indent=2))
        except (OSError, ValueError) as exc:
            print(f"Cannot build diagnostics report: {exc}")
            return 1
        return 0
    return 2
