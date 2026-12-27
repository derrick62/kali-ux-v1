# Kali UX — Product Specification

**Document status:** Baseline v1.2 (`0.4.0`)  
**Date:** 2026-12-27  
**Authority:** Product scope and user-visible behaviour. Architecture explains how; implementation status explains what exists.

## 1. Vision

Kali UX provides a coherent collection of desktop interactions that make Kali Linux XFCE feel more polished and efficient for everyday use. It draws inspiration from useful Windows 11 experiences without attempting to reproduce Windows wholesale or override Linux desktop conventions.

The suite feels like one thoughtfully designed product rather than unrelated scripts. Its features are useful individually and become more coherent through shared configuration, visual language, diagnostics, and carefully coordinated platform integration.

## 2. Problem and opportunity

Many desktop conveniences are distributed across window-manager settings, panel plugins, shortcuts, external gesture tools, and individual applications. Kali UX brings selected high-value interactions together while continuing to rely on XFCE, `xfwm4`, Thunar, and standard XDG/GIO services for the work they already perform well.

The opportunity is not to replace XFCE. It is to add carefully scoped interaction layers where a clear user benefit exists.

## 3. Initial user and environment

The target user is a Kali Linux desktop user who wants fluid window/workspace navigation, modern window tiling, and a clean tabbed file explorer on XFCE.

The supported desktop target is Kali Linux / Debian / Ubuntu running XFCE, `xfwm4`, and X11.

## 4. Product goals

- Make common desktop actions quicker and easier to discover.
- Preserve user control over features and system changes.
- Reuse native XFCE/X11/GIO capabilities where practical.
- Provide consistent interaction and visual behaviour across suite features.
- Keep the system responsive, stable, auditable, and maintainable.
- Make installation, configuration, diagnostics, and removal predictable.

## 5. Non-goals

- Replacing XFCE, `xfwm4`, Thunar, `xfdesktop`, the compositor, panel, or session manager.
- Supporting Wayland compositors in the X11 baseline.
- Shipping a large collection of unrelated system-tweaking scripts.
- Requiring root for normal graphical operation.
- Silently rewriting touchpad configuration, default applications, or existing gesture services.
- Collecting telemetry or transmitting user activity.
- Building a general-purpose third-party plugin marketplace or microservice platform.

## 6. Platform contract

| Concern | Decision |
|---|---|
| OS | Kali Linux / Debian / Ubuntu |
| Desktop | XFCE |
| Window manager | `xfwm4` |
| Display protocol | X11 |
| Language | Python 3 (3.10+) |
| GUI | GTK 3 / PyGObject |
| Window/workspace access | X11/EWMH (`wmctrl`, `xprop`), `libwnck`, `GdkX11` |
| Filesystem & desktop integration | GIO / GVfs / XDG |
| Runtime | User session, unprivileged |
| Configuration | XDG-compliant user configuration |
| Distribution | Native Debian package (`.deb`) |

## 7. Feature scope

The suite's active feature set consists of:

- **Window navigation:** SwipeSwitch (`window_switcher`), Task View (`window_overview`), and Window Peek (`window_peek`).
- **Window arrangement:** Snap Assist (`snap_assist`).
- **File browsing:** Kali UX Files (`files`).
- **Input coordination:** Shared gesture routing and conflict detection (`gesture_control`).
- **Administration:** Control Center (`ui/`, `control_center/`) and read-only Diagnostics (`diagnostics/`).

Detailed requirements and statuses are maintained in [FEATURES.md](FEATURES.md) and [FILES_EXPERIENCE.md](FILES_EXPERIENCE.md).

## 8. SwipeSwitch product requirements

The agreed gesture contract is:

| Gesture | Required behaviour |
|---|---|
| Three fingers left | Next window |
| Three fingers right | Previous window |
| Three fingers down | Show Desktop |
| Three fingers up with a valid Show Desktop snapshot | Restore the previously visible windows |
| Three fingers up without a valid snapshot | Open Task View |
| Four fingers left | Next workspace |
| Four fingers right | Previous workspace |

### Window switcher behaviour

