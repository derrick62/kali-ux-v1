# Kali UX — User & Prototype Guide

Start the Control Center from your normal user session (never as root):

```bash
kali-ux init
kali-ux gui
```

## SwipeSwitch

- Open the **SwipeSwitch** page in the Control Center to enable SwipeSwitch, Task View, and Window thumbnails, then click **Start SwipeSwitch** (or toggle **Start on login**).
- Use **Check touchpad** and **Scan conflicts** if gestures do not respond; inspect logs via **View log** (`~/.local/share/kali-ux/logs/swipeswitch.log`).
- Preferences edited in **Behavior & Appearance** and **Advanced gesture tuning** are saved atomically and reloaded live (`SIGHUP`) when SwipeSwitch is running.

## Snap Assist

- Open the **Snap Assist** page to enable Snap Assist, start **Edge Watcher & Snap Bar** (`kali-ux snap --watch`), and optionally enable **Start on login**.
- Click **Bind Super+Arrow & Super+Z** to map `Super+Arrows` to native `xfwm4` tiling and `Super+Z` to the multi-pane `SnapLayoutPicker`.
- Dragging a window to the left/right edge triggers `SnapAssistOverlay` on mouse drop; dragging toward the top-center opens the **Snap Bar** so you can drop directly onto a layout pane.

## Quick Panel & Focus Mode

- Open the **Quick Panel & Focus** page to enable Quick Panel and Focus Mode.
- Click **Show Panel Icon** (and optionally **Show icon on login**) to place the `kali-ux` quick-access button directly in your Kali panel tray (`kali-ux panel --tray`), or bind **`Super+A`** to open the floating Quick Panel popup (`kali-ux panel`).
- Start timed Do-Not-Disturb Focus sessions from Quick Panel (`15m | 25m | 45m | ∞`), Control Center, or CLI (`kali-ux focus 25`). Sessions continue in the background even if you close the popup or Control Center and restore notifications automatically when complete.

## Diagnostics

- The **Diagnostics** page displays live environment health checks (`X11`, `xfwm4`, touchpad permissions, `wmctrl`, and conflicting gesture daemons) with **Refresh checks**, **Copy report**, and **View raw JSON**.
