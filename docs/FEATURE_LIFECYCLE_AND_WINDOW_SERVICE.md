# Feature Spec — Shared Window Service & Feature Lifecycle Contracts

**Milestone:** 1 (Product definition & architectural foundation)  
**Modules:** `kali_ux.services.windows`, `kali_ux.core.lifecycle`, `kali_ux.core.registry`, `kali_ux.control_center.model`

## 1. Shared Window Service (`kali_ux.services.windows`)

### Goals
- Provide one GTK-free interface for window discovery, identity verification, activation, geometry requests, workspace/monitor/work-area queries, and window state queries.
- Preserve `X11WindowManager` (`wmctrl`) as the initial backend without overriding `xfwm4` authority.

### Key Types
- `WindowIdentity(window_id, pid, wm_class)` — guards against reused X11 window IDs.
- `WindowInfo` — normalized window snapshot (`window_id`, `desktop`, `pid`, `x`, `y`, `width`, `height`, `wm_class`, optional `title`, `active`, `minimized`, `maximized`).
- `WorkArea`, `MonitorInfo`, `WorkspaceInfo` — geometry/topology metadata.
- `WindowBackend` — `Protocol` implemented by `X11WindowManager` and test fakes.
- `WindowService` — wraps a `WindowBackend` and exposes `list_windows()`, `get_window()`, `verify_identity()`, `activate()`, `set_geometry()`, `snap_active()`, `set_workspace()`, `list_workspaces()`, `list_monitors()`, `work_area()`, `window_state()`, and `is_available()`.

### Consumers
- `SnapService` (`features/snap_assist/service.py`)
- `LayoutMemory` (`features/layout_memory/service.py`)

## 2. Feature Lifecycle Contract (`kali_ux.core.lifecycle`)

### Five-State Model
Every feature reports five independent axes via `FeatureState`:
1. `implemented`: code exists (`status != "planned"`).
2. `available`: platform capabilities satisfy `feature.requires`.
3. `enabled`: user preference in config is `true`.
4. `running`: background service/process is currently active (`False` for on-demand features).
5. `healthy`: service/handler is operating without detected error.

### Lifecycle Operations
`FeatureLifecycleManager` coordinates registered `FeatureLifecycleHandler` owners:
- `start(key, ...)`: refuses if not implemented, unavailable, or disabled; delegates to handler.
- `stop(key, ...)`: stops the owned service cleanly.
- `status(key, ...)`: queries handler `(running, healthy, detail)` and builds `FeatureState`.
- `recover(key, ...)`: stops/reaps if needed and restarts an enabled, available feature.
- `shutdown_all()`: stops all running handlers on application exit.

### Built-in Handlers
- `OnDemandLifecycleHandler`: default for stateless/on-demand features (`snap_assist`, `layout_memory`, `launcher`, `quick_panel`, `window_overview`, `window_peek`).
- `ProcessLifecycleHandler`: wraps supervised child processes (e.g., `SwipeSwitchProcess` owned by `control_center`).
