# Implementation status — Kali UX `0.4.0`

**Release:** `0.4.0`  
**Target:** Kali Linux / Debian / Ubuntu XFCE on X11  
**Verification environment:** Linux build host; automated unit & GIO tests pass, live desktop UX validated iteratively on Kali XFCE

## What is implemented

- **Modernized GTK3 Control Center (`org.kali.KaliUX`):** Icon-and-label navigation rail (**SwipeSwitch**, **Snap Assist**, **Files**, **Diagnostics**, **About**), centered `640px` inset preference groups, semantic status pills, inline Diagnostics health view, developer/maintainer About page, auto-dismissing (`4s`) status banners, and remembered window size/position.
- **Kali UX Files (`files`):**
  - Multi-tab GTK3/GIO navigation shell (`kali-ux files`), breadcrumb + `Ctrl+L` path entry, per-folder scroll memory + Back/Up subfolder focus, Home (GTK bookmarks Quick Access, toggleable Recent Files, ejectable volumes), and live folder search (`Ctrl+F`).
  - Detailed List (sortable columns) and compact Icons Grid (`Ctrl+Scroll` zoom) with themed MIME icons, async thumbnails, `Ctrl+Click`/`Shift+Click`, Cairo rubber-band multi-selection, drag-and-drop (`text/uri-list`), and X11 desktop clipboard interop (`x-special/gnome-copied-files`).
  - Asynchronous cancellable GIO file operations with a built-in rounded **Transfer Card** (percentage, bytes, live speed, ETA, Cancel, active-transfer close guard), Trash view (`Restore` / `Empty Trash`), `Shift+Delete`, `Ctrl+Z` Undo, and native archive compress/extract (`.zip`, `.tar.gz`, `.tar.xz`) with zip-slip & tarbomb protection.
  - Cursor-anchored context menus with side-opening **Open With ▸**, **New ▸**, and **Send To ▸**, searchable **Choose Application / Set Default App** dialog, 3-tab **Properties** (`chmod +x`, async SHA-256/MD5 checksums), Details pane (`Alt+P`), and Control Center opt-in `inode/directory` default + resilient `Super+E` shortcut (automatic Thunar fallback).
- **SwipeSwitch (`window_switcher`, `gesture_control`):** Normalized `libinput` event parsing, optional unaccelerated deltas, 3-finger MRU switching, Task View, Show Desktop snapshot/restore, 4-finger workspace navigation, PID tracking, and opt-in XDG login autostart (`kali-ux swipeswitch --autostart`).
- **Task View & Window Peek (`window_overview`, `window_peek`):** Live search filtering, workspace pills, arrow-key navigation, live-XID activation, lazy idle-tick thumbnails with `HYPER` scaling, X11 error trapping, blank-frame rejection, and short-lived in-memory cache.
- **Snap Assist (`snap_assist`):**
  - Windows 11-style top-center Snap Bar (`drag_bar.py`) with `24px` band, `150ms` dwell, window-move guard, live pane highlight, click-through `SnapPreviewOutline`, and drop-on-pane snapping.
  - `SnapEdgeWatcher` (`kali-ux snap --watch`) with `Button1` release detection, `seed_missing()` baseline tracking, `resize_only` guard, and `_GTK_FRAME_EXTENTS` CSD compensation.
  - `SnapLayoutPicker` (`Super+Z`) and `SnapAssistOverlay` (MRU ordering, lazy thumbnails, uniform `16:9` framing, `1–9` quick-pick hotkeys, sub-zone reflow, quarter chaining), native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart.
- **Diagnostics:** Read-only platform capability report and gesture-provider conflict inspection.

## Verification

- **Pytest:** **173 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest -q`).
- **Bytecode compilation:** `python3 -m compileall -q src tests` passed.
- **Debian `.deb` build:** `./scripts/build-deb.sh` passed (`dist/kali-ux_0.4.0_all.deb`, hash in `dist/SHA256SUMS.txt`).
