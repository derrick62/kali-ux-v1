"""Windows 11-style top-center Snap Bar state machine (GTK-free)."""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    def contains(self, px: int, py: int, pad: int = 0) -> bool:
        return (
            self.x - pad <= px <= self.x + self.width + pad
            and self.y - pad <= py <= self.y + self.height + pad
        )


def is_in_top_drag_zone(
    pointer: tuple[int, int],
    work_area: tuple[int, int, int, int],
    *,
    top_band_px: int = 24,
    center_ratio: float = 0.50,
) -> bool:
    """Return True if *pointer* is inside the top-center Snap Bar trigger zone."""
    px, py = pointer
    wa_x, wa_y, wa_w, wa_h = work_area
    if wa_w <= 0 or wa_h <= 0:
        return False
    band_w = round(wa_w * center_ratio)
    band_x = wa_x + (wa_w - band_w) // 2
    return (
        band_x <= px <= band_x + band_w
        and wa_y <= py <= wa_y + top_band_px
    )


def top_bar_position(
    bar_size: tuple[int, int],
    work_area: tuple[int, int, int, int],
    *,
    top_margin: int = 6,
) -> tuple[int, int]:
    """Return (x, y) centering the Snap Bar horizontally at the top of *work_area*."""
    bw, bh = bar_size
    wa_x, wa_y, wa_w, wa_h = work_area
    x = wa_x + max(0, (wa_w - bw) // 2)
    y = min(wa_y + max(0, wa_h - bh), wa_y + top_margin)
    return x, y


class TopDragBarTracker:
    """Tracks window-drag dwell near the top-center edge and drop-on-bar release."""

    def __init__(
        self,
        *,
        top_band_px: int = 24,
        center_ratio: float = 0.50,
        dwell_ms: int = 150,
    ):
        self.top_band_px = top_band_px
        self.center_ratio = center_ratio
        self.dwell_ms = dwell_ms
        self._open = False
        self._dwell_start_ms: int | None = None

    @property
    def is_open(self) -> bool:
        return self._open

    def notify_closed(self) -> None:
        self._open = False
        self._dwell_start_ms = None

    def update(
        self,
        pointer: tuple[int, int],
        dragging: bool,
        work_area: tuple[int, int, int, int],
        bar_rect: Rect | None = None,
        *,
        window_moved: bool = True,
        now_ms: int | None = None,
    ) -> str:
        """Return 'show', 'drop', 'hide', or 'none'."""
        ts = int(time.monotonic() * 1000) if now_ms is None else now_ms
        if not self._open:
            if (
                dragging
                and window_moved
                and is_in_top_drag_zone(
                    pointer,
                    work_area,
                    top_band_px=self.top_band_px,
                    center_ratio=self.center_ratio,
                )
            ):
                if self.dwell_ms <= 0:
                    self._open = True
                    self._dwell_start_ms = None
                    return "show"
                if self._dwell_start_ms is None:
                    self._dwell_start_ms = ts
                    return "none"
                if ts - self._dwell_start_ms >= self.dwell_ms:
                    self._open = True
                    self._dwell_start_ms = None
                    return "show"
                return "none"
            self._dwell_start_ms = None
            return "none"

        if dragging:
            return "none"

        self._open = False
        self._dwell_start_ms = None
        if bar_rect is not None and bar_rect.contains(*pointer, pad=4):
            return "drop"
        return "hide"
