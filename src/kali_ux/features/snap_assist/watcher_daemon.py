"""Background edge-snap and top-drag-bar watcher daemon for Snap Assist."""

from __future__ import annotations

import time

from kali_ux.features.snap_assist.drag_bar import Rect, TopDragBarTracker, top_bar_position
from kali_ux.features.snap_assist.layout_picker import SnapLayoutPicker
from kali_ux.features.snap_assist.layouts import (
    SnapTemplate,
    SnapZone,
    complementary_zones,
    zone_geometry,
)
from kali_ux.features.snap_assist.overlay import (
    SnapAssistOverlay,
    next_quarter_preset,
    order_snap_candidates,
)
from kali_ux.features.snap_assist.runner import _chain_remaining_zones
from kali_ux.features.snap_assist.service import SnapService
from kali_ux.features.snap_assist.watcher import SnapEdgeWatcher


def run_snap_watcher() -> int:
    """Watch for xfwm4 edge-tiles on the active window and open Snap Assist."""
    import os
    import signal

    from kali_ux.features.window_switcher.engine.activator import activate_window
    from kali_ux.features.window_switcher.engine.config import load_config
    from kali_ux.features.window_switcher.engine.helpers import LayoutEngine
    from kali_ux.platform.gtk import load_gtk3

    if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        print("Snap Assist watcher requires an active X11 session.")
        return 1

    Gdk, GLib, Gtk, _Pango, Wnck = load_gtk3()
    cfg = load_config()
    screen = Wnck.Screen.get_default()
    if screen is None:
        print("Could not connect to the X11 window manager.")
        return 1
    snap = SnapService()

    def _open_overlay(
        snapped_preset: str,
        excluded_xids: set[int],
        work_area: tuple[int, int, int, int],
        *,
        target_preset: str | None = None,
    ) -> None:
        screen.force_update()
        active_ws = screen.get_active_workspace()
        stacked = list(reversed(screen.get_windows_stacked() or []))
        mru_xids = [int(w.get_xid()) for w in stacked]
        raw_candidates = [
            win
            for win in (screen.get_windows() or [])
            if not win.is_skip_tasklist()
            and win.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)
            and int(win.get_xid()) not in excluded_xids
            and (active_ws is None or win.is_on_workspace(active_ws))
        ]
        candidates = order_snap_candidates(raw_candidates, mru_xids)
        if not candidates:
            return

        overlay_holder: dict[str, SnapAssistOverlay | None] = {"overlay": None}

        def _cleanup() -> None:
            ov = overlay_holder["overlay"]
            overlay_holder["overlay"] = None
            if ov is not None:
                GLib.idle_add(lambda: (ov.window.destroy(), False)[1])

        def _on_pick(picked_xid: int, chosen_target: str, wa: tuple[int, int, int, int]) -> None:
            watcher.suppress_next()
            snap.snap_window(hex(picked_xid), chosen_target, wa[2], wa[3], wa[0], wa[1])
            screen.force_update()
            live = next(
                (w for w in (screen.get_windows() or []) if int(w.get_xid()) == picked_xid),
                None,
            )
            if live is not None:
                activate_window(live, Gdk)
            rem_quarter = next_quarter_preset(snapped_preset, chosen_target)
            if rem_quarter is not None:
                _open_overlay(
                    snapped_preset,
                    excluded_xids | {picked_xid},
                    wa,
                    target_preset=rem_quarter,
                )

        overlay = SnapAssistOverlay(
            Gtk,
            Gdk,
            cfg,
            _on_pick,
            on_close=_cleanup,
            thumbnails_enabled=bool(cfg.thumbnails),
            GLib=GLib,
        )
        overlay_holder["overlay"] = overlay
        if not overlay.show(snapped_preset, candidates, work_area, target_preset=target_preset):
            _cleanup()

    def _on_tile(xid: int, preset: str, work_area: tuple[int, int, int, int]) -> None:
        _open_overlay(preset, {xid}, work_area)

    watcher = SnapEdgeWatcher(_on_tile)
    drag_tracker = TopDragBarTracker()
    drag_bar_holder: dict[str, object] = {"picker": None, "target_xid": None}
    drag_origin: dict[str, object] = {
        "xid": None,
        "pos": None,
        "size": None,
        "moved": False,
        "resized_only": False,
    }

    def _close_drag_bar() -> None:
        picker = drag_bar_holder["picker"]
        if picker is not None:
            drag_bar_holder["picker"] = None
            drag_bar_holder["target_xid"] = None
            picker.hide()
        drag_tracker.notify_closed()

    def _snap_dropped_window(
        target_xid: int,
        template: SnapTemplate,
        zone: SnapZone,
        wa_tuple: tuple[int, int, int, int],
    ) -> bool:
        watcher.suppress_next()
        geom = zone_geometry(zone, wa_tuple)
        if geom is None:
            return False
        snap.window_service.unmaximize(hex(target_xid))
        if not snap.window_service.set_geometry(hex(target_xid), *geom):
            return False
        screen.force_update()
        live = next(
            (w for w in (screen.get_windows() or []) if int(w.get_xid()) == target_xid),
            None,
        )
        if live is not None:
            activate_window(live, Gdk)
        rem = list(complementary_zones(template, zone))
        if rem:
            _chain_remaining_zones(
                Gtk,
                Gdk,
                Wnck,
                cfg,
                snap,
                screen,
                wa_tuple,
                rem,
                {target_xid},
                suppress_fn=watcher.suppress_next,
            )
        return False

    def _poll() -> bool:
        screen.force_update()
        active = screen.get_active_window()
        if active is None or active.is_skip_tasklist():
            return True

        display = Gdk.Display.get_default()
        seat = display.get_default_seat() if display else None
        pointer = seat.get_pointer() if seat else None
        pointer_dragging = False
        px = py = 0
        if pointer is not None:
            _scr, p_x, p_y = pointer.get_position()
            px, py = int(p_x), int(p_y)
        root = Gdk.get_default_root_window()
        if root is not None:
            try:
                _w, _rx, _ry, mask = root.get_pointer()
                pointer_dragging = bool(mask & Gdk.ModifierType.BUTTON1_MASK)
            except Exception:
                pointer_dragging = False

        monitor = (
            display.get_monitor_at_point(px, py)
            if display is not None and pointer is not None
            else LayoutEngine.pick_monitor(Gdk, cfg)
        )
        if monitor is None:
            monitor = LayoutEngine.pick_monitor(Gdk, cfg)
        rect = (
            monitor.get_workarea()
            if hasattr(monitor, "get_workarea")
            else monitor.get_geometry()
        )
        wa_tuple = (int(rect.x), int(rect.y), int(rect.width), int(rect.height))
        xid = int(active.get_xid())
        gx, gy, gw, gh = active.get_geometry()

        was_resize_only = False
        if pointer_dragging:
            if drag_origin["xid"] != xid or drag_origin["pos"] is None:
                drag_origin["xid"] = xid
                drag_origin["pos"] = (gx, gy)
                drag_origin["size"] = (gw, gh)
                drag_origin["moved"] = False
                drag_origin["resized_only"] = False
            else:
                ox, oy = drag_origin["pos"]
                ow, oh = drag_origin["size"]
                if abs(gx - ox) >= 4 or abs(gy - oy) >= 4:
                    drag_origin["moved"] = True
                elif abs(gw - ow) >= 4 or abs(gh - oh) >= 4:
                    drag_origin["resized_only"] = True
        else:
            was_resize_only = bool(drag_origin["resized_only"])
            drag_origin["xid"] = None
            drag_origin["pos"] = None
            drag_origin["size"] = None
            drag_origin["moved"] = False
            drag_origin["resized_only"] = False

        bar_rect = None
        picker = drag_bar_holder["picker"]
        if picker is not None:
            bx, by = picker.window.get_position()
            bw, bh = picker.window.get_size()
            bar_rect = Rect(int(bx), int(by), int(bw), int(bh))
            if pointer_dragging:
                picker.highlight_at(px, py)

        action = drag_tracker.update(
            (px, py),
            pointer_dragging,
            wa_tuple,
            bar_rect,
            window_moved=bool(drag_origin["moved"]),
            now_ms=int(time.monotonic() * 1000),
        )
        if action == "show" and drag_bar_holder["picker"] is None:
            drag_bar_holder["target_xid"] = xid

            def _on_bar_click(template: SnapTemplate, zone: SnapZone) -> None:
                _close_drag_bar()
                GLib.timeout_add(
                    40, _snap_dropped_window, xid, template, zone, wa_tuple
                )

            bar_picker = SnapLayoutPicker(
                Gtk,
                Gdk,
                cfg,
                _on_bar_click,
                on_close=_close_drag_bar,
                flyout_mode=True,
                bar_mode=True,
                work_area=wa_tuple,
                GLib=GLib,
            )
            _min_r, nat_r = bar_picker.window.get_preferred_size()
            bx, by = top_bar_position((max(360, nat_r.width), max(84, nat_r.height)), wa_tuple)
            bar_picker.show(anchor_pos=(bx, by))
            drag_bar_holder["picker"] = bar_picker
        elif action == "drop":
            dropped_xid = drag_bar_holder["target_xid"]
            hit = picker.pane_at(px, py) if picker is not None else None
            _close_drag_bar()
            if hit is not None and dropped_xid is not None:
                _btn, tpl, zn = hit
                GLib.timeout_add(
                    40, _snap_dropped_window, int(dropped_xid), tpl, zn, wa_tuple
                )
        elif action == "hide":
            _close_drag_bar()

        def _visible_geom(win_obj):
            wx, wy, ww, wh = win_obj.get_geometry()
            ext = snap.window_manager.gtk_frame_extents(hex(int(win_obj.get_xid())))
            if ext is not None and any(ext):
                el, er, et, eb = ext
                wx += el
                wy += et
                ww = max(1, ww - el - er)
                wh = max(1, wh - et - eb)
            return wx, wy, ww, wh

        other_visible = [
            (int(w.get_xid()), _visible_geom(w))
            for w in (screen.get_windows() or [])
            if int(w.get_xid()) != xid and not w.is_skip_tasklist() and not w.is_minimized()
        ]
        watcher.seed_missing(other_visible, wa_tuple)

        gx, gy, gw, gh = _visible_geom(active)
        watcher.observe(
            xid,
            (gx, gy, gw, gh),
            wa_tuple,
            pointer_dragging=pointer_dragging,
            resize_only=was_resize_only,
        )
        return True

    import os
    from pathlib import Path
    from kali_ux.core.paths import DATA_HOME

    pid_file = DATA_HOME / "snap_watcher.pid"
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        os.chmod(pid_file, 0o600)
    except OSError:
        pid_file = None

    GLib.timeout_add(90, _poll)
    signal.signal(signal.SIGINT, lambda *_: (_close_drag_bar(), Gtk.main_quit()))
    signal.signal(signal.SIGTERM, lambda *_: (_close_drag_bar(), Gtk.main_quit()))
    print("Snap Assist edge-tile + Snap Bar watcher running (Ctrl+C to stop)...")
    try:
        Gtk.main()
    finally:
        _close_drag_bar()
        if isinstance(pid_file, Path):
            try:
                if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(
                    os.getpid()
                ):
                    pid_file.unlink()
            except OSError:
                pass
    return 0
