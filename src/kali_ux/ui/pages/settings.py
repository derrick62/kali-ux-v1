"""GTK3 SwipeSwitch, diagnostics, and about pages for the minimal Kali UX Control Center."""

import shutil

from kali_ux.features.window_switcher.autostart import is_autostart_enabled


def gestures(app):
    page = app._page("SwipeSwitch", "gestures")
    toggles_card = app._card(
        page,
        "SwipeSwitch features",
        "Enable SwipeSwitch, Task View, and Window Peek thumbnails. "
        "Known competing gesture handlers are reported without being changed.",
    )
    for key, label_text in (
        ("window_switcher", "Enable SwipeSwitch (3- and 4-finger touchpad gestures)"),
        ("window_overview", "Enable Task View (3-finger swipe up)"),
        ("window_peek", "Enable Window Peek thumbnails"),
    ):
        feature = app.model.get_feature(key)
        row = app.Gtk.Box(spacing=10)
        lbl = app.Gtk.Label(label=label_text)
        lbl.set_halign(app.Gtk.Align.START)
        sw = app.Gtk.Switch()
        sw.set_active(bool(feature["enabled"]))
        sw.set_sensitive(bool(feature["available"] or feature["enabled"]))
        sw.connect("notify::active", app._on_feature_switch, key)
        row.pack_start(lbl, True, True, 0)
        row.pack_end(sw, False, False, 0)
        toggles_card.pack_start(row, False, False, 0)

    providers = [
        name for name in ("touchegg", "libinput-gestures", "fusuma", "gebaar") if shutil.which(name)
    ]
    if providers:
        app._card(
            page,
            "Detected external gesture providers",
            ", ".join(providers) + " (reported only; Kali UX never modifies them).",
        )

    status_card = app._card(
        page,
        "SwipeSwitch service",
        "Start SwipeSwitch now or enable login startup so gestures work as soon as you sign in.",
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


def quick_panel_focus(app):
    page = app._page("Quick Panel & Focus", "quick-panel")
    toggles_card = app._card(
        page,
        "Quick Panel & Focus Mode",
        "Floating Action-Center controls (audio, Wi-Fi, Bluetooth, brightness, power) "
        "and reversible XFCE Do-Not-Disturb focus sessions.",
    )
    for key, label_text in (
        ("quick_panel", "Enable Quick Panel (floating popup & Super+A)"),
        ("focus_tools", "Enable Focus Mode (Do-Not-Disturb & timed sessions)"),
    ):
        feature = app.model.get_feature(key)
        row = app.Gtk.Box(spacing=10)
        lbl = app.Gtk.Label(label=label_text)
        lbl.set_halign(app.Gtk.Align.START)
        sw = app.Gtk.Switch()
        sw.set_active(bool(feature["enabled"]))
        sw.set_sensitive(bool(feature["available"] or feature["enabled"]))
        sw.connect("notify::active", app._on_feature_switch, key)
        row.pack_start(lbl, True, True, 0)
        row.pack_end(sw, False, False, 0)
        toggles_card.pack_start(row, False, False, 0)

    qp_card = app._card(
        page,
        "Quick Panel",
        "Open the floating Quick Panel anywhere on your desktop or bind Super+A.",
    )
    app.quick_status_label = app.Gtk.Label(label="")
    app.quick_status_label.set_halign(app.Gtk.Align.START)
    app.quick_status_label.get_style_context().add_class("muted")
    qp_card.pack_start(app.quick_status_label, False, False, 0)
    qp_actions = app.Gtk.Box(spacing=8)
    page.pack_start(qp_actions, False, False, 0)
    app._bind_feature_control(
        "quick_panel",
        app._button(qp_actions, "Open Quick Panel", app.open_quick_panel),
    )
    app._bind_feature_control(
        "quick_panel",
        app._button(qp_actions, "Bind Super+A shortcut", app.bind_quick_panel_shortcut),
    )
    app._button(qp_actions, "Refresh status", app.refresh_quick_status)
    app.refresh_quick_status()

    focus_card = app._card(
        page,
        "Focus Mode (Do Not Disturb)",
        "Temporarily pauses XFCE desktop notifications and restores them when the timer ends.",
    )
    app.focus_status_label = app.Gtk.Label(label="Status: Notifications active")
    app.focus_status_label.set_halign(app.Gtk.Align.START)
    focus_card.pack_start(app.focus_status_label, False, False, 0)

    focus_row = app.Gtk.Box(spacing=8)
    page.pack_start(focus_row, False, False, 0)
    focus_row.pack_start(app.Gtk.Label(label="Duration (min):"), False, False, 0)
    app.focus_duration = app.Gtk.SpinButton.new_with_range(5, 180, 5)
    app.focus_duration.set_value(25)
    app._bind_feature_control("focus_tools", app.focus_duration)
    focus_row.pack_start(app.focus_duration, False, False, 0)
    app._bind_feature_control(
        "focus_tools",
        app._button(focus_row, "Start Focus session", app.start_focus_session),
    )
    app._bind_feature_control(
        "focus_tools",
        app._button(focus_row, "Restore notifications", app.disable_focus),
    )
    app._update_focus_status_label()


def diagnostics_page(app):
    page = app._page("Diagnostics", "diagnostics")
    app._card(
        page,
        "Desktop health",
        "Review detected X11/XFCE capabilities, touchpad access, and gesture conflicts. "
        "Diagnostics are read-only.",
    )
    row = app.Gtk.Box(spacing=8)
    page.pack_start(row, False, False, 0)
    app._button(row, "View diagnostic report", app.show_diagnostics)
    app._button(row, "Refresh capabilities", app.refresh_diagnostics)
    app._button(row, "Open config folder", app.open_config_folder)


def about(app):
    page = app._page("About", "about")
    app._card(
        page,
        "Kali UX",
        "Focused desktop interactions for Kali Linux XFCE on X11: "
        "SwipeSwitch gesture navigation, clean Snap Assist window tiling, and minimal settings. "
        "xfwm4 remains the authoritative window manager.",
    )
    app._button(page, "Show implementation status", app.show_status)
