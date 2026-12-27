# Kali UX — Project State and Source of Truth

> **This file is the control document.** Every development session begins by reading it and ends by updating it.
> If anything in this file conflicts with another document, this file is authoritative for *current position*;
> the product specification and architecture docs are authoritative for *intent*.
> Last updated: 2026-12-27

---

## 1. Project identity

| Field | Value |
|---|---|
| Product | Kali UX — modular desktop-experience suite for Kali Linux |
| Repository | `derrick62/kali-ux-v1` |
| Current version | `0.4.0` |
| Platform contract | Kali Linux / Debian / Ubuntu · XFCE · `xfwm4` · X11 · Python 3.10+ · GTK3/PyGObject/GIO |
| Automated test suite | **173 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest -q`) |
| Distribution package | Native `.deb` (`dist/kali-ux_0.4.0_all.deb`; prior baseline `dist/kali-ux_0.3.0~b1_all.deb` retained) |

---

## 2. Active product surface (only available features)

Kali UX is **one coordinated desktop layer** for Kali XFCE/X11. It does not replace XFCE, `xfwm4`, Thunar, `xfdesktop`, the compositor, or the panel.

**Five registered user-facing features (`src/kali_ux/core/registry.py`):**
1. **SwipeSwitch (`window_switcher`)** — 3- and 4-finger touchpad MRU window switching, Show Desktop snapshot/restore, workspace switching, PID tracking, and opt-in login autostart.
2. **Task View (`window_overview`)** — Full-screen window overview grid with live search, workspace pills, keyboard navigation, lazy previews, and per-card `×` close buttons.
3. **Window Peek (`window_peek`)** — Best-effort GdkX11 foreign-window thumbnails with `HYPER` scaling, X11 error trapping, blank-frame rejection, and in-memory cache.
4. **Snap Assist (`snap_assist`)** — 8 half/quarter presets, 6 screen-adaptive multi-pane Snap Layouts (`Super+Z`), top-center Snap Bar (`150ms` dwell + drop-on-pane), `xfwm4` edge-drop watcher (`kali-ux snap --watch`), `SnapAssistOverlay`, native `Super+Arrow` tiling, and opt-in login autostart.
5. **Kali UX Files (`files`)** — Standalone Windows 11-inspired GTK3/GIO file explorer (`kali-ux files`) with multi-tab navigation, breadcrumbs + `Ctrl+L`, per-folder scroll memory & Back/Up subfolder focus, Home (GTK bookmarks Quick Access, toggleable Recent Files, ejectable volumes), live `Ctrl+F` search, Detailed List & compact Icons Grid views, rubber-band multi-selection, drag-and-drop, X11 clipboard interop with Thunar, async GIO operations with built-in Transfer Card, native archive compress/extract, cursor-anchored context menus with side-opening Open With / New / Send To, Set Default App dialog, 3-tab Properties (`chmod +x`, SHA-256/MD5), Details pane, and opt-in `Super+E` with automatic Thunar fallback.

**Shared infrastructure & management:**
- **Gesture Control (`features/gesture_control/`)** — Single `libinput` listener owner, action router, and read-only conflict scanner.
- **Control Center (`ui/`, `control_center/`)** — Modernized GTK3 `Gtk.Application` (`org.kali.KaliUX`) with **SwipeSwitch**, **Snap Assist**, **Files**, **Diagnostics**, and **About** pages plus remembered window size/position.
- **Diagnostics (`diagnostics/`)** — Read-only X11/GTK/tool capability checks and gesture-conflict inspection.

---

## 3. Current package layout

```text
src/kali_ux/
  cli.py                      CLI entry point (status, init, features, snap, swipeswitch, gui, files)
  core/                       config.py, events.py, lifecycle.py, paths.py, registry.py
  platform/                   capabilities.py, commands.py, gtk.py, window_manager.py
  services/                   windows.py, shortcuts.py, notifications.py
  design/                     tokens.py
  control_center/             model.py, controller.py
  diagnostics/                report.py
  ui/                         app.py, window_state.py, pages/{settings.py, windows.py, files.py}
  features/
    gesture_control/          shared gesture input service, router, conflicts
    window_switcher/          SwipeSwitch engine, process supervisor, autostart
    window_overview/          Task View boundary
    window_peek/              Window Peek preview capability
    snap_assist/              presets, Snap Layouts, top-center Snap Bar, edge watcher, overlay
    files/                    Kali UX Files (model, gio_backend, operations, archives, metadata, home, fallback, integration, views)
```

---

## 4. Engineering rules

- No duplicated platform operations — features use shared `WindowService` / `platform/` adapters and GIO/GVfs.
- No GTK in pure domain logic — models and services are testable without a display server.
- No hidden system changes — autostart, `inode/directory` defaults, and XFCE shortcuts are strictly opt-in and reversible.
- No root execution — always run as the normal desktop user.
- No false feature claims — documentation and manifests list only features present in the codebase.

---

## 5. Session handover checkpoint

- **Version:** `0.4.0` (`dist/kali-ux_0.4.0_all.deb` built; `dist/kali-ux_0.3.0~b1_all.deb` preserved; `dist/SHA256SUMS.txt` updated).
- **Release notes:** `docs/RELEASE_NOTES_v0.4.0.md` prepared for tag `v0.4.0`.
- **Verification:** `python3 -m compileall -q src tests` passed; `PYTHONPATH=src python3 -m pytest -q` -> **173 passed, 0 failed**.
- **Next steps:** Commit & tag `v0.4.0`, and continue live Kali XFCE/X11 multi-monitor & removable-media acceptance testing.
