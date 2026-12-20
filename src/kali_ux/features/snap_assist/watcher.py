"""Opt-in xfwm4 edge-tile watcher that triggers Snap Assist on drop."""

from __future__ import annotations

from collections.abc import Sequence

from kali_ux.features.snap_assist.service import COMPLEMENTARY_PRESETS, PRESETS, SnapService


def detect_tiled_preset(
    geom: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
    *,
    tolerance: int = 28,
) -> str | None:
    """Return the matching snap preset if *geom* matches a half/quarter edge tile."""
    gx, gy, gw, gh = geom
    wa_x, wa_y, wa_w, wa_h = work_area
    if gw <= 0 or gh <= 0 or wa_w <= 0 or wa_h <= 0:
        return None
    # Ignore full/maximized windows
    if abs(gw - wa_w) <= tolerance and abs(gh - wa_h) <= tolerance:
        return None
    for preset in PRESETS:
        expected = SnapService.geometry_for_preset(preset, wa_w, wa_h, wa_x, wa_y)
        if expected is None:
            continue
        ex, ey, ew, eh = expected
        if (
            abs(gx - ex) <= tolerance
            and abs(gy - ey) <= tolerance
            and abs(gw - ew) <= tolerance
            and abs(gh - eh) <= tolerance
        ):
            return preset
    return None


def _complementary_occupied(
    window_id: int,
    preset: str,
    work_area: tuple[int, int, int, int],
    other_windows: Sequence[tuple[int, tuple[int, int, int, int]]] | None,
    *,
    tolerance: int = 28,
) -> bool:
    """Return True if another visible window already fills the primary complementary tile."""
    if not other_windows:
        return False
    targets = COMPLEMENTARY_PRESETS.get(preset, ())
    if not targets:
        return False
    primary = targets[0]
    for other_id, other_geom in other_windows:
        if other_id == window_id:
            continue
        if detect_tiled_preset(other_geom, work_area, tolerance=tolerance) == primary:
            return True
    return False


class SnapEdgeWatcher:
    """Polls active window geometry and invokes on_tile(xid, preset, work_area) once per drop."""

    def __init__(self, on_tile, *, tolerance: int = 28):
        self.on_tile = on_tile
        self.tolerance = tolerance
        self._last_state: dict[int, str | None] = {}
        self._suppressed = False

    def suppress_next(self) -> None:
        self._suppressed = True

    def observe(
        self,
        window_id: int | None,
        geom: tuple[int, int, int, int] | None,
        work_area: tuple[int, int, int, int],
        *,
        pointer_dragging: bool = False,
        other_windows: Sequence[tuple[int, tuple[int, int, int, int]]] | None = None,
    ) -> str | None:
        if window_id is None or geom is None:
            return None
        if pointer_dragging:
            return None
        preset = detect_tiled_preset(geom, work_area, tolerance=self.tolerance)
        prev = self._last_state.get(window_id)
        self._last_state[window_id] = preset
        if self._suppressed:
            self._suppressed = False
            return None
        if preset is not None and preset != prev:
            if _complementary_occupied(
                window_id, preset, work_area, other_windows, tolerance=self.tolerance
            ):
                return None
            self.on_tile(window_id, preset, work_area)
            return preset
        return None
