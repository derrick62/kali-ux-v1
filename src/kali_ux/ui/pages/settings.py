"""Modernized GTK3 Control Center pages using inset preference groups and status pills."""

import shutil
from pathlib import Path

from kali_ux import __version__
from kali_ux.diagnostics.report import build_report
from kali_ux.features.quick_panel.autostart import is_panel_tray_autostart_enabled
from kali_ux.features.window_switcher.autostart import is_autostart_enabled


def gestures(app):
    page = app._page(
        "SwipeSwitch",
        "gestures",
        icon_name="input-touchpad-symbolic",
        subtitle="Three- and four-finger touchpad window switching, Task View, and workspace gestures.",
    )

    # 1. Feature toggles
    toggles_group = app._group(page, "Features")
    for key, title, sub in (
        ("window_switcher", "SwipeSwitch gestures", "Enable 3- and 4-finger touchpad navigation"),
        ("window_overview", "Task View", "3-finger swipe up opens the window overview grid"),
        ("window_peek", "Window thumbnails", "Capture live window previews in Switcher & Task View"),
    ):
        feature = app.model.get_feature(key)
        sw = app.Gtk.Switch()
        sw.set_active(bool(feature["enabled"]))
        sw.set_sensitive(bool(feature["available"] or feature["enabled"]))
        sw.connect("notify::active", app._on_feature_switch, key)
        app._row(toggles_group, title, sub, sw)

    # 2. Service & startup
    svc_group = app._group(page, "Background Service")
    app.swipeswitch_status_label = app._status_pill("Stopped", False)
    svc_actions = app.Gtk.Box(spacing=8)
    svc_actions.pack_start(app.swipeswitch_status_label, False, False, 0)
    app.swipeswitch_button = app._button(svc_actions, "Start SwipeSwitch", app.toggle_swipeswitch)
    app._bind_feature_control("window_switcher", app.swipeswitch_button)
    app.swipeswitch_restart_button = app._button(svc_actions, "Restart", app.restart_swipeswitch)
    app._bind_feature_control("window_switcher", app.swipeswitch_restart_button)
    app._row(
        svc_group,
        "SwipeSwitch engine",
        "Listens to touchpad gestures in your X11 session",
        svc_actions,
    )

    autostart_sw = app.Gtk.Switch()
    autostart_sw.set_active(is_autostart_enabled())
    autostart_sw.connect(
        "notify::active", lambda w, _p: app.toggle_swipeswitch_autostart(w)
    )
    app._bind_feature_control("window_switcher", autostart_sw)
    app.swipeswitch_autostart_check = autostart_sw
    app._row(
        svc_group,
        "Start on login",
        "Launch SwipeSwitch automatically when your desktop session starts",
        autostart_sw,
    )

    tools_box = app.Gtk.Box(spacing=6)
    app._button(tools_box, "Check touchpad", app.check_swipeswitch_environment)
    app._button(tools_box, "Scan conflicts", app.show_gesture_conflicts)
    app._button(tools_box, "View log", app.show_swipeswitch_log)
    app._row(svc_group, "Troubleshooting", "Verify input permissions and gesture daemons", tools_box)

    providers = [
        name for name in ("touchegg", "libinput-gestures", "fusuma", "gebaar") if shutil.which(name)
    ]
    if providers:
        app._row(
            svc_group,
            "External gesture tools detected",
            "Reported only — Kali UX never modifies them: " + ", ".join(providers),
        )

    # 3. Core preferences
    cfg = app.swipeswitch_config
    pref_group = app._group(page, "Behavior & Appearance")

    def _make_switch(initial):
        sw = app.Gtk.Switch()
        sw.set_active(bool(initial))
        sw.connect("notify::active", lambda *_: app._mark_swipeswitch_dirty(True))
        app._bind_feature_control("window_switcher", sw)
        return sw

    def _make_spin(min_v, max_v, step_v, initial, digits=0):
        spin = app.Gtk.SpinButton.new_with_range(min_v, max_v, step_v)
        spin.set_digits(digits)
        spin.set_value(initial)
        spin.connect("value-changed", lambda *_: app._mark_swipeswitch_dirty(True))
        app._bind_feature_control("window_switcher", spin)
        return spin

    def _make_combo(options, current):
        combo = app.Gtk.ComboBoxText()
        for opt in options:
            combo.append_text(opt)
        combo.set_active(options.index(current) if current in options else 0)
        combo.connect("changed", lambda *_: app._mark_swipeswitch_dirty(True))
        app._bind_feature_control("window_switcher", combo)
        return combo

    devices = app.available_touchpad_devices()
    if cfg.touchpad_device not in devices:
        devices.append(cfg.touchpad_device)
    app.ss_device = _make_combo(devices, cfg.touchpad_device)
    app._row(pref_group, "Touchpad device", "Auto-detect or target a specific /dev/input/event* node", app.ss_device)

    app.ss_theme = _make_combo(["auto", "dark", "light"], cfg.theme)
    app._row(pref_group, "Overlay theme", "Match desktop theme or force dark/light glass", app.ss_theme)

    app.ss_monitor = _make_combo(["primary", "pointer"], cfg.monitor)
    app._row(pref_group, "Overlay monitor", "Show Switcher & Task View on primary or pointer display", app.ss_monitor)

    app.ss_order = _make_combo(["mru", "fixed"], cfg.order)
    app._row(pref_group, "Window order", "Most recently used (MRU) or fixed window order", app.ss_order)

    app.ss_invert = _make_switch(cfg.invert_direction)
    app._row(pref_group, "Invert swipe direction", "Reverse horizontal swipe direction", app.ss_invert)

    app.ss_workspace = _make_switch(cfg.current_workspace_only)
    app._row(pref_group, "Current workspace only", "Limit window switcher to the active workspace", app.ss_workspace)

    app.ss_wrap = _make_switch(cfg.workspace_wrap)
    app._row(pref_group, "Wrap workspaces", "4-finger swipe wraps from last workspace to first", app.ss_wrap)

    app.ss_thumbnails = _make_switch(cfg.thumbnails)
    app._row(pref_group, "Show window thumbnails", "Display live window previews in cards", app.ss_thumbnails)

    app.ss_unaccel = _make_switch(cfg.use_unaccelerated)
    app._row(pref_group, "Use unaccelerated deltas", "Use raw libinput pointer deltas for gesture tracking", app.ss_unaccel)

    # 4. Progressive disclosure for advanced tuning + gesture reference
    adv_exp = app.Gtk.Expander(label="Advanced gesture tuning")
    adv_group = app.Gtk.ListBox()
    adv_group.set_selection_mode(app.Gtk.SelectionMode.NONE)
    adv_group.get_style_context().add_class("settings-group")
    app.ss_step = _make_spin(20, 300, 5, cfg.step_px)
    app._row(adv_group, "Sensitivity (step px)", "Horizontal distance per window step", app.ss_step)
    app.ss_threshold = _make_spin(10, 150, 5, cfg.show_threshold_px)
    app._row(adv_group, "Show threshold (px)", "Minimum swipe before overlay appears", app.ss_threshold)
    app.ss_flick = _make_spin(10, 150, 5, cfg.flick_min_px)
    app._row(adv_group, "Flick minimum (px)", "Minimum quick swipe distance", app.ss_flick)
    app.ss_timeout = _make_spin(0.5, 10.0, 0.5, cfg.gesture_timeout, digits=1)
    app._row(adv_group, "Gesture timeout (s)", "Cancel stalled gesture after inactivity", app.ss_timeout)
    app.ss_thumb_budget = _make_spin(20, 1000, 10, cfg.thumb_budget_ms)
    app._row(adv_group, "Thumbnail budget (ms)", "Maximum time per frame spent capturing previews", app.ss_thumb_budget)
    adv_exp.add(adv_group)
    page.pack_start(adv_exp, False, False, 0)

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

    footer_row = app.Gtk.Box(spacing=10)
    page.pack_start(footer_row, False, False, 0)
    app.ss_dirty_label = app.Gtk.Label(label="")
    app.ss_dirty_label.get_style_context().add_class("muted")
    footer_row.pack_start(app.ss_dirty_label, True, True, 0)
    app.ss_dirty_label.set_halign(app.Gtk.Align.START)
    reset_btn = app._button(footer_row, "Reset defaults", app.reset_swipeswitch_settings)
    app._bind_feature_control("window_switcher", reset_btn)
    save_btn = app._button(footer_row, "Save & Apply", app.save_swipeswitch_settings)
    save_btn.get_style_context().add_class("suggested-action")
    app._bind_feature_control("window_switcher", save_btn)
    app._mark_swipeswitch_dirty(False)