- Use most-recently-used ordering by default.
- Default scope is the current workspace plus sticky windows.
- Include eligible minimized windows in the switcher.
- Exclude desktop windows, panels, docks, splash windows, skip-taskbar windows, and the switcher's own overlay.
- Continuous horizontal gestures reveal the overlay, move selection, and activate on release; quick flicks switch directly.
- Restore/unminimize a selected minimized window before activation and handle windows closing mid-gesture safely.

### Show Desktop and restoration

Show Desktop preserves a snapshot of the windows that were visible before the action. Windows already minimized remain minimized after restoration. Repeated down gestures do not overwrite a valid snapshot, and restoration reconciles safely if windows closed or opened in the meantime.

### Task View

Task View is a distinct full-screen window overview grid with type-to-filter search, workspace pills, arrow-key/Enter selection, pointer activation, `×` close buttons, and Escape dismissal. Three-finger up opens Task View when no valid Show Desktop snapshot exists.

### Workspace navigation

Four-finger horizontal gestures navigate XFCE workspaces, respecting workspace boundaries (with optional wrap configuration).

### Gesture ownership and conflicts

Existing services such as `libinput-gestures`, Touchégg, Fusuma, or Gebaar are detected through read-only inspection and reported to the user. Kali UX never silently edits or disables another service.

## 9. Other feature requirements

### Snap Assist
Offer discoverable multi-pane layouts (`Super+Z` Snap Layout Picker, top-center Snap Bar, edge-drop Snap Assist overlay) and native `xfwm4` `Super+Arrow` tiling. Prefer standards-compliant X11/EWMH geometry requests and CSD frame-extent compensation without fighting `xfwm4`.

### Window Peek
Capture best-effort local foreign-window thumbnails lazily with X11 error trapping, blank-frame rejection, and short-lived in-memory caching. Fall back gracefully to application icons; never persist previews to disk.

### Kali UX Files
Provide a Windows 11-inspired tabbed GTK3/GIO file explorer (`kali-ux files`) with Home (Quick Access synced with GTK bookmarks, toggleable Recent Files, ejectable volumes), breadcrumb + `Ctrl+L` address bar, per-folder scroll memory & Back/Up subfolder focus, live `Ctrl+F` search, Detailed List & compact Icons Grid views, rubber-band multi-selection, drag-and-drop, X11 clipboard interop with Thunar, async GIO operations with a built-in Transfer Card, native archive compress/extract, cursor-anchored context menus with side-opening Open With / New / Send To, Set Default App dialog, 3-tab Properties (`chmod +x`, SHA-256/MD5 checksums), and Details pane. Coexists cleanly with Thunar: default file manager (`inode/directory`) and `Super+E` shortcut are strictly opt-in, and `Super+E` falls back automatically to Thunar whenever Kali UX Files is unavailable or not set as default. See [FILES_EXPERIENCE.md](FILES_EXPERIENCE.md) for the complete specification.

### Control Center and Diagnostics
Provide one theme-aware GTK3 window (`kali-ux gui`) to manage SwipeSwitch, Snap Assist, Kali UX Files, and read-only Diagnostics, with remembered window geometry and explicit opt-in controls. Diagnostics must redact sensitive data and never include raw input streams.

## 10. Quality attributes

- **Reliability:** features fail safely and do not strand the desktop in a broken state.
- **Responsiveness:** overlays and file operations stay off the GTK main thread where work can block.
- **Resource discipline:** idle CPU and memory usage remain low; expensive work is bounded.
- **Compatibility:** supported versions and limitations are explicit.
- **Security:** least privilege, no root execution, no unrequested network access, safe archive extraction (zip-slip protection).
- **Privacy:** no telemetry; sensitive local data is minimized and user-controllable.
- **Accessibility:** keyboard operation, visible focus, readable contrast, and reduced-motion support.
- **Maintainability:** clear module boundaries, automated tests, documentation, and traceable decisions.

## 11. Release scope (`0.4.0`)

The `0.4.0` release covers the focused, integrated suite: **SwipeSwitch**, **Task View**, **Window Peek**, **Snap Assist**, **Kali UX Files**, **Control Center**, and **Diagnostics**, packaged as `kali-ux_0.4.0_all.deb`.

## 12. Change control

Changes to this specification require:
- Updating its version/date.
- Recording the rationale in an ADR or change log.
- Identifying affected features, architecture, and tests.
- Keeping documentation aligned strictly with available features.
