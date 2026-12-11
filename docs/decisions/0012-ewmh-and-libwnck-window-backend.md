# ADR 0012 — Extended X11/EWMH Window Backend

**Status:** Accepted  
**Date:** 2026-12-11

## Context

`X11WindowManager` (`platform/window_manager.py`) previously only exposed `wmctrl` window listing, activation, geometry, workspace move, and active snap. `WindowService` (`services/windows.py`) also needs workspace enumeration, monitor/work-area discovery, and active-window identity without introducing GTK dependencies into business logic.

## Decision

1. **Extend `X11WindowManager` with Standard X11 CLI Queries:**
   - `list_workspaces()` via `wmctrl -d` (parsing workspace index, current `*` flag, work area, and name).
   - `active_window_id()` via `xprop -root _NET_ACTIVE_WINDOW`.
   - `list_monitors()` via `xrandr --query` combined with `_NET_WORKAREA` / `wmctrl -d` work-area geometry.
2. **Graceful Degradation:** When `xprop` or `xrandr` is unavailable, `X11WindowManager` returns `None` or `[]` cleanly so callers fall back safely.
3. **`xfwm4` Authority Preserved:** All mutations remain explicit EWMH requests.
