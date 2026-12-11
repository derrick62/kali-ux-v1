"""GTK3 page composition for the Kali UX Control Center."""

from kali_ux.features.snap_assist.diagrams import make_snap_diagram


def windows(app):
    page = app._page("Windows", "windows")
    app._card(
        page,
        "Window overview and snapping",
        "Task View uses libwnck to inspect windows. Snap presets request geometry "
        "changes through wmctrl; xfwm4 remains authoritative.",
    )
    row = app.Gtk.Box(spacing=8)
    page.pack_start(row, False, False, 0)
    app._bind_feature_control(
        "window_overview", app._button(row, "Open Task View", app.show_task_view)
    )
    app._bind_feature_control(
        "window_overview", app._button(row, "Refresh window list", app.refresh_windows)
    )
    app.window_list = app.Gtk.ListBox()
    app.window_list.set_selection_mode(app.Gtk.SelectionMode.NONE)
    app._bind_feature_control("window_overview", app.window_list)
    scroll = app.Gtk.ScrolledWindow()
    scroll.set_min_content_height(170)
    scroll.add(app.window_list)
    page.pack_start(scroll, True, True, 0)
    app._card(
        page,
        "Snap Assist",
        "Choose a target window and layout. Display work-area and "
        "multi-monitor calibration will be refined during live desktop testing.",
    )
    target_row = app.Gtk.Box(spacing=8)
    page.pack_start(target_row, False, False, 0)
    target_row.pack_start(app.Gtk.Label(label="Target window:"), False, False, 0)
    app.snap_target_combo = app.Gtk.ComboBoxText()
    app._bind_feature_control("snap_assist", app.snap_target_combo)
    target_row.pack_start(app.snap_target_combo, True, True, 0)
    app.refresh_windows()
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
        app._button(shortcut_row, "Bind Super+Arrow shortcuts", app.bind_snap_shortcuts),
    )
    app.snap_suggestions = app.Gtk.Box(orientation=app.Gtk.Orientation.VERTICAL, spacing=6)
    page.pack_start(app.snap_suggestions, False, False, 0)
