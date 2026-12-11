"""Explicit, privacy-conscious window geometry snapshots."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.services.windows import WindowBackend, WindowService

_WINDOW_ID = re.compile(r"0x[0-9a-fA-F]+\Z")


class LayoutMemory:
    def __init__(
        self,
        path: Path | None = None,
        window_manager: WindowService | WindowBackend | None = None,
    ):
        self.path = path or DATA_HOME / "layouts.json"
        if isinstance(window_manager, WindowService):
            self.window_service = window_manager
        else:
            self.window_service = WindowService(window_manager)
        self.window_manager = self.window_service.backend

    @staticmethod
    def _valid_name(name: str) -> str | None:
        if not isinstance(name, str):
            return None
        clean = name.strip()
        if (
            not clean
            or clean in {".", ".."}
            or "/" in clean
            or "\\" in clean
            or len(clean) > 64
            or any(ord(char) < 32 for char in clean)
        ):
            return None
        return clean

    def _read(self) -> dict[str, object]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            key: value
            for key, value in data.items()
            if isinstance(key, str) and isinstance(value, (list, dict))
        }

    def _write(self, data: dict[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".layouts-", dir=self.path.parent)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.path.chmod(0o600)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def capture(self, name: str) -> bool:
        clean_name = self._valid_name(name)
        if clean_name is None:
            return False
        windows = self.window_service.list_windows()
        if windows is None:
            return False
        # Window titles are deliberately omitted because they can contain private data.
        snapshot = [
            {
                "id": window.window_id,
                "desktop": window.desktop,
                "pid": window.pid,
                "wm_class": window.wm_class,
                "x": window.x,
                "y": window.y,
                "width": window.width,
                "height": window.height,
            }
            for window in windows
        ]
        monitors = [
            {
                "name": m.name,
                "x": m.x,
                "y": m.y,
                "width": m.width,
                "height": m.height,
                "primary": m.primary,
            }
            for m in self.window_service.list_monitors()
        ]
        data = self._read()
        data[clean_name] = {"monitors": monitors, "windows": snapshot} if monitors else snapshot
        try:
            self._write(data)
        except OSError:
            return False
        return True

    def names(self) -> list[str]:
        return sorted(self._read())

    def capture_snap_group(self, name: str, window_ids: list[str]) -> bool:
        """Save a named layout containing only the specified snapped window XIDs."""
        clean_name = self._valid_name(name)
        if clean_name is None or not window_ids:
            return False
        wanted = {wid.lower() for wid in window_ids}
        windows = self.window_service.list_windows()
        if windows is None:
            return False
        selected = [w for w in windows if w.window_id.lower() in wanted]
        if not selected:
            return False
        snapshot = [
            {
                "id": w.window_id,
                "desktop": w.desktop,
                "pid": w.pid,
                "wm_class": w.wm_class,
                "x": w.x,
                "y": w.y,
                "width": w.width,
                "height": w.height,
            }
            for w in selected
        ]
        monitors = [
            {
                "name": m.name,
                "x": m.x,
                "y": m.y,
                "width": m.width,
                "height": m.height,
                "primary": m.primary,
            }
            for m in self.window_service.list_monitors()
        ]
        data = self._read()
        data[clean_name] = {
            "kind": "snap_group",
            "monitors": monitors,
            "windows": snapshot,
        }
        try:
            self._write(data)
        except OSError:
            return False
        return True

    def snap_groups(self) -> list[str]:
        return sorted(
            k
            for k, v in self._read().items()
            if isinstance(v, dict) and v.get("kind") == "snap_group"
        )

    def _scale_factors(self, saved_monitors: list[dict]) -> tuple[float, float]:
        live_monitors = self.window_service.list_monitors()
        if len(saved_monitors) != 1 or len(live_monitors) != 1:
            return 1.0, 1.0
        old_w = int(saved_monitors[0].get("width", 0) or 0)
        old_h = int(saved_monitors[0].get("height", 0) or 0)
        new_w = live_monitors[0].width
        new_h = live_monitors[0].height
        if old_w <= 0 or old_h <= 0 or new_w <= 0 or new_h <= 0:
            return 1.0, 1.0
        return new_w / old_w, new_h / old_h

    def restore(self, name: str) -> int:
        clean_name = self._valid_name(name)
        if clean_name is None:
            return 0
        entry = self._read().get(clean_name)
        if isinstance(entry, dict):
            windows = entry.get("windows", [])
            saved_monitors = entry.get("monitors", [])
        elif isinstance(entry, list):
            windows = entry
            saved_monitors = []
        else:
            return 0
        if not isinstance(windows, list):
            return 0
        current = self.window_service.list_windows()
        if current is None:
            return 0
        scale_x, scale_y = self._scale_factors(
            saved_monitors if isinstance(saved_monitors, list) else []
        )
        live_windows = {window.window_id: window for window in current}
        claimed: set[str] = set()
        restored = 0
        for saved in windows:
            if not isinstance(saved, dict):
                continue
            window_id = saved.get("id")
            if not isinstance(window_id, str) or not _WINDOW_ID.fullmatch(window_id):
                continue
            saved_pid = saved.get("pid")
            saved_class = saved.get("wm_class")
            saved_desktop = saved.get("desktop")
            live = live_windows.get(window_id)
            if live is not None and (
                (saved_pid is not None and saved_pid != live.pid)
                or (saved_class and saved_class != live.wm_class)
            ):
                live = None
            # Multi-instance / restarted-app disambiguation by WM_CLASS (+ desktop order)
            if live is None and isinstance(saved_class, str) and saved_class:
                candidates = [
                    w
                    for w in current
                    if w.window_id not in claimed and w.wm_class == saved_class
                ]
                same_desktop = [w for w in candidates if w.desktop == saved_desktop]
                live = (same_desktop or candidates or [None])[0]
            if live is None:
                continue
            claimed.add(live.window_id)
            try:
                x, y, width, height = (int(saved[key]) for key in ("x", "y", "width", "height"))
            except (KeyError, TypeError, ValueError):
                continue
            if width <= 0 or height <= 0:
                continue
            target_x = round(x * scale_x)
            target_y = round(y * scale_y)
            target_w = max(1, round(width * scale_x))
            target_h = max(1, round(height * scale_y))
            if (
                isinstance(saved_desktop, int)
                and saved_desktop >= 0
                and saved_desktop != live.desktop
            ):
                self.window_service.set_workspace(live.window_id, saved_desktop)
            restored += int(
                self.window_service.set_geometry(
                    live.window_id, target_x, target_y, target_w, target_h
                )
            )
        return restored

    def delete(self, name: str) -> bool:
        clean_name = self._valid_name(name)
        if clean_name is None:
            return False
        data = self._read()
        if clean_name not in data:
            return False
        del data[clean_name]
        try:
            self._write(data)
        except OSError:
            return False
        return True
