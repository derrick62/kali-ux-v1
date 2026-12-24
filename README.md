# Kali UX

**Kali UX** is a desktop productivity suite for **Kali Linux** and Debian-based **X11 / XFCE** desktops. It brings smooth multi-finger touchpad gestures, an overview Task View, and Windows 11-style window snapping to XFCE—while letting `xfwm4` remain in full control of your windows and never mutating system settings behind your back.

> **Current release:** `0.3.0-beta.1` (`0.3.0~b1-1`) · **113 unit tests passing** · Portable `.deb` package (`dist/kali-ux_0.3.0~b1-1_all.deb`)

---

## Why Kali UX?

XFCE is fast, stable, and lightweight, but out of the box it lacks the fluid navigation and window-management ergonomics of modern desktops. Kali UX bridges that gap cleanly:

- **No window manager replacement:** `xfwm4` stays authoritative for focus, stacking, and window borders.
- **Explicit, opt-in behavior:** Nothing runs at login, binds global hotkeys, or touches system configuration unless you enable it.
- **Built for X11:** Uses native GTK 3, `libwnck`, `libinput`, and standard X11 tools (`wmctrl`, `xprop`).

---

## Features

- **SwipeSwitch (Touchpad Gestures):** Switch between recent windows, open Task View, reveal the desktop, and move across virtual workspaces using 3- and 4-finger touchpad swipes.
- **Task View & Window Peek:** Full-screen window grid with live window thumbnails, search filtering, workspace pills, keyboard navigation, and a `×` close button on every card.
- **Snap Assist (Windows 11-Style Tiling):** Drag a window to the top-center **Snap Bar** or screen edges to snap it into halves or quarters, then pick which window fills the remaining space—or press `Super+Z` / `Super+Arrow` to snap with the keyboard.
- **GTK 3 Control Center:** Manage SwipeSwitch and Snap Assist, toggle login autostart, run read-only diagnostics, and pick up right where you left off with remembered window size and position.

---

## Controls at a Glance

| Input | Action |
|---|---|
| **3-finger swipe left / right** | Cycle through open windows (MRU switcher overlay) |
| **3-finger swipe up** | Open Task View (or restore windows after Show Desktop) |
| **3-finger swipe down** | Show Desktop (minimize visible windows cleanly) |
| **4-finger swipe left / right** | Switch virtual workspaces |
| **Drag window to top-center** | Open the floating **Snap Bar** to pick a half/quarter layout |
| **Drag window to screen edge** | Snap and open **Snap Assist** to fill the remaining space |
| **`Super+Z`** | Open the floating **Snap Layout Picker** |

---

## Requirements

- **OS:** Kali Linux, Debian, or Ubuntu (64-bit)
- **Session:** **X11** with **XFCE (`xfwm4`)** *(Wayland is not supported)*
- **Touchpad gestures:** User must be in the `input` group so `libinput` can read touchpad events (`sudo usermod -aG input $USER`, then log out and back in)
- **Never run as root:** Always run `kali-ux` commands as your normal desktop user

---

## Install, Run & Uninstall

### Install from `.deb` (Recommended)

Build or download the `.deb` package, then install it with `apt`:

```bash
./scripts/build-deb.sh
sudo apt install ./dist/kali-ux_0.3.0~b1-1_all.deb
```

Reinstall / upgrade the same version:

```bash
sudo apt install --reinstall ./dist/kali-ux_0.3.0~b1-1_all.deb
```

### First-Time Setup & Launch

```bash
kali-ux init
kali-ux gui
```

### Everyday CLI Commands

```bash
kali-ux gui                             # Open the Control Center
kali-ux status                          # Check enabled features and capabilities
kali-ux swipeswitch --check             # Verify X11 and touchpad readiness
kali-ux swipeswitch --autostart on|off  # Toggle SwipeSwitch login autostart
kali-ux snap --watch                    # Run the Snap Assist background watcher
```

### Uninstall

```bash
sudo apt remove kali-ux
```

*(For source-based installation and full cleanup steps, see [`docs/INSTALL.md`](docs/INSTALL.md).)*

---

## Troubleshooting

- **"Wayland is not supported":** Log out and choose an **X11 / XFCE** session at the login screen.
- **Touchpad not detected or permission denied:** Add yourself to the `input` group (`sudo usermod -aG input $USER`), then log out and back in.
- **Gestures conflict with another app:** Open **Diagnostics** in `kali-ux gui` to check for competing daemons such as `libinput-gestures`, `touchegg`, `fusuma`, or `gebaar`.

---

## Development & Architecture

```text
src/kali_ux/
  core/             configuration, XDG paths, events, lifecycle, feature registry
  platform/         capability checks, safe command runner, GTK3 & X11/wmctrl adapters
  services/         shared window, shortcut, and notification services
  features/         swipeswitch (window_switcher), snap_assist, window_overview, window_peek
  control_center/   feature preference model and application controller
  diagnostics/      read-only environment and gesture-conflict reporting
  design/           design tokens and CSS theming
  ui/               GTK3 Control Center shell, pages, and window state persistence

tests/              unit and component tests (113 passed)
docs/               install, feature, architecture, and verification documentation
debian/             Debian packaging metadata and install rules
scripts/            build and verification helpers
```

Run checks locally:

```bash
python3 -m compileall -q src tests
PYTHONPATH=src python3 -m pytest -q
./scripts/build-deb.sh
```

See [`docs/FEATURES.md`](docs/FEATURES.md), [`docs/TESTING.md`](docs/TESTING.md), and [`CHANGELOG.md`](CHANGELOG.md) for deeper technical details.
