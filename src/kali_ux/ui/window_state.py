"""Pure helpers for persisting and clamping Control Center window geometry."""

from __future__ import annotations

from typing import Any

DEFAULT_WIDTH = 960
DEFAULT_HEIGHT = 680
MIN_WIDTH = 720
MIN_HEIGHT = 480


def parse_window_geometry(config: dict[str, Any] | None) -> dict[str, Any] | None:
    """Extract validated window geometry from a Kali UX config dict."""
    if not isinstance(config, dict):
        return None
    raw = config.get("window")
    if not isinstance(raw, dict):
        return None
    width = raw.get("width")
    height = raw.get("height")
    if type(width) is not int or type(height) is not int:
        return None
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return None
    x = raw.get("x")
    y = raw.get("y")
    has_pos = type(x) is int and type(y) is int
    maximized = raw.get("maximized") is True
    return {
        "x": x if has_pos else None,
        "y": y if has_pos else None,
        "width": width,
        "height": height,
        "maximized": maximized,
    }


def _intersection_area(
    ax: int, ay: int, aw: int, ah: int, bx: int, by: int, bw: int, bh: int
) -> int:
    ix1 = max(ax, bx)
    iy1 = max(ay, by)
    ix2 = min(ax + aw, bx + bw)
    iy2 = min(ay + ah, by + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0
    return (ix2 - ix1) * (iy2 - iy1)


def clamp_geometry_to_workareas(
    geom: dict[str, Any],
    workareas: list[tuple[int, int, int, int]],
) -> dict[str, Any]:
    """Clamp saved geometry so the window fits on a connected monitor workarea."""
    width = max(MIN_WIDTH, int(geom.get("width", DEFAULT_WIDTH)))
    height = max(MIN_HEIGHT, int(geom.get("height", DEFAULT_HEIGHT)))
    x = geom.get("x")
    y = geom.get("y")
    maximized = bool(geom.get("maximized", False))

    if not workareas:
        return {
            "x": x if type(x) is int else None,
            "y": y if type(y) is int else None,
            "width": width,
            "height": height,
            "maximized": maximized,
        }

    target = workareas[0]
    if type(x) is int and type(y) is int:
        best_area = 0
        for wa in workareas:
            area = _intersection_area(x, y, width, height, *wa)
            if area > best_area:
                best_area = area
                target = wa
        if best_area == 0:
            # Saved position is off-screen (e.g. disconnected monitor): re-center on primary.
            wx, wy, ww, wh = target
            width = min(width, max(MIN_WIDTH, ww))
            height = min(height, max(MIN_HEIGHT, wh))
            x = wx + max(0, (ww - width) // 2)
            y = wy + max(0, (wh - height) // 2)
        else:
            wx, wy, ww, wh = target
            width = min(width, max(MIN_WIDTH, ww))
            height = min(height, max(MIN_HEIGHT, wh))
            max_x = wx + max(0, ww - width)
            max_y = wy + max(0, wh - height)
            x = max(wx, min(x, max_x))
            y = max(wy, min(y, max_y))
    else:
        wx, wy, ww, wh = target
        width = min(width, max(MIN_WIDTH, ww))
        height = min(height, max(MIN_HEIGHT, wh))
        x = wx + max(0, (ww - width) // 2)
        y = wy + max(0, (wh - height) // 2)

    return {
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "maximized": maximized,
    }


def update_window_geometry_config(
    config: dict[str, Any],
    *,
    x: int | None,
    y: int | None,
    width: int,
    height: int,
    maximized: bool,
) -> dict[str, Any]:
    """Update config['window'] while preserving normal bounds when maximized."""
    existing = parse_window_geometry(config) or {}
    if maximized and existing:
        norm_x = existing.get("x")
        norm_y = existing.get("y")
        norm_w = existing.get("width", DEFAULT_WIDTH)
        norm_h = existing.get("height", DEFAULT_HEIGHT)
    else:
        norm_x = int(x) if type(x) is int else existing.get("x")
        norm_y = int(y) if type(y) is int else existing.get("y")
        norm_w = max(MIN_WIDTH, int(width))
        norm_h = max(MIN_HEIGHT, int(height))

    payload: dict[str, Any] = {
        "width": norm_w,
        "height": norm_h,
        "maximized": bool(maximized),
    }
    if type(norm_x) is int and type(norm_y) is int:
        payload["x"] = norm_x
        payload["y"] = norm_y
    config["window"] = payload
    return payload
