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
    files = sub.add_parser("files", help="Open the Kali UX Files navigation shell")
    files.add_argument(
        "locations",
        nargs="*",
        default=[],
        help="Optional starting paths or URIs (opens each in a tab; defaults to Home)",
    )
    writer = sub.add_parser("writer", help="Open the Kali UX Writer document editor")
    writer.add_argument(
        "documents",
        nargs="*",
        default=[],
        help="Optional document paths to open",
    )
    writer.add_argument(
        "--check",
        action="store_true",
        help="Check GTK3 and format-adapter readiness without opening a window",
    )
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
    if a.command == "files":
        from kali_ux.features.files.views import run_files_window

        try:
            return run_files_window(a.locations)
        except (RuntimeError, ValueError, OSError) as exc:
            print(exc)
            return 1
    if a.command == "writer":
        from kali_ux.features.writer.app import run_writer_window

        try:
            return run_writer_window(a.documents, check_only=a.check)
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
