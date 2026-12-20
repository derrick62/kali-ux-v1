"""Shared X11/xfwm4 window operations backed by wmctrl.

This adapter deliberately does not replace xfwm4. It sends explicit EWMH
requests through wmctrl and reports whether the request was accepted.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from kali_ux.platform.commands import CommandResult, run_command

_WINDOW_ID = re.compile(r"0x[0-9a-fA-F]+\Z")


@dataclass(frozen=True)
class WindowGeometry:
    window_id: str
    desktop: int
    pid: int
    x: int
    y: int
    width: int
    height: int
    wm_class: str

    @classmethod
    def parse(cls, line: str) -> WindowGeometry | None:
        parts = line.split(None, 9)
        if len(parts) < 9 or not _WINDOW_ID.fullmatch(parts[0]):
            return None
        try:
            desktop, pid, x, y, width, height = map(int, parts[1:7])
        except ValueError:
            return None
        if width <= 0 or height <= 0:
            return None
        return cls(parts[0], desktop, pid, x, y, width, height, parts[7])


class X11WindowManager:
    """Small, injectable adapter for the window operations shared by features."""

    def __init__(self, runner: Callable[..., CommandResult] | None = None):
        self._run = runner or run_command

    def list_windows(self) -> list[WindowGeometry] | None:
        result = self._run(["wmctrl", "-lpGx"])
        if not result.available or result.returncode != 0:
            return None
        windows = []
        for line in result.stdout.splitlines():
            window = WindowGeometry.parse(line)
            if window is not None:
                windows.append(window)
        return windows

    def activate(self, window_id: str) -> bool:
        if not _WINDOW_ID.fullmatch(window_id):
            return False
        result = self._run(["wmctrl", "-i", "-a", window_id])
        return result.available and result.returncode == 0

    def unmaximize(self, window_id: str) -> bool:
        if not _WINDOW_ID.fullmatch(window_id):
            return False
        result = self._run(
            ["wmctrl", "-ir", window_id, "-b", "remove,maximized_vert,maximized_horz"]
        )
        return result.available and result.returncode == 0

    def frame_extents(self, window_id: str) -> tuple[int, int, int, int] | None:
        """Return (left, right, top, bottom) xfwm4 frame extents via xprop."""
        if not _WINDOW_ID.fullmatch(window_id):
            return None
        result = self._run(["xprop", "-id", window_id, "_NET_FRAME_EXTENTS"])
        if not result.available or result.returncode != 0:
            return None
        match = re.search(r"=\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)", result.stdout)
        if not match:
            return None
        left, right, top, bottom = (int(v) for v in match.groups())
        return left, right, top, bottom

    def gtk_frame_extents(self, window_id: str) -> tuple[int, int, int, int] | None:
        """Return (left, right, top, bottom) GTK CSD shadow extents via xprop."""
        if not _WINDOW_ID.fullmatch(window_id):
            return None
        result = self._run(["xprop", "-id", window_id, "_GTK_FRAME_EXTENTS"])
        if not result.available or result.returncode != 0:
            return None
        match = re.search(r"=\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)", result.stdout)
        if not match:
            return None
        left, right, top, bottom = (int(v) for v in match.groups())
        return left, right, top, bottom

    def set_geometry(self, window_id: str, x: int, y: int, width: int, height: int) -> bool:
        if not _WINDOW_ID.fullmatch(window_id) or width <= 0 or height <= 0:
            return False
        extents = self.frame_extents(window_id)
        if extents is not None and any(extents):
            left, right, top, bottom = extents
            width = max(1, width - left - right)
            height = max(1, height - top - bottom)
        else:
            gtk_extents = self.gtk_frame_extents(window_id)
            if gtk_extents is not None and any(gtk_extents):
                left, right, top, bottom = gtk_extents
                x -= left
                y -= top
                width += left + right
                height += top + bottom
        result = self._run(["wmctrl", "-ir", window_id, "-e", f"0,{x},{y},{width},{height}"])
        return result.available and result.returncode == 0

    def set_workspace(self, window_id: str, desktop: int) -> bool:
        if not _WINDOW_ID.fullmatch(window_id) or desktop < 0:
            return False
        result = self._run(["wmctrl", "-ir", window_id, "-t", str(desktop)])
        return result.available and result.returncode == 0

    def snap_active(self, x: int, y: int, width: int, height: int) -> bool:
        if width <= 0 or height <= 0:
            return False
        unmaximize = self._run(
            ["wmctrl", "-r", ":ACTIVE:", "-b", "remove,maximized_vert,maximized_horz"]
        )
        if not unmaximize.available or unmaximize.returncode != 0:
            return False
        result = self._run(["wmctrl", "-r", ":ACTIVE:", "-e", f"0,{x},{y},{width},{height}"])
        return result.available and result.returncode == 0

    def active_window_id(self) -> str | None:
        result = self._run(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
        if not result.available or result.returncode != 0:
            return None
        match = re.search(r"0x[0-9a-fA-F]+", result.stdout)
        if not match:
            return None
        raw = match.group(0)
        if int(raw, 16) == 0:
            return None
        return f"0x{int(raw, 16):08x}"

    def list_workspaces(self) -> list[dict[str, object]]:
        result = self._run(["wmctrl", "-d"])
        if not result.available or result.returncode != 0:
            return []
        workspaces: list[dict[str, object]] = []
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) < 9:
                continue
            try:
                index = int(parts[0])
            except ValueError:
                continue
            current = parts[1] == "*"
            work_area = None
            wa_index = next((i for i, token in enumerate(parts) if token == "WA:"), None)
            if wa_index is not None and wa_index + 2 < len(parts):
                try:
                    pos_x, pos_y = (int(v) for v in parts[wa_index + 1].split(","))
                    width, height = (int(v) for v in parts[wa_index + 2].split("x"))
                    if width > 0 and height > 0:
                        work_area = (pos_x, pos_y, width, height)
                except ValueError:
                    work_area = None
                name_tokens = parts[wa_index + 3 :]
            else:
                name_tokens = parts[8:]
            name = " ".join(name_tokens) if name_tokens else f"Workspace {index + 1}"
            workspaces.append(
                {
                    "index": index,
                    "current": current,
                    "name": name,
                    "work_area": work_area,
                }
            )
        return workspaces

    def list_monitors(self) -> list[dict[str, object]]:
        result = self._run(["xrandr", "--query"])
        if not result.available or result.returncode != 0:
            return []
        monitors: list[dict[str, object]] = []
        pattern = re.compile(
            r"^(\S+)\s+connected(?:\s+(primary))?\s+(\d+)x(\d+)\+(-?\d+)\+(-?\d+)"
        )
        for line in result.stdout.splitlines():
            match = pattern.match(line.strip())
            if not match:
                continue
            name, primary, w, h, x, y = match.groups()
            monitors.append(
                {
                    "name": name,
                    "primary": primary == "primary",
                    "x": int(x),
                    "y": int(y),
                    "width": int(w),
                    "height": int(h),
                }
            )
        return monitors
