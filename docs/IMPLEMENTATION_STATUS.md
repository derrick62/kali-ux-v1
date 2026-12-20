# Implementation status — integrated feature prototype

**Release:** 0.3.0-alpha.6  
**Target:** Kali Linux / XFCE / X11  
**Verification environment:** Linux build container; automated unit tests pass, live desktop UX validated iteratively with the user

## What is implemented

- **Modernized GTK3 Control Center (`org.kali.KaliUX`):** Icon-and-label navigation rail, centered `640px` inset preference groups, semantic status pills, inline Diagnostics health view, About page, and auto-dismissing (`4s`) status banners.
- **SwipeSwitch (`window_switcher`, `gesture_control`):** Normalized `libinput` event parsing, optional unaccelerated deltas, 3-finger MRU switching, Task View, Show Desktop snapshot/restore, 4-finger workspace navigation, PID tracking, and opt-in XDG login autostart (`kali-ux swipeswitch --autostart`).
- **Task View & Window Peek (`window_overview`, `window_peek`):** Live search filtering, workspace pills, arrow-key navigation, live-XID activation, and lazy on-demand `GdkX11` previews with icon fallback.
- **Snap Assist (`snap_assist`):**
  - Windows 11-style top-center Snap Bar (`drag_bar.py`) with window-move guard, live pane highlight, click-through `SnapPreviewOutline`, and drop-on-pane snapping.
  - `SnapEdgeWatcher` (`kali-ux snap --watch`) with `Button1` release detection and `_GTK_FRAME_EXTENTS` CSD compensation.
  - `SnapLayoutPicker` (`Super+Z`) and visual diagram `SnapAssistOverlay`, native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart.
- **Quick Panel (`quick_panel`):** Modernized GTK theme-aware floating Action-Center (`kali-ux panel` / `Super+A`) and Kali panel tray icon (`kali-ux panel --tray` + login autostart) with audio/mute, Wi-Fi, Bluetooth, Focus timer pills (`15m | 25m | 45m | ∞`), Keep Awake, power profile, volume/brightness sliders, and XFCE settings links.
- **Focus Tools (`focus_tools`):** Reversible XFCE `xfce4-notifyd` `/do-not-disturb` sessions (`kali-ux focus`) with per-session `session_id` timer tokens, crash recovery, live Control Center / Quick Panel countdowns, and completion notification.
- **Diagnostics:** Read-only platform capability report and gesture-provider conflict inspection.

## Verification

- **Pytest:** **109 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest -q`).
- **Bytecode compilation:** `python3 -m compileall -q src tests` passed.
- **Debian `.deb` build:** `./scripts/build-deb.sh` passed (`dist/kali-ux_0.3.0~a6-1_all.deb`, hash in `dist/SHA256SUMS.txt`).
