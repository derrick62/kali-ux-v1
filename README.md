# Kali UX

**Kali UX** is a focused desktop-experience suite for Kali Linux on XFCE/X11. It combines **SwipeSwitch** gesture navigation, Windows 11-style **Snap Assist** (top-center Snap Bar, edge-drop Snap Assist, and `Super+Z` layouts), a **Quick Panel** (`Super+A` + Kali panel tray icon), and **Focus Mode** (timed Do-Not-Disturb) inside a modernized GTK3 Control Center—while leaving `xfwm4` authoritative for window management.

> **Implementation status:** `0.3.0-beta.1` (`0.3.0~b1-1`) — **109 passed, 0 failed** in automated unit tests, with a portable Debian/Ubuntu/Kali `.deb` package (`dist/kali-ux_0.3.0~b1-1_all.deb`) built via `./scripts/build-deb.sh`.

## Included features

| Feature | What works in this baseline | Runtime boundary |
|---|---|---|
| SwipeSwitch | Three-finger MRU switching, Task View, Show Desktop/restore, four-finger workspace navigation, configurable unaccelerated deltas, cancellation/timeout, login autostart (`--autostart`) | X11, GTK3, libwnck, `libinput-tools`, and readable touchpad device |
| Shared Gesture Infrastructure | One input-service owner, normalized event fan-out, action routing, and read-only conflict detection | Competing gesture daemons are reported, never disabled or reconfigured automatically |
| Task View / Window Overview | GTK3 window grid, search filter, workspace pills, keyboard selection, live-XID activation, lazy thumbnails, and icon fallback | Uses `libwnck`; optional previews require `GdkX11` and Window Peek enabled |
| Window Peek | On-demand local X11 snapshots, aspect-preserving scaling, and lazy capture | Obscured, minimized, protected, or destroyed windows fall back to application icons; previews are not persisted |
| Snap Assist | Top-center drag Snap Bar (drop-on-pane), edge-drop `SnapAssistOverlay`, `Super+Z` `SnapLayoutPicker`, native `xfwm4` `Super+Arrow` shortcut binding, login autostart | Uses `_NET_FRAME_EXTENTS` and `_GTK_FRAME_EXTENTS` via `wmctrl`/`xprop`; `xfwm4` remains in control |
| Quick Panel | Modernized floating Action-Center (`kali-ux panel` / `Super+A`) and Kali panel tray icon (`kali-ux panel --tray`) with audio/mute, Wi-Fi, Bluetooth, brightness, Keep Awake, power profile, and settings links | Missing optional tools/backends are disabled gracefully |
| Focus Tools | Timed or indefinite Do-Not-Disturb (`kali-ux focus`) with session-ID-safe background timers, crash recovery, and completion notification | Requires `xfconf-query` and `xfce4-notifyd` |
| Control Center | Modernized `Gtk.Application` (`org.kali.KaliUX`) with icon sidebar, inset preference groups, status pills, inline Diagnostics, and About page | Preferences are separate from runtime availability; login autostart is strictly opt-in |
| Diagnostics | Platform capability report and gesture-provider process/autostart scan | Read-only; never mutates system settings or input permissions |

## Platform contract

- Initial support target: Kali Linux, XFCE, X11.
- `xfwm4` remains the window manager and owns focus, stacking, and final geometry decisions.
- X11 window operations are isolated behind `platform/window_manager.py` and use `wmctrl`/`xprop`.
- No automatic changes to XFCE settings, input permissions, or other gesture services.
- No GUI process should run as root.
- Wayland and other desktop environments are not supported by this baseline.

## Install and run

Install the local Debian package directly (recommended for Kali XFCE/X11):

```bash
./scripts/build-deb.sh
sudo apt install ./dist/kali-ux_0.3.0~b1-1_all.deb
```

To reinstall the same version:

```bash
sudo apt install --reinstall ./dist/kali-ux_0.3.0~b1-1_all.deb
```

Or install from source in a `--system-site-packages` user virtual environment (see [`docs/INSTALL.md`](docs/INSTALL.md) for full install and uninstall instructions):

```bash
kali-ux init
kali-ux gui
```

CLI entry points:

```bash
kali-ux status
kali-ux gui
kali-ux swipeswitch [--check | --debug | --autostart on|off|status]
kali-ux snap [--watch | <preset>]
kali-ux panel [--tray]
kali-ux focus [minutes | --off | --recover]
```

## Project map

```text
src/kali_ux/
  core/                  configuration, paths, events, lifecycle, and feature registry
  platform/              capability detection, command runner, GTK3, and X11 window manager adapter
  services/              shared window, shortcut, and notification services
  features/              SwipeSwitch, Gesture Control, Task View, Window Peek, Snap Assist, Quick Panel, Focus Tools
  control_center/        feature preference model and application controller
  diagnostics/           read-only health and conflict reporting
  design/                shared design tokens and CSS helpers
  ui/                    modernized GTK3 Control Center shell and pages (settings.py, windows.py)

tests/                   unit and component tests (109 passed, 0 failed)
docs/                    product, architecture, install/uninstall, and verification guides
debian/                  Debian package metadata and install rules
packaging/               desktop entry and custom kali-ux.svg icon
scripts/                 developer verification and .deb build helpers
```

## Development and verification

```bash
python3 -m compileall -q src tests
PYTHONPATH=src python3 -m pytest -q
./scripts/build-deb.sh
```

The current automated suite reports **109 passed, 0 failed**. Automated checks do not replace live acceptance on Kali XFCE/X11. See [`docs/TESTING.md`](docs/TESTING.md) and [`docs/INSTALL.md`](docs/INSTALL.md).
