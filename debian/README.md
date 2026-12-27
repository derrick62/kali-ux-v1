# Debian packaging

`debian/` contains the native Debian packaging metadata (`3.0 (native)`) used by `./scripts/build-deb.sh` to produce `dist/kali-ux_<version>_all.deb`.

The package depends on distribution GTK3/PyGObject/GIO/libwnck packages, installs only application-owned files, preserves user configuration on upgrade/removal, and keeps autostart, gesture input, default file manager, and XFCE shortcuts strictly opt-in.
