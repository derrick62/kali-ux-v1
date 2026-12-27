# Kali UX — Security and Privacy

## Principles

Kali UX is a local desktop utility. It requires no network access, telemetry, or privileged background process. It runs as the logged-in user and leaves XFCE, `xfwm4`, and Thunar in control of the desktop.

## Execution and permissions

- Do not use setuid binaries or run GTK interfaces as root.
- SwipeSwitch checks read access to the selected touchpad event device before starting.
- Kali UX does not add users to the `input` group, change device ACLs, or alter permissions automatically.
- Gesture conflict inspection is read-only. It never stops or reconfigures Touchégg, `libinput-gestures`, Fusuma, Gebaar, or other services.
- External commands are passed as argument arrays, not interpolated shell strings.
- Listener shutdown is explicit and child processes are terminated during normal shutdown.
- The Control Center supervises only the SwipeSwitch and Snap Assist processes it starts; it does not stop independently launched instances.
- Logs are stored under user data (`~/.local/share/kali-ux/logs/`) with owner-only permissions and contain diagnostics, not raw user content or window titles.

## Input data

The gesture service consumes normalized swipe events only. It does not capture keyboard content. Raw event streams are not logged by default; debug logging is explicit. Diagnostics report known provider names and autostart entry paths but do not record raw input.

## Window previews (Window Peek)

Window previews are captured locally on demand from X11 foreign windows and kept briefly in memory only. They are never persisted to disk. Obscured, off-screen, minimized, protected, or inaccessible windows fall back to icons.

## File operations & archives (Kali UX Files)

- **Unprivileged GIO execution:** All browsing, copy/move, rename, and Trash operations run as the current user through GIO/GVfs; Kali UX Files never elevates privileges.
- **Safe deletion defaults:** Standard Delete moves items to the system Trash (`trash:///`); permanent deletion (`Shift+Delete`) requires explicit user confirmation.
- **Archive safety:** Native extraction (`archives.py`) enforces zip-slip path-traversal protection (rejecting absolute paths and `..` escapes) and automatically wraps multi-root archives in a subfolder to prevent tarbomb clutter.
- **Clipboard interoperability:** Copy/Cut uses standard X11 `CLIPBOARD` targets (`x-special/gnome-copied-files` and `text/uri-list`) only on explicit user Copy/Cut actions; Kali UX does not monitor or log background clipboard history.
- **Recent files privacy:** Users can hide Recent Files on the Home view via Control Center or the More Options (`⋯`) menu.
- **Opt-in desktop integration:** Setting Kali UX Files as the `inode/directory` default file manager or binding `Super+E` is strictly opt-in and reversible, and `Super+E` falls back automatically to Thunar if Kali UX Files is unavailable or not set as default.

## Diagnostics and network

Diagnostics are read-only and exclude raw input and sensitive user data. No network access is required.

## Safe system changes

Installing the `.deb` package does not enable autostart, start background daemons, modify `inode/directory` defaults, or alter XFCE shortcuts. User configuration (`~/.config/kali-ux`, `~/.config/swipeswitch`) is preserved across package upgrades and removals.
