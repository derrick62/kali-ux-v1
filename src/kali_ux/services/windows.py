"""Shared window-service interface and default X11/wmctrl-backed implementation.

No GTK dependency is permitted in this module. Window managers (such as xfwm4)
remain authoritative; geometry and activation calls are requests, not overrides.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from kali_ux.platform.window_manager import WindowGeometry, X11WindowManager


@dataclass(frozen=True)
class WindowIdentity:
    """Stable identity tuple used to guard against reused X11 window IDs."""

    window_id: str
    pid: int
    wm_class: str


@dataclass(frozen=True)
class WindowInfo:
    """Normalized window snapshot returned by WindowService."""

    window_id: str
    desktop: int
    pid: int
    x: int
    y: int
    width: int
    height: int
    wm_class: str
    title: str | None = None
    active: bool = False
    minimized: bool = False
    maximized: bool = False

    @property
    def identity(self) -> WindowIdentity:
        return WindowIdentity(self.window_id, self.pid, self.wm_class)

    @classmethod
    def from_geometry(cls, geom: WindowGeometry) -> WindowInfo:
        return cls(
            window_id=geom.window_id,
            desktop=geom.desktop,
            pid=geom.pid,
            x=geom.x,
            y=geom.y,
            width=geom.width,
            height=geom.height,
            wm_class=geom.wm_class,
        )


@dataclass(frozen=True)
class WorkArea:
    """Usable monitor work area excluding panels and struts."""

    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class MonitorInfo:
    """Display monitor geometry and work area."""

    name: str
    x: int
    y: int
    width: int
    height: int
    work_area: WorkArea
    primary: bool = False


@dataclass(frozen=True)
class WorkspaceInfo:
    """Desktop workspace metadata."""

    index: int
    name: str
    current: bool = False


@runtime_checkable
class WindowBackend(Protocol):
    """Narrow backend contract satisfied by X11WindowManager and test fakes."""

    def list_windows(self) -> list[WindowGeometry] | None: ...

    def activate(self, window_id: str) -> bool: ...

    def unmaximize(self, window_id: str) -> bool:
        helper = getattr(self._backend, "unmaximize", None)
        if callable(helper):
            return bool(helper(window_id))
        return True

    def set_geometry(self, window_id: str, x: int, y: int, width: int, height: int) -> bool: ...

    def set_workspace(self, window_id: str, desktop: int) -> bool: ...

    def snap_active(self, x: int, y: int, width: int, height: int) -> bool: ...


class WindowService:
    """Shared window-service interface wrapping a platform WindowBackend."""

    def __init__(self, backend: WindowBackend | None = None):
        self._backend: WindowBackend = backend or X11WindowManager()

    @property
    def backend(self) -> WindowBackend:
        return self._backend

    # --- Discovery & identity ---

    def list_windows(self) -> list[WindowInfo] | None:
        raw = self._backend.list_windows()
        if raw is None:
            return None
        active_id = self.active_window_id()
        result: list[WindowInfo] = []
        for item in raw:
            info = WindowInfo.from_geometry(item)
            if active_id is not None and int(info.window_id, 16) == int(active_id, 16):
                info = WindowInfo(
                    window_id=info.window_id,
                    desktop=info.desktop,
                    pid=info.pid,
                    x=info.x,
                    y=info.y,
                    width=info.width,
                    height=info.height,
                    wm_class=info.wm_class,
                    title=info.title,
                    active=True,
                    minimized=info.minimized,
                    maximized=info.maximized,
                )
            result.append(info)
        return result

    def active_window_id(self) -> str | None:
        provider = getattr(self._backend, "active_window_id", None)
        if callable(provider):
            return provider()
        return None

    def get_window(self, window_id: str) -> WindowInfo | None:
        windows = self.list_windows()
        if windows is None:
            return None
        for window in windows:
            if window.window_id == window_id:
                return window
        return None

    def verify_identity(
        self,
        window_id: str,
        *,
        pid: int | None = None,
        wm_class: str | None = None,
    ) -> WindowInfo | None:
        """Return the live window only if its ID and optional PID/WM_CLASS match."""
        window = self.get_window(window_id)
        if window is None:
            return None
        if pid is not None and window.pid != pid:
            return None
        if wm_class is not None and window.wm_class != wm_class:
            return None
        return window

    # --- Activation & geometry requests ---

    def activate(self, window_id: str) -> bool:
        return self._backend.activate(window_id)

    def unmaximize(self, window_id: str) -> bool:
        helper = getattr(self._backend, "unmaximize", None)
        if callable(helper):
            return bool(helper(window_id))
        return True

    def set_geometry(self, window_id: str, x: int, y: int, width: int, height: int) -> bool:
        return self._backend.set_geometry(window_id, x, y, width, height)

    def snap_active(self, x: int, y: int, width: int, height: int) -> bool:
        return self._backend.snap_active(x, y, width, height)

    def set_workspace(self, window_id: str, desktop: int) -> bool:
        return self._backend.set_workspace(window_id, desktop)

    # --- Workspace, monitor & state queries ---

    def list_workspaces(self) -> list[WorkspaceInfo]:
        provider = getattr(self._backend, "list_workspaces", None)
        if callable(provider):
            items = provider()
            if items and isinstance(items[0], WorkspaceInfo):
                return list(items)
            if items and isinstance(items[0], dict):
                return [
                    WorkspaceInfo(
                        index=int(item["index"]),
                        name=str(item.get("name", f"Workspace {int(item['index']) + 1}")),
                        current=bool(item.get("current", False)),
                    )
                    for item in items
                ]
        windows = self.list_windows()
        if not windows:
            return []
        indices = sorted({w.desktop for w in windows if w.desktop >= 0})
        return [WorkspaceInfo(index=idx, name=f"Workspace {idx + 1}") for idx in indices]

    def list_monitors(self) -> list[MonitorInfo]:
        provider = getattr(self._backend, "list_monitors", None)
        if callable(provider):
            items = provider()
            if items and isinstance(items[0], MonitorInfo):
                return list(items)
            if items and isinstance(items[0], dict):
                return [
                    MonitorInfo(
                        name=str(item["name"]),
                        x=int(item["x"]),
                        y=int(item["y"]),
                        width=int(item["width"]),
                        height=int(item["height"]),
                        work_area=WorkArea(
                            int(item["x"]),
                            int(item["y"]),
                            int(item["width"]),
                            int(item["height"]),
                        ),
                        primary=bool(item.get("primary", False)),
                    )
                    for item in items
                ]
        return []

    def work_area(self, monitor_index: int = 0) -> WorkArea | None:
        monitors = self.list_monitors()
        if 0 <= monitor_index < len(monitors):
            return monitors[monitor_index].work_area
        return None

    def window_state(self, window_id: str) -> dict[str, bool] | None:
        window = self.get_window(window_id)
        if window is None:
            return None
        return {
            "active": window.active,
            "minimized": window.minimized,
            "maximized": window.maximized,
        }

    def is_available(self) -> bool:
        return self._backend.list_windows() is not None
