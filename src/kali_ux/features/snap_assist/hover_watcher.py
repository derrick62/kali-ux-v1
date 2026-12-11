"""GTK 3 and libwnck glue for the Snap Hover Flyout."""

from __future__ import annotations

import logging
import time

from kali_ux.features.snap_assist.hover_zone import (
    ButtonMetrics,
    HoverIntent,
    Rect,
    Signal,
    WindowCandidate,
    flyout_position,
    maximize_button_rect,
    pick_target,
)
from kali_ux.platform.commands import run_command

log = logging.getLogger(__name__)


def configure_flyout_window(window, Gdk) -> None:
    """Apply non-focus-stealing flags so the hovered titlebar never flickers."""
    window.set_decorated(False)
    window.set_keep_above(True)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.set_accept_focus(False)
    window.set_focus_on_map(False)
    window.set_type_hint(Gdk.WindowTypeHint.DOCK)


class GtkWindowFlyout:
    """Adapts any Gtk.Window (e.g. SnapLayoutPicker) to the watcher handle protocol."""

    def __init__(self, window, *, on_close=None):
        self.window = window
        self._on_close = on_close

    def rect(self) -> Rect:
        x, y = self.window.get_position()
        w, h = self.window.get_size()
        return Rect(int(x), int(y), int(w), int(h))

    def close(self) -> None:
        if self._on_close is not None:
            self._on_close()
        else:
            self.window.hide()


def read_xfwm4_button_layout() -> str:
    res = run_command(["xfconf-query", "-c", "xfwm4", "-p", "/general/button_layout"])
    if res.available and res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    return "O|HMC"


def build_window_stack(Wnck, screen) -> list[WindowCandidate]:
    """Return eligible windows ordered top-to-bottom in stacking order."""
    if screen is None:
        return []
    screen.force_update()
    active_ws = screen.get_active_workspace()
    stacked = list(screen.get_windows_stacked() or [])
    # get_windows_stacked() is bottom-to-top; reverse for topmost-first.
    candidates: list[WindowCandidate] = []
    for win in reversed(stacked):
        try:
            if win.get_window_type() != Wnck.WindowType.NORMAL:
                continue
            if win.is_minimized() or win.is_skip_tasklist():
                continue
            if active_ws is not None and not win.is_on_workspace(active_ws):
                continue
            fx, fy, fw, fh = win.get_geometry()
            cx, cy, cw, ch = win.get_client_window_geometry()
            actions = win.get_actions()
            can_max = bool(actions & Wnck.WindowActions.MAXIMIZE)
            candidates.append(
                WindowCandidate(
                    window_id=int(win.get_xid()),
                    frame=Rect(int(fx), int(fy), int(fw), int(fh)),
                    client=Rect(int(cx), int(cy), int(cw), int(ch)),
                    can_maximize=can_max,
                    is_csd=(int(cy) - int(fy)) <= 0,
                )
            )
        except Exception:
            log.debug("Skipping window in hover stack", exc_info=True)
    return candidates


class SnapButtonHoverWatcher:
    """Polls pointer position and opens/closes the Snap Layouts flyout on dwell."""

    def __init__(
        self,
        Gtk,
        Gdk,
        GLib,
        Wnck,
        flyout_factory,
        *,
        metrics: ButtonMetrics | None = None,
        intent: HoverIntent | None = None,
        poll_ms: int = 80,
        gap: int = 6,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GLib = GLib
        self.Wnck = Wnck
        self.flyout_factory = flyout_factory
        self.metrics = metrics or ButtonMetrics()
        self.intent = intent or HoverIntent()
        self.poll_ms = poll_ms
        self.gap = gap

        self.layout = read_xfwm4_button_layout()
        self._timer_id: int | None = None
        self._flyout = None
        self._last_pointer: tuple[int, int] | None = None

    def start(self) -> None:
        if self._timer_id is None:
            self._timer_id = self.GLib.timeout_add(self.poll_ms, self._tick)

    def stop(self) -> None:
        if self._timer_id is not None:
            self.GLib.source_remove(self._timer_id)
            self._timer_id = None
        self._close_flyout()

    def notify_flyout_closed(self) -> None:
        self._flyout = None
        self.intent.notify_closed()

    def _pointer_pos(self) -> tuple[int, int] | None:
        display = self.Gdk.Display.get_default()
        if display is None:
            return None
        seat = display.get_default_seat()
        pointer = seat.get_pointer() if seat else None
        if pointer is None:
            return None
        _screen, px, py = pointer.get_position()
        return int(px), int(py)

    def _monitor_workarea(self, px: int, py: int) -> Rect:
        display = self.Gdk.Display.get_default()
        monitor = display.get_monitor_at_point(px, py) if display else None
        if monitor is None and display is not None:
            monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is None:
            return Rect(0, 0, 1920, 1080)
        rect = (
            monitor.get_workarea()
            if hasattr(monitor, "get_workarea")
            else monitor.get_geometry()
        )
        return Rect(int(rect.x), int(rect.y), int(rect.width), int(rect.height))

    def _close_flyout(self) -> None:
        if self._flyout is not None:
            flyout = self._flyout
            self._flyout = None
            flyout.close()

    def _tick(self) -> bool:
        pointer = self._pointer_pos()
        if pointer is None:
            return True
        if pointer == self._last_pointer and not self.intent.active:
            return True
        self._last_pointer = pointer

        screen = self.Wnck.Screen.get_default()
        target = None
        if self.intent.phase != "open":
            stack = build_window_stack(self.Wnck, screen)
            target = pick_target(pointer, stack, self.layout, self.metrics)

        flyout_rect = self._flyout.rect() if self._flyout is not None else None
        now_ms = int(time.monotonic() * 1000)
        signal = self.intent.update(now_ms, pointer, target, flyout_rect)

        if signal == Signal.SHOW and self.intent.target is not None:
            workarea = self._monitor_workarea(*pointer)
            self._flyout = self.flyout_factory(
                self.intent.target,
                workarea,
                self.gap,
                self.notify_flyout_closed,
            )
        elif signal == Signal.HIDE:
            self._close_flyout()
        return True


def calibrate(delay_s: float = 3.0) -> int:
    """Measure the maximize button position under the pointer for theme calibration."""
    from kali_ux.platform.gtk import load_gtk3

    Gdk, _GLib, _Gtk, _Pango, Wnck = load_gtk3()
    print(f"Rest the pointer on the center of a window's maximize button ({delay_s:.0f}s)...")
    time.sleep(delay_s)

    display = Gdk.Display.get_default()
    pointer = display.get_default_seat().get_pointer()
    _screen, px, py = pointer.get_position()
    px, py = int(px), int(py)

    layout = read_xfwm4_button_layout()
    screen = Wnck.Screen.get_default()
    stack = build_window_stack(Wnck, screen)
    owner = next((w for w in stack if w.frame.contains(px, py)), None)
    if owner is None:
        print("No eligible server-side decorated window found under pointer.")
        return 1
    titlebar_h = owner.client.y - owner.frame.y
    derived = maximize_button_rect(owner.frame, titlebar_h, layout)
    center_from_right = owner.frame.right - px
    print(f"xfwm4 button_layout: {layout}")
    print(f"Titlebar height:     {titlebar_h}px")
    print(f"Derived button rect: {derived}")
    print(f"center_from_right:   {center_from_right}  (set ButtonMetrics.center_from_right={center_from_right})")
    return 0
