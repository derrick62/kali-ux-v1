"""Snap presets expressed as work-area geometry requests to xfwm4."""

from __future__ import annotations

from kali_ux.services.windows import WindowBackend, WindowInfo, WindowService

PRESETS = {
    "left": (0, 0, 0.5, 1),
    "right": (0.5, 0, 0.5, 1),
    "top": (0, 0, 1, 0.5),
    "bottom": (0, 0.5, 1, 0.5),
    "top-left": (0, 0, 0.5, 0.5),
    "top-right": (0.5, 0, 0.5, 0.5),
    "bottom-left": (0, 0.5, 0.5, 0.5),
    "bottom-right": (0.5, 0.5, 0.5, 0.5),
}

COMPLEMENTARY_PRESETS = {
    "left": ("right", "top-right", "bottom-right"),
    "right": ("left", "top-left", "bottom-left"),
    "top": ("bottom", "bottom-left", "bottom-right"),
    "bottom": ("top", "top-left", "top-right"),
    "top-left": ("top-right", "right", "bottom-left"),
    "top-right": ("top-left", "left", "bottom-right"),
    "bottom-left": ("bottom-right", "right", "top-left"),
    "bottom-right": ("bottom-left", "left", "top-right"),
}


class SnapService:
    def __init__(
        self,
        window_manager: WindowService | WindowBackend | None = None,
    ):
        if isinstance(window_manager, WindowService):
            self.window_service = window_manager
        else:
            self.window_service = WindowService(window_manager)
        self.window_manager = self.window_service.backend

    @staticmethod
    def geometry_for_preset(
        preset: str,
        screen_width: int,
        screen_height: int,
        x: int = 0,
        y: int = 0,
    ) -> tuple[int, int, int, int] | None:
        if preset not in PRESETS or screen_width <= 0 or screen_height <= 0:
            return None
        fx, fy, fw, fh = PRESETS[preset]
        offset_x = round(fx * screen_width)
        offset_y = round(fy * screen_height)
        width = round(fw * screen_width)
        height = round(fh * screen_height)
        if fx + fw >= 1:
            width = screen_width - offset_x
        if fy + fh >= 1:
            height = screen_height - offset_y
        return x + offset_x, y + offset_y, max(1, width), max(1, height)

    def snap_active(
        self,
        preset: str,
        screen_width: int,
        screen_height: int,
        x: int = 0,
        y: int = 0,
    ) -> bool:
        geometry = self.geometry_for_preset(preset, screen_width, screen_height, x, y)
        if geometry is None:
            return False
        active_id = self.window_service.active_window_id()
        if active_id is not None:
            return self.snap_window(active_id, preset, screen_width, screen_height, x, y)
        return self.window_service.snap_active(*geometry)

    def snap_window(
        self,
        window_id: str,
        preset: str,
        screen_width: int,
        screen_height: int,
        x: int = 0,
        y: int = 0,
    ) -> bool:
        geometry = self.geometry_for_preset(preset, screen_width, screen_height, x, y)
        if geometry is None:
            return False
        self.window_service.unmaximize(window_id)
        return self.window_service.set_geometry(window_id, *geometry)

    def suggest_complementary(
        self,
        preset: str,
        *,
        exclude_window_id: str | None = None,
        desktop: int | None = None,
        limit: int = 6,
    ) -> tuple[tuple[str, ...], list[WindowInfo]]:
        """Return complementary snap presets and candidate windows to fill them."""
        target_presets = COMPLEMENTARY_PRESETS.get(preset, ())
        if not target_presets:
            return (), []
        windows = self.window_service.list_windows() or []
        candidates = [
            win
            for win in windows
            if win.window_id != exclude_window_id
            and (desktop is None or win.desktop == desktop)
        ]
        return target_presets, candidates[: max(0, limit)]
