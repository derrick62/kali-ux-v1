# ADR 0010 — Shared Window-Service Interface and Feature-Lifecycle Contract

**Status:** Accepted  
**Date:** 2026-12-11

## Context

In `0.3.0-alpha.6`, window operations were split between `X11WindowManager` (`wmctrl`) and `libwnck`, with no shared window-service abstraction. At the same time, `ControlCenterModel` tracked `implemented`, `available`, and `enabled`, while `running` and `healthy` were handled ad hoc (only `SwipeSwitchProcess` had explicit process supervision).

## Decision

1. **Shared Window-Service Interface (`services/windows.py`):**
   - Introduce `WindowService` and `WindowBackend` (a narrow `Protocol`) covering discovery, identity verification (`WindowIdentity`), activation, geometry requests, workspace/monitor/work-area queries, and state queries.
   - Keep `X11WindowManager` (`platform/window_manager.py`) as the default `wmctrl`-backed backend so existing features (`SnapService`, `LayoutMemory`, `SwipeSwitch`) continue to work unchanged and `xfwm4` remains authoritative.
   - Keep `services/windows.py` completely free of GTK imports.

2. **Feature-Lifecycle Contract (`core/lifecycle.py`):**
   - Introduce `FeatureState` with five independent boolean axes: `implemented`, `available`, `enabled`, `running`, `healthy`, plus `owner` and `detail`.
   - Introduce `FeatureLifecycleHandler` (`start`, `stop`, `status`, `recover`), `OnDemandLifecycleHandler`, `ProcessLifecycleHandler`, and `FeatureLifecycleManager` (including `shutdown_all()`).
   - Wire `core/registry.py` (`lifecycle_mode`, `build_default_lifecycle_manager()`), `control_center/model.py` (`ControlCenterModel`), and `ui/app.py` (`window_switcher` registration) to consume the contract.

## Consequences

- `enabled` and `running` are never conflated in `ControlCenterModel` or `diagnostics/report.py`.
- Both contracts are unit-tested without a GTK display server or live X11 session.
- Replacing or augmenting `wmctrl` with `libwnck`/EWMH in a future ADR can happen behind `WindowBackend` without rewriting feature services.
