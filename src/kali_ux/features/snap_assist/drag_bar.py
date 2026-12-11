"""Pure-Python top-center Snap Bar drag detector (Windows 11 style)."""

from __future__ import annotations

from kali_ux.features.snap_assist.hover_zone import Rect


def is_in_top_drag_zone(
    pointer: tuple[int, int],
    work_area: tuple[int, int, int, int],
    *,
    zone_width: int = 360,
    zone_height: int = 18,
) -> bool:
    """Return True if *pointer* is inside the top-center strip of *work_area*."""
    px, py = pointer
    wa_x, wa_y, wa_w, wa_h = work_area
    if wa_w <= 0 or wa_h <= 0:
        return False
    w = min(zone_width, max(80, wa_w // 3))
    cx = wa_x + (wa_w - w) // 2
    return cx <= px <= cx + w and wa_y <= py <= wa_y + zone_height


def top_bar_position(
    size: tuple[int, int],
    work_area: tuple[int, int, int, int],
    *,
    top_gap: int = 6,
) -> tuple[int, int]:
    """Return (x, y) centering the Snap Bar at the top of *work_area*."""
    bw, _bh = size
    wa_x, wa_y, wa_w, _wa_h = work_area
    x = wa_x + max(0, (wa_w - bw) // 2)
    return x, wa_y + top_gap


class TopDragBarTracker:
    """State tracker for dragging a window to the top-center Snap Bar."""

    def __init__(self, *, zone_width: int = 360, zone_height: int = 18):
        self.zone_width = zone_width
        self.zone_height = zone_height
        self.is_open = False
        self._was_dragging = False

    def notify_closed(self) -> None:
        self.is_open = False

    def update(
        self,
        pointer: tuple[int, int],
        dragging: bool,
        work_area: tuple[int, int, int, int],
        bar_rect: Rect | None = None,
    ) -> str:
        """Return 'show', 'hide', or 'none'."""
        px, py = pointer
        if not self.is_open:
            # Only open on an active drag entering the top-center strip.
            if dragging and is_in_top_drag_zone(
                pointer, work_area, zone_width=self.zone_width, zone_height=self.zone_height
            ):
                self.is_open = True
                self._was_dragging = True
                return "show"
            self._was_dragging = dragging
            return "none"

        # While open:
        in_bar = bar_rect is not None and bar_rect.contains(px, py, padding=10)
        in_top = is_in_top_drag_zone(
            pointer, work_area, zone_width=self.zone_width, zone_height=self.zone_height + 24
        )
        if dragging:
            self._was_dragging = True
            if not in_bar and not in_top:
                self.is_open = False
                return "hide"
            return "none"

        # Mouse released: if released outside the bar, hide immediately.
        self._was_dragging = False
        if not in_bar:
            self.is_open = False
            return "hide"
        return "none"
