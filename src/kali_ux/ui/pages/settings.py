"""GTK3 settings, privacy and diagnostics pages."""

import shutil

from kali_ux.features.window_switcher.autostart import is_autostart_enabled


def appearance(app):
    page = app._page("Appearance", "appearance")
    app._card(
        page,
        "Visual preferences",
        "The Control Center follows the active GTK desktop theme. Task View uses a "
        "focused dark overlay for visual separation, while the dashboard remains theme-aware.",
    )
    app._card(
        page, "Current interface", "GTK3 · Active desktop theme · Keyboard-accessible controls"
    )


def gestures(app):
    page = app._page("Gestures", "gestures")
    app._card(
        page,
        "Gesture provider",
        "SwipeSwitch uses one shared libinput listener after checking device readability; "
        "known competing handlers are reported without being changed.",
    )
    providers = [
        name for name in ("touchegg", "libinput-gestures", "fusuma", "gebaar") if shutil.which(name)
    ]
    app._card(
        page,
        "Detected providers",
        ", ".join(providers) if providers else "No supported external gesture provider detected.",
    )
    status_card = app._card(
        page,
        "SwipeSwitch service",
        "Gesture input is owned by one explicitly started service. Other handlers are "
        "only reported; Kali UX never disables or reconfigures them automatically.",
    )
    app.swipeswitch_status_label = app.Gtk.Label(label="Status: Stopped")
    app.swipeswitch_status_label.set_halign(app.Gtk.Align.START)
    status_card.pack_start(app.swipeswitch_status_label, False, False, 0)

    actions = app.Gtk.Box(spacing=8)
    page.pack_start(actions, False, False, 0)
    app.swipeswitch_button = app._button(actions, "Start SwipeSwitch", app.toggle_swipeswitch)
    app._bind_feature_control("window_switcher", app.swipeswitch_button)
    app.swipeswitch_restart_button = app._button(
        actions, "Restart", app.restart_swipeswitch
    )
    app._bind_feature_control("window_switcher", app.swipeswitch_restart_button)
    app._button(actions, "Scan conflicts", app.show_gesture_conflicts)
    app._button(actions, "Check touchpad", app.check_swipeswitch_environment)
    app._button(actions, "View log", app.show_swipeswitch_log)

    app.swipeswitch_autostart_check = app.Gtk.CheckButton(
        label="Start SwipeSwitch automatically when I log in"
    )
    app.swipeswitch_autostart_check.set_active(is_autostart_enabled())
    app.swipeswitch_autostart_check.connect(
        "toggled", lambda w: app.toggle_swipeswitch_autostart(w)
    )
    app._bind_feature_control("window_switcher", app.swipeswitch_autostart_check)
    page.pack_start(app.swipeswitch_autostart_check, False, False, 0)

    ref = app.Gtk.Expander(label="Gesture reference")
    ref_label = app.Gtk.Label(
        label=(
            "• 3-finger horizontal swipe: MRU window switcher (release to switch)\n"
            "• 3-finger swipe up: Task View (or restore if Show Desktop is active)\n"
            "• 3-finger swipe down: Show Desktop (minimizes visible windows)\n"
            "• 4-finger horizontal swipe: Switch virtual workspaces"
        )
    )
    ref_label.set_halign(app.Gtk.Align.START)
    ref_label.set_line_wrap(True)
    ref_label.get_style_context().add_class("muted")
    ref.add(ref_label)
    page.pack_start(ref, False, False, 0)

    app._card(
        page,
        "SwipeSwitch preferences",
        "Configure touchpad device, sensitivity, timing, and theme, then save to reload live.",
    )
    cfg = app.swipeswitch_config
    grid = app.Gtk.Grid(column_spacing=12, row_spacing=8)
    page.pack_start(grid, False, False, 0)

    def _add_switch(row_idx, label_text, initial):
        lbl = app.Gtk.Label(label=label_text)
        lbl.set_halign(app.Gtk.Align.START)
        sw = app.Gtk.Switch()
        sw.set_active(bool(initial))
        sw.set_halign(app.Gtk.Align.END)
        sw.connect("notify::active", lambda *_: app._mark_swipeswitch_dirty(True))
        app._bind_feature_control("window_switcher", sw)
        grid.attach(lbl, 0, row_idx, 1, 1)
        grid.attach(sw, 1, row_idx, 1, 1)
        return sw

    def _add_spin(row_idx, label_text, min_v, max_v, step_v, initial, digits=0):
        lbl = app.Gtk.Label(label=label_text)
        lbl.set_halign(app.Gtk.Align.START)
        spin = app.Gtk.SpinButton.new_with_range(min_v, max_v, step_v)
        spin.set_digits(digits)
        spin.set_value(initial)
        spin.connect("value-changed", lambda *_: app._mark_swipeswitch_dirty(True))
        app._bind_feature_control("window_switcher", spin)
        grid.attach(lbl, 0, row_idx, 1, 1)
        grid.attach(spin, 1, row_idx, 1, 1)
        return spin

    def _add_combo(row_idx, label_text, options, current):
        lbl = app.Gtk.Label(label=label_text)
        lbl.set_halign(app.Gtk.Align.START)
        combo = app.Gtk.ComboBoxText()
        for opt in options:
            combo.append_text(opt)
        combo.set_active(options.index(current) if current in options else 0)
        combo.connect("changed", lambda *_: app._mark_swipeswitch_dirty(True))
        app._bind_feature_control("window_switcher", combo)
        grid.attach(lbl, 0, row_idx, 1, 1)
        grid.attach(combo, 1, row_idx, 1, 1)
        return combo

    devices = app.available_touchpad_devices()
    if cfg.touchpad_device not in devices:
        devices.append(cfg.touchpad_device)
    app.ss_device = _add_combo(0, "Touchpad device", devices, cfg.touchpad_device)
    app.ss_invert = _add_switch(1, "Invert swipe direction", cfg.invert_direction)
    app.ss_workspace = _add_switch(2, "Current workspace only", cfg.current_workspace_only)
    app.ss_wrap = _add_switch(3, "Wrap workspaces", cfg.workspace_wrap)
    app.ss_thumbnails = _add_switch(4, "Show window thumbnails", cfg.thumbnails)
    app.ss_unaccel = _add_switch(5, "Use unaccelerated deltas", cfg.use_unaccelerated)
    app.ss_step = _add_spin(6, "Sensitivity (step px)", 20, 300, 5, cfg.step_px)
    app.ss_threshold = _add_spin(7, "Show threshold (px)", 10, 150, 5, cfg.show_threshold_px)
    app.ss_flick = _add_spin(8, "Flick minimum (px)", 10, 150, 5, cfg.flick_min_px)
    app.ss_timeout = _add_spin(9, "Gesture timeout (s)", 0.5, 10.0, 0.5, cfg.gesture_timeout, digits=1)
    app.ss_thumb_budget = _add_spin(10, "Thumbnail budget (ms)", 20, 1000, 10, cfg.thumb_budget_ms)
    app.ss_order = _add_combo(11, "Window order", ["mru", "fixed"], cfg.order)
    app.ss_theme = _add_combo(12, "Overlay theme", ["auto", "dark", "light"], cfg.theme)
    app.ss_monitor = _add_combo(13, "Overlay monitor", ["primary", "pointer"], cfg.monitor)

    footer_row = app.Gtk.Box(spacing=10)
    page.pack_start(footer_row, False, False, 0)
    save_btn = app._button(footer_row, "Save & reload SwipeSwitch", app.save_swipeswitch_settings)
    app._bind_feature_control("window_switcher", save_btn)
    reset_btn = app._button(footer_row, "Reset to defaults", app.reset_swipeswitch_settings)
    app._bind_feature_control("window_switcher", reset_btn)
    app.ss_dirty_label = app.Gtk.Label(label="")
    app.ss_dirty_label.get_style_context().add_class("muted")
    footer_row.pack_end(app.ss_dirty_label, False, False, 0)
    app._mark_swipeswitch_dirty(False)


