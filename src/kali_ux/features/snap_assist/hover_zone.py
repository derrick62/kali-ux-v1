"""Pure-Python geometry and dwell/grace state machine for Snap Hover Flyout.

No GTK or wall-clock imports are permitted in this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    def contains(self, px: int, py: int, *, padding: int = 0) -> bool:
        return (
            self.x - padding <= px <= self.right + padding
            and self.y - padding <= py <= self.bottom + padding
        )


@dataclass(frozen=True)
class ButtonMetrics:
    """Theme calibration for xfwm4 titlebar buttons."""

    width: int | None = None
    spacing: int = 0
    edge_inset: int = 4
    center_from_right: int | None = None
    padding: int = 3


@dataclass(frozen=True)
class WindowCandidate:
    """Window geometry snapshot ordered top-to-bottom in the stacking order."""

    window_id: int
    frame: Rect
    client: Rect
    can_maximize: bool = True
    is_csd: bool = False


@dataclass(frozen=True)
class HoverTarget:
    """Resolved maximize-button target for the window currently under the pointer."""

    window_id: int
    frame: Rect
    button: Rect


class Signal(str, Enum):
    NONE = "none"
    SHOW = "show"
    HIDE = "hide"


def maximize_button_rect(
    frame: Rect,
    titlebar_h: int,
    layout: str = "O|HMC",
    metrics: ButtonMetrics | None = None,
) -> Rect | None:
    """Compute the maximize button hit box from frame geometry and xfwm4 button_layout."""
    if titlebar_h <= 0 or frame.width <= 0:
        return None
    m = metrics or ButtonMetrics()
    btn_w = max(8, m.width if m.width is not None else titlebar_h)
    btn_h = max(8, titlebar_h)

    if m.center_from_right is not None:
        cx = frame.right - m.center_from_right
        return Rect(cx - btn_w // 2, frame.y, btn_w, btn_h)

    left_group, _, right_group = layout.partition("|")
    if "M" in right_group:
        # Right group is ordered left-to-right; index from right edge
        idx_from_right = len(right_group) - 1 - right_group.index("M")
        bx = frame.right - m.edge_inset - btn_w - idx_from_right * (btn_w + m.spacing)
        return Rect(bx, frame.y, btn_w, btn_h)
    if "M" in left_group:
        idx_from_left = left_group.index("M")
        bx = frame.x + m.edge_inset + idx_from_left * (btn_w + m.spacing)
        return Rect(bx, frame.y, btn_w, btn_h)
    return None


def pick_target(
    pointer: tuple[int, int],
    windows_top_first: list[WindowCandidate],
    layout: str = "O|HMC",
    metrics: ButtonMetrics | None = None,
) -> HoverTarget | None:
    """Find the topmost window owning *pointer* and return its maximize button target."""
    px, py = pointer
    for win in windows_top_first:
        if not win.frame.contains(px, py):
            continue
        # Topmost window containing the pointer owns it (occludes windows behind).
        if win.is_csd or not win.can_maximize:
            return None
        titlebar_h = win.client.y - win.frame.y
        if titlebar_h <= 0:
            return None
        btn = maximize_button_rect(win.frame, titlebar_h, layout, metrics)
        if btn is None:
            return None
        pad = (metrics or ButtonMetrics()).padding
        if not btn.contains(px, py, padding=pad):
            return None
        return HoverTarget(window_id=win.window_id, frame=win.frame, button=btn)
    return None


def flyout_position(
    button: Rect,
    size: tuple[int, int],
    workarea: Rect,
    gap: int = 6,
) -> tuple[int, int]:
    """Center the flyout beneath *button* and clamp inside *workarea*."""
    fw, fh = size
    cx = button.x + button.width // 2 - fw // 2
    cy = button.bottom + gap
    min_x = workarea.x
    max_x = max(workarea.x, workarea.right - fw)
    min_y = workarea.y
    max_y = max(workarea.y, workarea.bottom - fh)
    return max(min_x, min(max_x, cx)), max(min_y, min(max_y, cy))


class HoverIntent:
    """Idle -> Dwell -> Open state machine with grace corridor and re-arm guard."""

    def __init__(
        self,
        *,
        dwell_ms: int = 450,
        grace_ms: int = 300,
        hit_padding: int = 3,
    ):
        self.dwell_ms = dwell_ms
        self.grace_ms = grace_ms
        self.hit_padding = hit_padding

        self._phase = "idle"
        self._dwell_start_ms: int | None = None
        self._target: HoverTarget | None = None
        self._outside_since_ms: int | None = None
        self._needs_rearm = False

    @property
    def phase(self) -> str:
        return self._phase

    @property
    def target(self) -> HoverTarget | None:
        return self._target

    @property
    def active(self) -> bool:
        return self._phase != "idle" or self._needs_rearm

    def notify_closed(self) -> None:
        """Called when the flyout closes externally (zone picked or window closed)."""
        self._phase = "idle"
        self._dwell_start_ms = None
        self._outside_since_ms = None
        self._needs_rearm = True

    def _in_safe_union(
        self, pointer: tuple[int, int], flyout_rect: Rect | None
    ) -> bool:
        px, py = pointer
        if self._target is None:
            return False
        btn = self._target.button
        if btn.contains(px, py, padding=self.hit_padding):
            return True
        if flyout_rect is None:
            return False
        if flyout_rect.contains(px, py):
            return True
        # Travel corridor spanning horizontal extent of both between button bottom and flyout top
        corr_x = min(btn.x, flyout_rect.x)
        corr_r = max(btn.right, flyout_rect.right)
        corr_y = min(btn.bottom, flyout_rect.y)
        corr_b = max(btn.bottom, flyout_rect.y)
        corridor = Rect(corr_x, corr_y, max(0, corr_r - corr_x), max(0, corr_b - corr_y))
        return corridor.contains(px, py)

    def update(
        self,
        now_ms: int,
        pointer: tuple[int, int],
        target: HoverTarget | None,
        flyout_rect: Rect | None = None,
    ) -> Signal:
        px, py = pointer

        if self._phase == "open":
            if self._in_safe_union(pointer, flyout_rect):
                self._outside_since_ms = None
                return Signal.NONE
            if self._outside_since_ms is None:
                self._outside_since_ms = now_ms
                return Signal.NONE
            if now_ms - self._outside_since_ms >= self.grace_ms:
                self._phase = "idle"
                self._target = None
                self._outside_since_ms = None
                return Signal.HIDE
            return Signal.NONE

        in_button = target is not None and target.button.contains(
            px, py, padding=self.hit_padding
        )

        if self._needs_rearm:
            if not in_button:
                self._needs_rearm = False
                self._target = None
            return Signal.NONE

        if self._phase == "idle":
            if in_button and target is not None:
                self._phase = "dwell"
                self._dwell_start_ms = now_ms
                self._target = target
            return Signal.NONE

        # Dwell phase
        if (
            not in_button
            or target is None
            or self._target is None
            or target.window_id != self._target.window_id
            or target.frame != self._target.frame
        ):
            self._phase = "idle"
            self._dwell_start_ms = None
            self._target = None
            return Signal.NONE

        if self._dwell_start_ms is not None and now_ms - self._dwell_start_ms >= self.dwell_ms:
            self._phase = "open"
            self._dwell_start_ms = None
            self._outside_since_ms = None
            return Signal.SHOW

        return Signal.NONE
