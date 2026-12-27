# Packaging assets

This directory holds desktop integration assets installed by `debian/kali-ux.install`:

- `kali-ux.desktop` — XFCE Applications menu entry for **Kali UX Control Center** (`kali-ux gui`).
- `kali-ux-files.desktop` — XFCE Applications menu entry and `inode/directory` handler for **Kali UX Files** (`kali-ux files %U`).
- `icons/kali-ux.svg` — scalable application icon installed into `/usr/share/icons/hicolor/scalable/apps/`.

Build a portable `.deb` package with `./scripts/build-deb.sh` (outputs `dist/kali-ux_<version>_all.deb` and updates `dist/SHA256SUMS.txt`). Installing the package never starts daemons, enables autostart, changes `inode/directory` defaults, or modifies XFCE shortcuts without explicit user opt-in.
