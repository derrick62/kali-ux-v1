"""Modernized GTK3 Control Center page for Kali UX Files."""

from __future__ import annotations

from kali_ux.features.files.fallback import discover_native_fallback
from kali_ux.features.files.integration import (
    get_default_file_manager,
    is_kali_ux_default_file_manager,
    is_super_e_bound_to_files,
)


def files(app):
    page = app._page(
        "Files",
        "files",
        icon_name="system-file-manager-symbolic",
        subtitle="Windows 11-inspired GTK3/GIO file explorer that coexists cleanly with Thunar and XFCE.",
    )

    # 1. Application launcher & feature toggle
    main_group = app._group(page, "Kali UX Files")
    files_feature = app.model.get_feature("files")

    files_sw = app.Gtk.Switch()
    files_sw.set_active(bool(files_feature["enabled"]))
    files_sw.set_sensitive(bool(files_feature["available"] or files_feature["enabled"]))
    files_sw.connect("notify::active", app._on_feature_switch, "files")
    app._row(
        main_group,
        "Enable Kali UX Files",
        "Mark Kali UX Files as active in your Kali UX feature preferences",
        files_sw,
    )

    launch_btn = app.Gtk.Button(label="Open Kali UX Files")
    launch_btn.connect("clicked", lambda *_: app.launch_files())
    app._row(
        main_group,
        "Launch application",
        "Open Kali UX Files as a standalone window (managed by xfwm4 and Snap Assist)",
        launch_btn,
    )

    files_cfg = app.config.get("features", {}).get("files", {})
    recent_sw = app.Gtk.Switch()
    recent_sw.set_active(bool(files_cfg.get("show_recent_on_home", True)))
    recent_sw.connect("notify::active", lambda w, _p: app.toggle_files_recent_on_home(w))
    app.files_recent_switch = recent_sw
    app._row(
        main_group,
        "Show recent files on Home",
        "Display recent GTK/GIO files on the Home landing view (toggle off for a cleaner Home)",
        recent_sw,
    )

    # 2. Explicit, reversible XFCE desktop integration
    integ_group = app._group(page, "Desktop Integration (Opt-in & Reversible)")

    is_default = is_kali_ux_default_file_manager()
    current_default = get_default_file_manager() or "thunar.desktop"
    app.files_default_pill = app._status_pill(
        "Kali UX Files" if is_default else current_default, is_default
    )
    default_sw = app.Gtk.Switch()
    default_sw.set_active(is_default)
    default_sw.connect("notify::active", lambda w, _p: app.toggle_files_default_manager(w))
    app.files_default_switch = default_sw
    default_ctrl = app.Gtk.Box(spacing=10)
    default_ctrl.pack_start(app.files_default_pill, False, False, 0)
    default_ctrl.pack_start(default_sw, False, False, 0)
    app._row(
        integ_group,
        "Default file manager",
        "Set Kali UX Files as the inode/directory handler (toggle off to revert to Thunar)",
        default_ctrl,
    )

    super_e_active = is_super_e_bound_to_files()
    app.files_super_e_pill = app._status_pill(
        "Bound" if super_e_active else "Not bound", super_e_active
    )
    super_e_sw = app.Gtk.Switch()
    super_e_sw.set_active(super_e_active)
    super_e_sw.set_sensitive(bool(app.model.capabilities.get("xfconf_query", False)))
    super_e_sw.connect("notify::active", lambda w, _p: app.toggle_files_super_e(w))
    app.files_super_e_switch = super_e_sw
    super_e_ctrl = app.Gtk.Box(spacing=10)
    super_e_ctrl.pack_start(app.files_super_e_pill, False, False, 0)
    super_e_ctrl.pack_start(super_e_sw, False, False, 0)
    app._row(
        integ_group,
        "Super+E keyboard shortcut",
        "Open Kali UX Files when pressing Super+E (reverts cleanly when toggled off)",
        super_e_ctrl,
    )

    # 3. System coexistence summary (read-only)
    coexist_group = app._group(page, "XFCE & Thunar Coexistence")
    fallback = discover_native_fallback()
    fb_label = fallback.display_name if fallback is not None else "Not detected"
    app._row(
        coexist_group,
        "Native fallback file manager",
        "Used for explicit 'Open in Thunar' actions without modifying system defaults",
        app._status_pill(fb_label, fallback is not None),
    )
    app._row(
        coexist_group,
        "Shared desktop state",
        "Shares GTK bookmarks (~/.config/gtk-3.0/bookmarks), Trash, Recent Files, and X11 Clipboard",
        app._status_pill("GIO / XDG", bool(app.model.capabilities.get("gio", False))),
    )
