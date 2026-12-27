# Kali UX — Architecture Specification

**Baseline:** `0.4.0`  
**Initial platform:** Kali Linux / XFCE / X11  
**Window manager:** `xfwm4` remains authoritative

## Architectural approach

Kali UX is a modular desktop enhancement suite implemented as a user-session Python application. It is not a set of unrelated utilities, a microservices system, or a replacement window manager. Shared capabilities are implemented once and exposed through narrow interfaces; features own their own use cases and presentation.

The Control Center is the management surface. It does not own feature logic or directly implement every feature.

## Runtime layers

```text
GTK3 Control Center / overlays / Kali UX Files window
                        |
                  UI page builders
                        |
             Feature services/controllers
                        |
            Shared core + service contracts
                        |
Platform adapters (X11 / GTK / GIO / xfconf / libinput)
                        |
                  XFCE / xfwm4 / X11
```

### UI orchestration and pages

`ui/app.py` owns Control Center startup, shared service instances, navigation (**SwipeSwitch**, **Snap Assist**, **Files**, **Diagnostics**, **About**), callbacks, window geometry persistence (`ui/window_state.py`), and shutdown. Page construction is separated under `ui/pages/` (`settings.py`, `windows.py`, `files.py`). GTK widgets are created and mutated on the GTK main thread. Long-running or blocking operations run off the main thread and deliver updates through `GLib.idle_add`.

### Feature modules

Features own user-visible behavior: **SwipeSwitch** (`window_switcher`), **Task View** (`window_overview`), **Window Peek** (`window_peek`), **Snap Assist** (`snap_assist`), and **Kali UX Files** (`files`), supported by shared **Gesture Control** infrastructure (`gesture_control`). A feature must not reach into another feature's private implementation when a shared service or platform adapter exists.

### Shared core

- Configuration discovery, validation, and atomic persistence (`core/config.py`).
- XDG paths and user-level data boundaries (`core/paths.py`).
- Static feature registry and five-state lifecycle manager (`core/registry.py`, `core/lifecycle.py`, `core/events.py`).
- Design tokens and theme-aware CSS helpers (`design/tokens.py`).
- Read-only diagnostics (`diagnostics/report.py`).

Feature preference, implementation maturity, runtime availability, and actual process state are distinct concepts. Enabling a preference does not silently start a daemon, change default applications, or take ownership of an input device. SwipeSwitch and the Snap Assist watcher start only through an explicit command, button, or opt-in login autostart toggle.

## Shared platform adapters & services

### Window manager & WindowService

`platform/window_manager.py` defines `X11WindowManager` and `WindowGeometry`, wrapped by `services/windows.py` (`WindowService`). Snap Assist uses this shared service for `wmctrl`/`xprop` geometry requests, work-area detection, and CSD frame-extent compensation. The adapter sends requests; it does not claim to own window geometry. `xfwm4` remains authoritative and may constrain or reject a request.

`libwnck` remains the discovery and activation interface used by SwipeSwitch and Task View. Window activation resolves selected XIDs against the current live window list before attempting activation.

### Gesture input and action routing

```text
Touchpad device
      |
libinput debug-events listener (explicit start)
      |
Normalized GestureEvent
      |
GestureInputService (one listener owner, event fan-out)
      |
SwipeSwitch GestureRecognizer
      |
GestureActionRouter (one handler per recognized action)
      |
SwipeSwitchController
      |
Window / workspace / desktop service + GTK overlay
```

The current provider uses `libinput debug-events`, checked for device readability before startup. Kali UX never elevates itself or changes group membership/device permissions automatically.

Other known gesture handlers (`touchegg`, `libinput-gestures`, `fusuma`, `gebaar`) are detected through read-only process and autostart inspection. Detection is advisory only; no other service is stopped or rewritten.

### Window previews (Window Peek)

`features/window_switcher/engine/thumbs.py` and `features/window_peek/` use GdkX11 foreign-window support and `Gdk.pixbuf_get_from_window` with `HYPER` scaling to obtain best-effort local snapshots. Previews are captured lazily, one per GLib idle tick, with X11 error trapping and blank-frame rejection. Failed captures fall back to application icons. Previews are cached briefly in memory only and never persisted to disk.

### File browsing (Kali UX Files)

`features/files/` is an on-demand standalone GTK3/GIO application (`kali-ux files`). Its architecture separates pure domain models (`model.py`, `operations.py`, `home.py`, `fallback.py`, `archives.py`) from GIO/GVfs backends (`gio_backend.py`, `metadata.py`), opt-in desktop integration (`integration.py`), and GTK3 presentation (`views.py`).

- Directory enumeration, thumbnails, checksums, archive compress/extract, and file mutations run asynchronously off the GTK main thread with progress reporting and cancellation.
- GIO/GVfs, XDG desktop integration, Trash, GTK bookmarks (`~/.config/gtk-3.0/bookmarks`), and mounted-volume services remain authoritative.
- Coexists cleanly with Thunar and `xfdesktop`: setting Kali UX Files as the `inode/directory` default or binding `Super+E` is strictly opt-in and reversible, and `Super+E` falls back automatically to Thunar if Kali UX Files is unavailable or not set as default.

## Package map

```text
src/kali_ux/
  cli.py                      CLI entry point (status, init, features, snap, swipeswitch, gui, files)
  core/                       config, paths, events, lifecycle, registry
  platform/                   capabilities, commands, gtk, window_manager
  services/                   windows, shortcuts, notifications
  design/                     tokens and shared styling helpers
  control_center/             preference/availability model and application controller
  diagnostics/                read-only platform & gesture-conflict reporting
  ui/
    app.py                    Control Center Gtk.Application orchestration and lifecycle
    window_state.py           remembered window size & position persistence
    pages/                    settings.py (SwipeSwitch, Diagnostics, About), windows.py (Snap Assist), files.py (Files)
  features/
    gesture_control/          shared input service, action router, conflicts
    window_switcher/          integrated SwipeSwitch engine, process supervisor, autostart
    window_overview/          Task View feature boundary
    window_peek/              X11 preview capability
    snap_assist/              presets, Snap Layouts, top-center Snap Bar, edge watcher, overlay
    files/                    Kali UX Files (model, GIO backend, operations, archives, metadata, home, fallback, integration, GTK3 views)
```

## Threading and lifecycle

- GTK operations run on the GTK main thread.
- Gesture input is read by one listener worker/subprocess; normalized events cross to GTK via `GLib.idle_add`.
- Kali UX Files runs directory enumeration, file transfers, archive operations, thumbnail loading, and checksum computation asynchronously off the GTK main thread.
- Listener shutdown is explicit on SIGINT/SIGTERM and normal GTK exit.
- SwipeSwitch and Snap Assist watchers started by the Control Center are managed cleanly and never installed as autostart items without explicit user opt-in.

## Configuration and filesystem

Follow XDG Base Directory conventions (`~/.config/kali-ux`, `~/.config/swipeswitch`, `~/.local/share/kali-ux`, `~/.cache/kali-ux`). Persistent config files are written atomically with owner-only (`0600`) permissions.

## Known architectural limits

- The gesture provider relies on `libinput debug-events` and requires read access to `/dev/input/event*` (e.g., `input` group membership).
- Window management and preview operations are X11-specific (`xfwm4` / `libwnck` / `wmctrl`); Wayland is not supported.
- GTK3 is used for XFCE compatibility.
- Debian packaging (`.deb`) is built locally via `./scripts/build-deb.sh`; a signed APT repository is not yet published.
