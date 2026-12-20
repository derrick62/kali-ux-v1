"""GTK3 Snap Assist and window overview page for the Kali UX Control Center."""

from kali_ux.features.snap_assist.autostart import is_snap_autostart_enabled
from kali_ux.features.snap_assist.diagrams import make_snap_diagram


def windows(app):
    page = app._page("Snap Assist", "windows")
    snap_card = app._card(
        page,
        "Snap Assist",
        "Clean window snapping and remaining-space suggestions using monitor work-area "
        "geometry via wmctrl. xfwm4 remains authoritative.",
    )
    snap_feature = app.model.get_feature("snap_assist")
    toggle_row = app.Gtk.Box(spacing=10)
    toggle_lbl = app.Gtk.Label(label="Enable Snap Assist")
    toggle_lbl.set_halign(app.Gtk.Align.START)
    snap_sw = app.Gtk.Switch()
    snap_sw.set_active(bool(snap_feature["enabled"]))
    snap_sw.set_sensitive(bool(snap_feature["available"] or snap_feature["enabled"]))
    snap_sw.connect("notify::active", app._on_feature_switch, "snap_assist")
    toggle_row.pack_start(toggle_lbl, True, True, 0)
    toggle_row.pack_end(snap_sw, False, False, 0)
    snap_card.pack_start(toggle_row, False, False, 0)

    app.snap_watcher_status_label = app.Gtk.Label(label="Edge watcher: Stopped")
    app.snap_watcher_status_label.set_halign(app.Gtk.Align.START)
    snap_card.pack_start(app.snap_watcher_status_label, False, False, 0)

    watcher_row = app.Gtk.Box(spacing=8)
    page.pack_start(watcher_row, False, False, 0)
    app.snap_watcher_button = app._button(
        watcher_row, "Start Edge Watcher", app.toggle_snap_watcher
    )
    app._bind_feature_control("snap_assist", app.snap_watcher_button)
    app.snap_autostart_check = app.Gtk.CheckButton(
        label="Start Snap Assist edge watcher automatically when I log in"
    )
    app.snap_autostart_check.set_active(is_snap_autostart_enabled())
    app.snap_autostart_check.connect("toggled", lambda w: app.toggle_snap_autostart(w))
    app._bind_feature_control("snap_assist", app.snap_autostart_check)
    page.pack_start(app.snap_autostart_check, False, False, 0)

    target_row = app.Gtk.Box(spacing=8)
    page.pack_start(target_row, False, False, 0)
    target_row.pack_start(app.Gtk.Label(label="Target window:"), False, False, 0)
    app.snap_target_combo = app.Gtk.ComboBoxText()
    app._bind_feature_control("snap_assist", app.snap_target_combo)
    target_row.pack_start(app.snap_target_combo, True, True, 0)

    snapgrid = app.Gtk.Grid(column_spacing=8, row_spacing=8)
    page.pack_start(snapgrid, False, False, 0)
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

    shortcut_row = app.Gtk.Box(spacing=8)
    page.pack_start(shortcut_row, False, False, 0)
    app._bind_feature_control(
        "snap_assist",
        app._button(shortcut_row, "Bind Super+Arrow & Super+Z shortcuts", app.bind_snap_shortcuts),
    )
    app._bind_feature_control(
        "window_overview",
        app._button(shortcut_row, "Open Task View", app.show_task_view),
    )
    app._bind_feature_control(
        "window_overview",
        app._button(shortcut_row, "Refresh window list", app.refresh_windows),
    )

    app.snap_suggestions = app.Gtk.Box(orientation=app.Gtk.Orientation.VERTICAL, spacing=6)
    page.pack_start(app.snap_suggestions, False, False, 0)

    app.window_list = app.Gtk.ListBox()
    app.window_list.set_selection_mode(app.Gtk.SelectionMode.NONE)
    app._bind_feature_control("window_overview", app.window_list)
    scroll = app.Gtk.ScrolledWindow()
    scroll.set_min_content_height(150)
    scroll.add(app.window_list)
    page.pack_start(scroll, True, True, 0)
    app.refresh_windows()
