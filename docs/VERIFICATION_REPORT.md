# Verification Report — Kali UX 0.3.0-beta.1

**Verification environment:** Linux build host (`python3` 3.14 / 3.15, `dpkg-buildpackage`)

## Automated verification

- **Bytecode compilation:** `python3 -m compileall -q src tests` — passed.
- **Pytest:** **106 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest -q`).
- **Covered subsystems:**
  - Core config, XDG paths, event bus, lifecycle contracts, capability detection, and `ControlCenterModel` / `ControlCenterController`.
  - SwipeSwitch parser, gesture recognizer, window tracker, process/PID lifecycle, XDG autostart, and UI theme tokens.
  - Window Peek / `thumbs.py` (`HYPER` scaling, X11 error trapping, `_is_blank_pixbuf`, and in-memory minimized cache reuse).
  - Snap Assist layouts, `TopDragBarTracker` (window-move guard, `150ms` dwell, drop), `SnapEdgeWatcher` (`seed_missing`, `resize_only`, drop detection), `SnapAssistOverlay` (`order_snap_candidates`, `next_quarter_preset`), `_NET_FRAME_EXTENTS` / `_GTK_FRAME_EXTENTS` alignment, and Snap Assist autostart.
  - Control Center UI contracts (`KaliUXWindow`, `settings.py`, `windows.py`, `kali-ux.desktop`, `kali-ux.svg`).

## Build verification

- **Debian package:** `dist/kali-ux_0.3.0~b1-1_all.deb` (`72,204` bytes).
- **SHA-256:** `bc13ee99a19224ce3f891c3cea460e58ad186d48d164c4f8f06fda996a4168b6`.
- `dpkg-buildpackage` ran `override_dh_auto_test` (**106 passed in 2.62s**) and built the installable `.deb` with `/usr/bin/kali-ux`, `/usr/bin/kali-ux-gui`, `/usr/bin/kali-ux-swipeswitch`, `/usr/share/applications/kali-ux.desktop`, and `/usr/share/icons/hicolor/scalable/apps/kali-ux.svg`.
