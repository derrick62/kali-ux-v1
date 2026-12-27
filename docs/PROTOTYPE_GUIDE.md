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
- Dragging a window to the left/right edge triggers `SnapAssistOverlay` on mouse drop; dragging toward the top-center and dwelling briefly opens the **Snap Bar** so you can drop directly onto a layout pane.
- Inside `SnapAssistOverlay`, click any card or press `1–9` (or arrow keys + `Enter`) to snap a window into the remaining space.

## Kali UX Files

- Launch **Kali UX Files** from the XFCE Applications menu, via `kali-ux files`, or from the **Files** page in `kali-ux gui`.
- Optional system integration in the **Files** page:
  - **Default File Manager (`inode/directory`):** opt-in, reversible toggle to open folders in Kali UX Files instead of Thunar.
  - **`Super+E` shortcut:** opens Kali UX Files when installed and set as default, and automatically falls back to Thunar otherwise.
  - **Show recent files on Home:** toggle whether recent GTK/GIO items appear on the Home view.
- Everyday shortcuts: `Ctrl+T` (new tab at Home), `Ctrl+W` (close tab), `Ctrl+L` (editable path bar), `Ctrl+F` (live folder search), `Alt+Left`/`Alt+Right` (Back/Forward), `Alt+Up`/`Backspace` (Parent folder), `Alt+P` (Details pane), `Alt+Enter` (Properties), `F2` (Rename), `F4` (Open Terminal Here), `Shift+Delete` (Permanent Delete), `Ctrl+Z` (Undo).

## Diagnostics

- The **Diagnostics** page displays live environment health checks (`X11`, `xfwm4`, touchpad permissions, `wmctrl`, and conflicting gesture daemons) with **Refresh checks**, **Copy report**, and **View raw JSON**.