def quick_panel_focus(app):
    page = app._page(
        "Quick Panel & Focus",
        "quick-panel",
        icon_name="preferences-system-symbolic",
        subtitle="Action-Center quick toggles on your Kali panel and timed Do-Not-Disturb focus sessions.",
    )

    # 1. Quick Panel group
    qp_group = app._group(page, "Quick Panel")
    qp_feature = app.model.get_feature("quick_panel")
    qp_sw = app.Gtk.Switch()
    qp_sw.set_active(bool(qp_feature["enabled"]))
    qp_sw.set_sensitive(bool(qp_feature["available"] or qp_feature["enabled"]))
    qp_sw.connect("notify::active", app._on_feature_switch, "quick_panel")
    app._row(qp_group, "Enable Quick Panel", "Audio, Wi-Fi, Bluetooth, brightness, and power controls", qp_sw)

    app.panel_tray_status_label = app._status_pill("Stopped", False)
    tray_box = app.Gtk.Box(spacing=8)
    tray_box.pack_start(app.panel_tray_status_label, False, False, 0)
    app.panel_tray_button = app._button(tray_box, "Show Panel Icon", app.toggle_panel_tray)
    app._bind_feature_control("quick_panel", app.panel_tray_button)
    app._row(qp_group, "Kali panel tray button", "1-click access directly from your main Kali panel", tray_box)

    tray_auto_sw = app.Gtk.Switch()
    tray_auto_sw.set_active(is_panel_tray_autostart_enabled())
    tray_auto_sw.connect(
        "notify::active", lambda w, _p: app.toggle_panel_tray_autostart(w)
    )
    app._bind_feature_control("quick_panel", tray_auto_sw)
    app.panel_tray_autostart_check = tray_auto_sw
    app._row(
        qp_group,
        "Show icon on login",
        "Keep the Quick Panel button in your Kali panel automatically at login",
        tray_auto_sw,
    )

    qp_btns = app.Gtk.Box(spacing=6)
    app._bind_feature_control("quick_panel", app._button(qp_btns, "Open popup", app.open_quick_panel))
    app._bind_feature_control("quick_panel", app._button(qp_btns, "Bind Super+A", app.bind_quick_panel_shortcut))
    app._button(qp_btns, "Refresh", app.refresh_quick_status)
    app.quick_status_label = app.Gtk.Label(label="")
    app.quick_status_label.set_halign(app.Gtk.Align.START)
    app.quick_status_label.get_style_context().add_class("muted")
    app._row(qp_group, "Quick actions & live status", None, qp_btns)
    status_row = app.Gtk.ListBoxRow()
    app.quick_status_label.set_margin_start(14)
    app.quick_status_label.set_margin_end(14)
    app.quick_status_label.set_margin_top(6)
    app.quick_status_label.set_margin_bottom(10)
    status_row.add(app.quick_status_label)
    qp_group.add(status_row)
    app.refresh_quick_status()

    # 2. Focus Mode group
    focus_group = app._group(page, "Focus Mode (Do Not Disturb)")
    ft_feature = app.model.get_feature("focus_tools")
    ft_sw = app.Gtk.Switch()
    ft_sw.set_active(bool(ft_feature["enabled"]))
    ft_sw.set_sensitive(bool(ft_feature["available"] or ft_feature["enabled"]))
    ft_sw.connect("notify::active", app._on_feature_switch, "focus_tools")
    app._row(focus_group, "Enable Focus Mode", "Temporarily silence XFCE desktop notifications", ft_sw)

    app.focus_status_label = app._status_pill("Notifications active", False)
    focus_ctl = app.Gtk.Box(spacing=8)
    focus_ctl.pack_start(app.focus_status_label, False, False, 0)
    app._row(focus_group, "Session status", "Continues running even if you close this window", focus_ctl)

    app.focus_duration = app.Gtk.SpinButton.new_with_range(5, 180, 5)
    app.focus_duration.set_value(25)
    app._bind_feature_control("focus_tools", app.focus_duration)
    app._row(focus_group, "Session duration (minutes)", "Automatically restores notifications when timer ends", app.focus_duration)

    focus_btns = app.Gtk.Box(spacing=8)
    start_focus_btn = app._button(focus_btns, "Start Focus session", app.start_focus_session)
    start_focus_btn.get_style_context().add_class("suggested-action")
    app._bind_feature_control("focus_tools", start_focus_btn)
    app._bind_feature_control("focus_tools", app._button(focus_btns, "Restore notifications", app.disable_focus))
    app._row(focus_group, "Session controls", None, focus_btns)
    app._update_focus_status_label()


