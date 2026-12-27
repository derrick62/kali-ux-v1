# Kali UX — Packaging and Distribution

## Direction

The target distribution is Kali Linux, so Debian packaging and APT are the native distribution path. Reproducible local `.deb` builds are generated via `./scripts/build-deb.sh` with SHA-256 checksums in `dist/SHA256SUMS.txt`. A signed APT repository remains a future option once package lifecycle tests are automated.

## Python packaging

- Uses `pyproject.toml` and the `src/` layout.
- Keeps the base runtime dependency set minimal.
- Uses Debian packages for GTK3/PyGObject/GIO/libwnck bindings (`python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-gdkpixbuf-2.0`, `gir1.2-wnck-3.0`).
- Does not require `sudo pip` or modify Kali's system-managed Python environment.
- Keeps development dependencies separate from runtime dependencies.

## Debian package requirements

The package:
- Declares accurate runtime dependencies in `debian/control`.
- Installs files in standard locations (`/usr/bin/kali-ux*`, `/usr/lib/python3/dist-packages/kali_ux/`, `/usr/share/applications/kali-ux.desktop`, `/usr/share/applications/kali-ux-files.desktop`, `/usr/share/icons/hicolor/scalable/apps/kali-ux.svg`).
- Never launches GUI applications as root or starts daemons during package installation.
- Preserves user configuration on package upgrade and removal.
- Keeps autostart entries, `inode/directory` default file manager, and XFCE shortcuts strictly opt-in.

## Release hygiene

Each release includes:
- Version and changelog (`CHANGELOG.md`, `debian/changelog`).
- Release notes (`docs/RELEASE_NOTES_v<version>.md`).
- Supported platform and installation/upgrade/removal instructions (`docs/INSTALL.md`).
- Test evidence and SHA-256 checksums (`dist/SHA256SUMS.txt`).
- License (`LICENSE`).

## Current `0.4.0` status

`0.4.0` uses native Debian format (`3.0 (native)`) and builds cleanly via `./scripts/build-deb.sh` -> `dist/kali-ux_0.4.0_all.deb` (with `dist/kali-ux_0.3.0~b1_all.deb` retained as the prior baseline and both hashed in `dist/SHA256SUMS.txt`). See `docs/INSTALL.md` for install and uninstall steps.
