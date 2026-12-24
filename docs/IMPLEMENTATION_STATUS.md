# Implementation status — integrated feature prototype

**Release:** 0.3.0-beta.1 (`0.3.0~b1-1`)  
**Target:** Kali Linux / Debian / Ubuntu XFCE on X11  
**Verification environment:** Linux build host; automated unit tests pass, live desktop UX validated iteratively with the user

## What is implemented

- **Modernized GTK3 Control Center (`org.kali.KaliUX`):** Icon-and-label navigation rail (**SwipeSwitch**, **Snap Assist**, **Diagnostics**, **About**), centered `640px` inset preference groups, semantic status pills, inline Diagnostics health view, developer/maintainer About page, and auto-dismissing (`4s`) status banners.
- **SwipeSwitch (`window_switcher`, `gesture_control`):** Normalized `libinput` event parsing, optional unaccelerated deltas, 3-finger MRU switching, Task View, Show Desktop snapshot/restore, 4-finger workspace navigation, PID tracking, and opt-in XDG login autostart (`kali-ux swipeswitch --autostart`).
- **Task View & Window Peek (`window_overview`, `window_peek`):** Live search filtering, workspace pills, arrow-key navigation, live-XID activation, lazy idle-tick thumbnails with `HYPER` scaling, X11 error trapping, blank-frame rejection, and short-lived in-memory cache.
- **Snap Assist (`snap_assist`):**
  - Windows 11-style top-center Snap Bar (`drag_bar.py`) with `24px` band, `150ms` dwell, window-move guard, live pane highlight, click-through `SnapPreviewOutline`, and drop-on-pane snapping.
  - `SnapEdgeWatcher` (`kali-ux snap --watch`) with `Button1` release detection, `seed_missing()` baseline tracking, `resize_only` guard, and `_GTK_FRAME_EXTENTS` CSD compensation.
  - `SnapLayoutPicker` (`Super+Z`) and `SnapAssistOverlay` (MRU ordering, lazy thumbnails, uniform `16:9` framing, `1–9` quick-pick hotkeys, sub-zone reflow, quarter chaining), native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart.
- **Diagnostics:** Read-only platform capability report and gesture-provider conflict inspection.

## Verification

- **Pytest:** **106 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest -q`).
- **Bytecode compilation:** `python3 -m compileall -q src tests` passed.
- **Debian `.deb` build:** `./scripts/build-deb.sh` passed (`dist/kali-ux_0.3.0~b1-1_all.deb`, hash in `dist/SHA256SUMS.txt`).