def diagnostics_page(app):
    page = app._page(
        "Diagnostics",
        "diagnostics",
        icon_name="utilities-system-monitor-symbolic",
        subtitle="Read-only environment health, touchpad permissions, and gesture conflict checks.",
    )
    app._diag_group = app._group(page, "Environment Health")

    def _render():
        for child in app._diag_group.get_children():
            app._diag_group.remove(child)
        try:
            report = build_report()
        except Exception as exc:
            app._row(app._diag_group, "Diagnostics error", str(exc))
            app._diag_group.show_all()
            return
        plat = report.get("platform", {})
        checks = (
            ("X11 display session", bool(plat.get("x11")), "Required for window & gesture hooks", True),
            ("XFCE / xfwm4", bool(plat.get("xfwm4")), "Window manager & notification settings", True),
            ("Touchpad access", bool(plat.get("input_access")), "Add user to 'input' group if missing", False),
            ("wmctrl & xprop", bool(plat.get("wmctrl")), "Used for Snap Assist window placement", True),
        )
        for title, ok, sub, critical in checks:
            pill = app._status_pill("OK" if ok else ("Missing" if critical else "Needs setup"), ok)
            if not ok and not critical:
                app._update_pill(pill, "Needs setup", "warn")
            app._row(app._diag_group, title, sub, pill)

        conflicts = [p["name"] for p in report.get("gesture_providers", []) if p.get("may_conflict")]
        conflict_pill = app._status_pill("None" if not conflicts else ", ".join(conflicts), not conflicts)
        if conflicts:
            app._update_pill(conflict_pill, ", ".join(conflicts), "warn")
        app._row(app._diag_group, "Conflicting gesture daemons", "External services that may intercept touchpad swipes", conflict_pill)
        app._diag_group.show_all()

    app.render_diagnostics = _render
    _render()

    actions = app.Gtk.Box(spacing=8)
    page.pack_start(actions, False, False, 0)
    refresh_btn = app._button(actions, "Refresh checks", app.refresh_diagnostics)
    refresh_btn.get_style_context().add_class("suggested-action")
    app._button(actions, "Copy report", app.copy_diagnostics)
    app._button(actions, "View raw JSON", app.show_diagnostics)
    app._button(actions, "Open config folder", app.open_config_folder)


