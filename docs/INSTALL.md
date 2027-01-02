# Install and Uninstall Kali UX

## Supported environment

- **OS / Desktop:** Kali Linux, Debian, Ubuntu, Xubuntu, Linux Mint, and other Debian-based X11 desktops (XFCE / `xfwm4` primary target; Wayland is not supported).
- **Python:** 3.10 or newer.
- **Native bindings:** GTK3, PyGObject, GIO/GVfs, GdkX11, and libwnck from Debian/Ubuntu packages.

---

## Option A — Install from the Debian package (`.deb`)

From the repository root:

```bash
./scripts/build-deb.sh
sudo apt install ./dist/kali-ux_0.4.0_all.deb
```

If `0.4.0` is already installed and you rebuilt the package, pass `--reinstall`:

```bash
sudo apt install --reinstall ./dist/kali-ux_0.4.0_all.deb
```

This installs:
- CLI and GUI entry points: `/usr/bin/kali-ux`, `/usr/bin/kali-ux-gui`, `/usr/bin/kali-ux-swipeswitch`
- Python package: `/usr/lib/python3/dist-packages/kali_ux/`
- Desktop entries and custom icon: `/usr/share/applications/kali-ux.desktop`, `/usr/share/applications/kali-ux-files.desktop`, `/usr/share/applications/kali-ux-writer.desktop`, `/usr/share/icons/hicolor/scalable/apps/kali-ux.svg`

> **Note:** Installing the package does **not** start any background daemon, enable login autostart, change your default file manager, modify XFCE settings, or change input device permissions.

---

## Option B — Install from source (user virtual environment)

Create a user-owned venv with `--system-site-packages` so it can see system GI bindings (`gi`). Do **not** use `sudo pip`.

```bash
sudo apt update
sudo apt install \
  python3 python3-venv python3-pip python3-gi \
  gir1.2-gtk-3.0 gir1.2-gdkpixbuf-2.0 gir1.2-wnck-3.0 \
  libinput-tools wmctrl x11-utils xfconf \
  libglib2.0-bin coreutils

python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python3 -m pip install --no-deps -e '.[dev]'
```

---

## First run & verification (run as your normal user, never root)

```bash
kali-ux init
kali-ux --version
kali-ux status
kali-ux gui
kali-ux files
```

### Touchpad access for SwipeSwitch
`libinput debug-events` requires read access to `/dev/input/event*`. Check readiness with:

```bash
kali-ux swipeswitch --check
```

If `Input readable: no` is reported, add your user to the `input` group and log out/in:

```bash
sudo usermod -aG input "$USER"
```

### Background helpers & CLI usage
All background helpers, autostart entries, and desktop integrations are opt-in and can be toggled in `kali-ux gui` or run directly:

```bash
kali-ux files [path_or_uri...]       # Launch Kali UX Files (Home or specific locations)
kali-ux writer [document...]         # Launch Kali UX Writer (Start Screen or specific document)
kali-ux swipeswitch --autostart on   # Start SwipeSwitch on login
kali-ux snap --watch                 # Edge-tile Snap Assist + top-center Snap Bar
kali-ux snap                         # Visual Snap Layouts picker (Super+Z)
```

You can bind `Super+Arrow` / `Super+Z` (Snap Assist), `Super+E` / Default File Manager (Kali UX Files), and optional document file associations (Kali UX Writer) directly from `kali-ux gui`. All desktop associations are opt-in and revert cleanly when toggled off.

### Kali UX Writer local data paths (for manual cleanup/purge)
- Recent documents: `~/.local/share/kali-ux/writer/recent.json`
- Crash-recovery snapshots (private `0600`): `~/.local/share/kali-ux/writer/recovery/`
- Pre-overwrite backups (private `0600`): `~/.local/share/kali-ux/writer/backups/`

---

## Uninstall

### 1. Stop any running user background helpers
If you started SwipeSwitch or the Snap Assist watcher:

```bash
pkill -f 'kali-ux.*(swipeswitch|snap --watch)' || true
```

### 2. Remove the Debian package (or source venv)

**Debian package:**
```bash
sudo apt remove kali-ux
# Or also purge package metadata:
sudo apt purge kali-ux
```

**Source virtual environment:**
```bash
deactivate 2>/dev/null || true
rm -rf .venv
```

### 3. Optional: Remove user configuration, autostart entries, and logs
Kali UX never deletes your personal configuration during `apt remove`/`purge`. For a complete cleanup:

```bash
rm -f ~/.config/autostart/kali-ux-swipeswitch.desktop \
      ~/.config/autostart/kali-ux-snap-assist.desktop
rm -rf ~/.config/kali-ux ~/.config/swipeswitch ~/.local/share/kali-ux ~/.cache/kali-ux
```

### 4. Optional: Restore default file manager & remove XFCE shortcuts bound via Control Center
If you opted in to setting Kali UX Files as the default file manager or binding XFCE shortcuts:

```bash
xdg-mime default thunar.desktop inode/directory 2>/dev/null || true
for key in '<Super>Left' '<Super>Right' '<Super>Up' '<Super>Down'; do
  xfconf-query -c xfce4-keyboard-shortcuts -p "/xfwm4/custom/$key" -r 2>/dev/null || true
done
xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/<Super>z" -r 2>/dev/null || true
xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/<Super>e" -r 2>/dev/null || true
```
