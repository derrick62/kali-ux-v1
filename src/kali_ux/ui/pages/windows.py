"""Modernized GTK3 Snap Assist and window management page."""

from kali_ux.features.snap_assist.autostart import is_snap_autostart_enabled
from kali_ux.features.snap_assist.diagrams import make_snap_diagram


def windows(app):
    page = app._page(
        "Snap Assist",
        "windows",
        icon_name="view-grid-symbolic",
        subtitle="Windows 11-style top Snap Bar, edge-tile Snap Assist, and keyboard layouts for xfwm4.",
    )

    # 1. Snap Assist service & shortcuts
    snap_group = app._group(page, "Snap Assist")
    snap_feature = app.model.get_feature("snap_assist")
    snap_sw = app.Gtk.Switch()
    snap_sw.set_active(bool(snap_feature["enabled"]))
    snap_sw.set_sensitive(bool(snap_feature["available"] or snap_feature["enabled"]))
    snap_sw.connect("notify::active", app._on_feature_switch, "snap_assist")
    app._row(
        snap_group,
        "Enable Snap Assist",
        "Offer remaining-space window suggestions and top-center Snap Bar",
        snap_sw,
    )

    app.snap_watcher_status_label = app._status_pill("Stopped", False)
    watcher_box = app.Gtk.Box(spacing=8)
    watcher_box.pack_start(app.snap_watcher_status_label, False, False, 0)
    app.snap_watcher_button = app._button(
        watcher_box, "Start Edge Watcher", app.toggle_snap_watcher
    )
    app._bind_feature_control("snap_assist", app.snap_watcher_button)
    app._row(
        snap_group,
        "Edge Watcher & Snap Bar",
        "Triggers Snap Assist on edge drop and shows the Snap Bar when dragging to top-center",
        watcher_box,
    )

    snap_auto_sw = app.Gtk.Switch()
    snap_auto_sw.set_active(is_snap_autostart_enabled())
    snap_auto_sw.connect("notify::active", lambda w, _p: app.toggle_snap_autostart(w))
    app._bind_feature_control("snap_assist", snap_auto_sw)
    app.snap_autostart_check = snap_auto_sw
    app._row(
        snap_group,
        "Start on login",
        "Run Snap Assist edge watcher automatically when your session starts",
        snap_auto_sw,
    )

    shortcut_btn = app.Gtk.Button(label="Bind Super+Arrow & Super+Z")
    shortcut_btn.connect("clicked", lambda *_: app.bind_snap_shortcuts())
    app._bind_feature_control("snap_assist", shortcut_btn)
    app._row(
        snap_group,
        "Keyboard shortcuts",
        "Map Super+Arrows to native xfwm4 tiling and Super+Z to Snap Layouts",
        shortcut_btn,
    )

    # 2. Manual snap presets
    snap_panel = app._group(page, "Quick Snap")
    app.snap_target_combo = app.Gtk.ComboBoxText()
    app._bind_feature_control("snap_assist", app.snap_target_combo)
    app._row(snap_panel, "Target window", "Window to place when clicking a preset below", app.snap_target_combo)

    presets_row = app.Gtk.ListBoxRow()
    presets_wrap = app.Gtk.Box(orientation=app.Gtk.Orientation.VERTICAL, spacing=10)
    presets_wrap.get_style_context().add_class("settings-row")
    snapgrid = app.Gtk.Grid(column_spacing=8, row_spacing=8)
    snapgrid.set_column_homogeneous(True)
    presets = [
        "left",
        "right",
        "top",
        "bottom",
        "top-left",
        "top-right",
        "bottom-left",
        "bottom-right",
    ]
    for i, p in enumerate(presets):
        b = app.Gtk.Button()
        box = app.Gtk.Box(orientation=app.Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(make_snap_diagram(app.Gtk, p, width=36, height=22), False, False, 0)
        box.pack_start(app.Gtk.Label(label=p.replace("-", " ").title()), False, False, 0)
        b.add(box)
        b.connect("clicked", lambda _b, preset=p: app.snap_active(preset))
        app._bind_feature_control("snap_assist", b)
        snapgrid.attach(b, i % 4, i // 4, 1, 1)
    presets_wrap.pack_start(snapgrid, False, False, 0)
    app.snap_suggestions = app.Gtk.Box(orientation=app.Gtk.Orientation.VERTICAL, spacing=6)
    presets_wrap.pack_start(app.snap_suggestions, False, False, 0)
    presets_row.add(presets_wrap)
    snap_panel.add(presets_row)

    # 3. Open windows & Task View
    win_group = app._group(page, "Open Windows")
    win_actions = app.Gtk.Box(spacing=8)
    app._bind_feature_control(
        "window_overview", app._button(win_actions, "Open Task View", app.show_task_view)
    )
    app._bind_feature_control(
        "window_overview", app._button(win_actions, "Refresh", app.refresh_windows)
    )
    app._row(win_group, "Window overview", "Inspect or activate open windows on your desktop", win_actions)

    list_row = app.Gtk.ListBoxRow()
    app.window_list = app.Gtk.ListBox()
    app.window_list.set_selection_mode(app.Gtk.SelectionMode.NONE)
    app._bind_feature_control("window_overview", app.window_list)
    scroll = app.Gtk.ScrolledWindow()
    scroll.set_min_content_height(150)
    scroll.add(app.window_list)
    list_row.add(scroll)
    win_group.add(list_row)
    app.refresh_windows()
