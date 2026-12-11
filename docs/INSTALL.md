# Install and Uninstall Kali UX

## Supported environment

- **OS / Desktop:** Kali Linux with XFCE on **X11** (Wayland is not supported).
- **Python:** 3.10 or newer.
- **Native bindings:** GTK3, PyGObject, GdkX11, and libwnck from Kali/Debian packages.

---

## Option A — Install from the Debian package (`.deb`)

If you have built or downloaded `dist/kali-ux_0.3.0~a6-1_all.deb`:

```bash
sudo apt update
sudo apt install ./dist/kali-ux_0.3.0~a6-1_all.deb
```

This installs:
- CLI and GUI entry points: `/usr/bin/kali-ux`, `/usr/bin/kali-ux-gui`, `/usr/bin/kali-ux-swipeswitch`
- Python package: `/usr/lib/python3/dist-packages/kali_ux/`
- Desktop entry and custom icon: `/usr/share/applications/kali-ux.desktop`, `/usr/share/icons/hicolor/scalable/apps/kali-ux.svg`

> **Note:** Installing the package does **not** start any background daemon, modify XFCE settings, or change input device permissions.

To build the `.deb` yourself from source:

```bash
./scripts/build-deb.sh
```

---

## Option B — Install from source (user virtual environment)

Create a user-owned venv with `--system-site-packages` so it can see Kali's system GI bindings (`gi`). Do **not** use `sudo pip`.

```bash
sudo apt update
sudo apt install \
  python3 python3-venv python3-pip python3-gi \
  gir1.2-gtk-3.0 gir1.2-gdkpixbuf-2.0 gir1.2-wnck-3.0 \
  libinput-tools wmctrl x11-utils xfconf xfce4-notifyd \
  libglib2.0-bin coreutils

python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install --no-deps -e '.[dev]'
```

---

## First run & verification (run as your normal user, never root)

```bash
kali-ux init
kali-ux --version
kali-ux status
kali-ux gui
```

### Optional: Touchpad access for SwipeSwitch
`libinput debug-events` requires read access to `/dev/input/event*`. Check readiness with:

```bash
kali-ux swipeswitch --check
```

If `Input readable: no` is reported, add your user to the `input` group and log out/in:

```bash
sudo usermod -aG input "$USER"
```

### Optional: Desktop popups & watchers
```bash
kali-ux snap --watch   # Edge-tile + maximize-hover flyout + top-center drag bar
kali-ux snap           # Visual Snap Layouts picker (Super+Z)
kali-ux launcher       # Quick Application Launcher (Super+Space)
kali-ux panel          # Floating Quick Panel (Super+A)
kali-ux clipboard      # Floating Clipboard History (Super+V)
kali-ux focus 25       # 25-minute timed Do-Not-Disturb session
```

You can bind `Super+Arrow`/`Super+Z`, `Super+Space`, `Super+V`, and `Super+A` directly from the Control Center tabs without overwriting existing non-Kali shortcuts.

---

## Uninstall

### Remove the Debian package (preserves user config)
```bash
sudo apt remove kali-ux
```

To also remove package metadata:
```bash
sudo apt purge kali-ux
```

### Remove a source venv install
```bash
deactivate 2>/dev/null || true
rm -rf .venv
```

### Optional: Remove user configuration, data, and cache
Kali UX never deletes your personal configuration during `apt remove`/`purge`. If you want a complete cleanup:

```bash
rm -rf ~/.config/kali-ux ~/.config/swipeswitch ~/.local/share/kali-ux ~/.cache/kali-ux
```

If you used the Control Center to bind custom `Super+*` XFCE shortcuts and want to remove them:
```bash
for key in '<Super>Left' '<Super>Right' '<Super>Up' '<Super>Down' '<Super>z' '<Super>space' '<Super>v' '<Super>a'; do
  xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -r 2>/dev/null || true
done
```