def about(app):
    page = app._page(
        "About",
        "about",
        icon_name="help-about-symbolic",
        subtitle="Thoughtful desktop interactions for Kali Linux XFCE on X11.",
    )
    group = app._group(page, "Kali UX")

    local_icon = Path(__file__).resolve().parents[4] / "packaging" / "icons" / "kali-ux.svg"
    icon = (
        app.Gtk.Image.new_from_file(str(local_icon))
        if local_icon.is_file()
        else app.Gtk.Image.new_from_icon_name("kali-ux", app.Gtk.IconSize.DIALOG)
    )
    app._row(group, f"Kali UX {__version__}", "SwipeSwitch · Snap Assist · Quick Panel · Focus Mode", icon)
    gh_btn = app.Gtk.LinkButton.new_with_label(
        "https://github.com/derrick62/kali-ux-v1", "GitHub"
    )
    app._row(
        group,
        "Developer & Maintainer",
        "Derick (derrick62) · derick62@users.noreply.github.com",
        gh_btn,
    )
    app._row(group, "License & Window Manager", "MIT License · xfwm4 remains authoritative")
    open_cfg_btn = app.Gtk.Button(label="Open folder")
    open_cfg_btn.connect("clicked", lambda *_: app.open_config_folder())
    app._row(group, "Configuration", "User-owned XDG files under ~/.config/kali-ux", open_cfg_btn)