def privacy(app):
    page = app._page("Privacy", "privacy")
    app._card(
        page,
        "Clipboard history",
        "Clipboard capture is opt-in and held in memory only. Window previews are "
        "captured locally on demand and are not persisted. Neither payloads nor titles "
        "are written to diagnostic logs.",
    )
    app._button(page, "Open clipboard controls", lambda: app.show_page("clipboard"))
    app._card(
        page,
        "Data collection",
        "Kali UX does not collect telemetry. Clipboard persistence and automatic "
        "sensitive-field detection are intentionally not implemented.",
    )


def diagnostics_page(app):
    page = app._page("Diagnostics", "diagnostics")
    app._card(
        page,
        "Desktop health",
        "Review detected platform capabilities, feature requirements and known "
        "integration limitations. Diagnostics are read-only.",
    )
    app._button(page, "View diagnostic report", app.show_diagnostics)
    app._button(page, "Refresh detected capabilities", app.refresh_diagnostics)


def about(app):
    page = app._page("About", "about")
    app._card(
        page,
        "Kali UX",
        "A modular desktop-experience enhancement suite for Kali Linux. "
        "The initial target is XFCE on X11, with xfwm4 remaining the authoritative window manager.",
    )
    app._button(page, "Show implementation status", app.show_status)
    app._button(page, "Open configuration folder", app.open_config_folder)
