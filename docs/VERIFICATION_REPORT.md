# Verification Report — Kali UX 0.3.0-alpha.6

**Verification environment:** Linux build host (`python3` 3.14 / 3.15, `dpkg-buildpackage`)

## Automated verification

- **Bytecode compilation:** `python3 -m compileall -q src tests` — passed.
- **Pytest:** **109 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest -q`).
- **Covered subsystems:**
  - Core config, XDG paths, event bus, lifecycle contracts, capability detection, and `ControlCenterModel` / `ControlCenterController`.
  - SwipeSwitch parser, gesture recognizer, window tracker, process/PID lifecycle, XDG autostart, and UI theme tokens.
  - Snap Assist layouts, `TopDragBarTracker` (window-move guard + drop), `SnapEdgeWatcher` (drop detection), `_NET_FRAME_EXTENTS` / `_GTK_FRAME_EXTENTS` alignment, and Snap Assist autostart.
  - Quick Panel service controls, panel tray CLI/autostart/process, and Focus Mode session-ID timer safety & crash recovery.
  - Control Center UI contracts (`KaliUXWindow`, `settings.py`, `windows.py`, `kali-ux.desktop`, `kali-ux.svg`).

## Build verification

- **Debian package:** `dist/kali-ux_0.3.0~a6-1_all.deb` (`80,080` bytes).
- **SHA-256:** `eb2d65eb194be370d343bc7436f5f24a9d9813d92e349dc1dec54247333b78d1`.
- `dpkg-buildpackage` ran `override_dh_auto_test` (**109 passed**) and built the installable `.deb` with `/usr/bin/kali-ux`, `/usr/bin/kali-ux-gui`, `/usr/bin/kali-ux-swipeswitch`, `/usr/share/applications/kali-ux.desktop`, and `/usr/share/icons/hicolor/scalable/apps/kali-ux.svg`.
