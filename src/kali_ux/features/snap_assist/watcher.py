"""Opt-in xfwm4 edge-tile watcher that triggers Snap Assist on defined snap moments."""

from __future__ import annotations

from collections.abc import Sequence

from kali_ux.features.snap_assist.service import PRESETS, SnapService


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


class SnapEdgeWatcher:
    """Polls active window geometry and invokes on_tile(xid, preset, work_area) on genuine snaps."""

    def __init__(self, on_tile, *, tolerance: int = 28):
        self.on_tile = on_tile
        self.tolerance = tolerance
        self._last_state: dict[int, str | None] = {}
        self._last_geom: dict[int, tuple[int, int, int, int]] = {}
        self._suppressed = False

    def suppress_next(self) -> None:
        self._suppressed = True

    def seed_missing(
        self,
        windows: Sequence[tuple[int, tuple[int, int, int, int]]],
        work_area: tuple[int, int, int, int],
    ) -> None:
        """Record initial state for unseen windows so focusing an already-tiled window never fires."""
        for win_id, geom in windows:
            if win_id not in self._last_state:
                self._last_state[win_id] = detect_tiled_preset(
                    geom, work_area, tolerance=self.tolerance
                )
                self._last_geom[win_id] = geom

    def observe(
        self,
        window_id: int | None,
        geom: tuple[int, int, int, int] | None,
        work_area: tuple[int, int, int, int],
        *,
        pointer_dragging: bool = False,
        resize_only: bool = False,
    ) -> str | None:
        if window_id is None or geom is None:
            return None
        if pointer_dragging:
            return None

        preset = detect_tiled_preset(geom, work_area, tolerance=self.tolerance)
        if window_id not in self._last_state:
            # First observation of this window: record baseline without firing.
            self._last_state[window_id] = preset
            self._last_geom[window_id] = geom
            return None

        prev = self._last_state.get(window_id)
        prev_geom = self._last_geom.get(window_id)
        self._last_state[window_id] = preset
        self._last_geom[window_id] = geom

        if self._suppressed:
            self._suppressed = False
            return None
        if resize_only:
            return None
        if preset is not None and preset != prev and geom != prev_geom:
            self.on_tile(window_id, preset, work_area)
            return preset
        return None
