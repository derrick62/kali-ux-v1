# Verification Report — Kali UX 0.3.0-alpha.6

**Source:** user-provided Kali UX archive, corrected and extended in the alpha.6 working tree  
**Verification environment:** Linux build container; no live Kali XFCE desktop or physical touchpad

## Automated verification

- Pytest: **145 passed, 0 failed**.
- No tests were skipped. The tracker and GTK glue are unit-tested without requiring a live display; live `libwnck` / `xfwm4` / touchpad behavior still requires the target desktop.
- Python bytecode compilation (`python3 -m compileall -q src tests`): passed.
- CLI smoke tests (`--version`, `features`, `status`, `snap --help`, `focus --help`): passed.
- Milestone 1 window-service and 5-state lifecycle contracts, Snap Hover Flyout (`hover_zone.py`), Top-Center Drag Bar (`drag_bar.py`), adaptive Snap Layouts, `_NET_FRAME_EXTENTS` alignment, X11 timestamp activation, launcher localization/frecency/terminal fallback, clipboard exclusions/pinning, Quick Panel controls, Focus Mode crash recovery, and Layout Memory Snap Groups all have automated unit coverage.

## Build verification

- Debian package: `dist/kali-ux_0.3.0~a6-1_all.deb` (`83,312` bytes).
- SHA-256: `d8fca90218f90535102d90cdf9e877db7a1c831fcae5a2d546ea4dcae9ccc0ae`.
- Extracted `.deb` with `dpkg-deb -x` into a disposable directory and verified `/usr/bin/kali-ux`, `/usr/share/applications/kali-ux.desktop`, `/usr/share/icons/hicolor/scalable/apps/kali-ux.svg`, `--version`, `features`, and `status`.

## Not verified in this environment

- GTK Control Center launch and visual rendering on XFCE.
- Actual libwnck integration with the user's window manager.
- Physical touchpad input and event permissions.
- Gesture coexistence with Touchégg/libinput-gestures/Fusuma/Gebaar.
- Multi-monitor, fractional scaling, panel work areas and fullscreen windows.
- Window capture behavior with obscured/protected/minimized windows.
- Focus Mode behavior against the target XFCE notification-daemon version.
- Clean Debian package install/upgrade/removal.

A passing unit suite does not constitute desktop acceptance. These items must be tested on the target Kali machine before calling this a fully verified daily-use release.
