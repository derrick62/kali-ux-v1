"""On-demand CLI runner and multi-zone chaining for Snap Assist."""

from __future__ import annotations

import time

from kali_ux.features.snap_assist.layout_picker import SnapLayoutPicker
from kali_ux.features.snap_assist.layouts import (
    SnapTemplate,
    SnapZone,
    complementary_zones,
    zone_geometry,
)
from kali_ux.features.snap_assist.overlay import SnapAssistOverlay
from kali_ux.features.snap_assist.service import PRESETS, SnapService


def _chain_remaining_zones(
    Gtk,
    Gdk,
    Wnck,
    cfg,
    snap: SnapService,
    screen,
    work_area: tuple[int, int, int, int],
    zones: list[SnapZone],
    used_xids: set[int],
    *,
    on_done=None,
    suppress_fn=None,
    GLib=None,
) -> None:
    """Step through remaining template panes sequentially like Windows 11 Snap Assist."""
    if not zones:
        if on_done is not None:
            on_done()
        return
    next_zone = zones[0]
    next_geom = zone_geometry(next_zone, work_area)
    if next_geom is None:
        if on_done is not None:
            on_done()
        return
    screen.force_update()
    active_ws = screen.get_active_workspace()
    candidates = [
        win
        for win in (screen.get_windows() or [])
        if not win.is_skip_tasklist()
        and win.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)
        and int(win.get_xid()) not in used_xids
        and (active_ws is None or win.is_on_workspace(active_ws))
    ]
    if not candidates:
        if on_done is not None:
            on_done()
        return

    from kali_ux.features.window_switcher.engine.activator import activate_window

    picked_flag = {"picked": False}

    def _on_pick(picked_xid: int, _tp: str, _wa: tuple[int, int, int, int]) -> None:
        picked_flag["picked"] = True
        if suppress_fn is not None:
            suppress_fn()
        snap.window_service.unmaximize(hex(picked_xid))
        snap.window_service.set_geometry(hex(picked_xid), *next_geom)
        screen.force_update()
        picked_live = next(
            (w for w in (screen.get_windows() or []) if int(w.get_xid()) == picked_xid),
            None,
        )
        if picked_live is not None:
            activate_window(picked_live, Gdk)
        used_xids.add(picked_xid)
        _chain_remaining_zones(
            Gtk,
            Gdk,
            Wnck,
            cfg,
            snap,
            screen,
            work_area,
            zones[1:],
            used_xids,
            on_done=on_done,
            suppress_fn=suppress_fn,
            GLib=GLib,
        )

    def _on_close() -> None:
        if not picked_flag["picked"] and on_done is not None:
            on_done()

    overlay = SnapAssistOverlay(
        Gtk,
        Gdk,
        cfg,
        _on_pick,
        on_close=_on_close,
        thumbnails_enabled=bool(cfg.thumbnails),
        GLib=GLib,
    )
    zx, zy, zw, zh = next_geom
    overlay._rebuild_cards(candidates, zw)
    overlay.subheading.set_text(f"Choose a window for {next_zone.label}")
    overlay.window.set_default_size(max(260, zw - 32), max(220, zh - 32))
    overlay.window.resize(max(260, zw - 32), max(220, zh - 32))
    overlay.window.move(zx + 16, zy + 16)
    overlay._ignore_focus_out_until = time.monotonic() + 0.35
    overlay.window.show_all()
    overlay.window.present()
    if overlay._anim is not None:
        overlay._anim.start_fade_in()


def run_snap_command(preset: str | None = None, *, assist: bool = True) -> int:
    """Snap the active X11 window (or open SnapLayoutPicker) and open Snap Assist."""
    import os

    from kali_ux.features.window_switcher.engine.activator import activate_window
    from kali_ux.features.window_switcher.engine.config import load_config
    from kali_ux.features.window_switcher.engine.helpers import LayoutEngine
    from kali_ux.platform.gtk import load_gtk3

    if preset is not None and preset not in PRESETS:
        print(f"Unknown snap preset: {preset}. Choose from: {', '.join(PRESETS)}")
        return 2
    if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        print("Snap Assist requires an active X11 session.")
        return 1

    Gdk, GLib, Gtk, _Pango, Wnck = load_gtk3()
    cfg = load_config()
    monitor = LayoutEngine.pick_monitor(Gdk, cfg)
    rect = (
        monitor.get_workarea()
        if hasattr(monitor, "get_workarea")
        else monitor.get_geometry()
    )
    work_area = (rect.x, rect.y, rect.width, rect.height)

    screen = Wnck.Screen.get_default()
    active = None
    if screen is not None:
        screen.force_update()
        active = screen.get_active_window()

    snap = SnapService()

    def _snap_and_assist(chosen_preset: str) -> int:
        target_xid = int(active.get_xid()) if active is not None else None
        if active is not None:
            ok = snap.snap_window(hex(target_xid), chosen_preset, rect.width, rect.height, rect.x, rect.y)
        else:
            ok = snap.snap_active(chosen_preset, rect.width, rect.height, rect.x, rect.y)
        if not ok:
            print("Snap failed. Check that wmctrl is installed and an active X11 window exists.")
            return 1
        if not assist or screen is None:
            return 0
        active_ws = screen.get_active_workspace()
        candidates = [
            win
            for win in (screen.get_windows() or [])
            if not win.is_skip_tasklist()
            and win.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)
            and int(win.get_xid()) != target_xid
            and (active_ws is None or win.is_on_workspace(active_ws))
        ]
        if not candidates:
            return 0

        def _on_pick(xid: int, target_preset: str, wa: tuple[int, int, int, int]) -> None:
            snap.snap_window(hex(xid), target_preset, wa[2], wa[3], wa[0], wa[1])
            screen.force_update()
            live = next(
                (w for w in (screen.get_windows() or []) if int(w.get_xid()) == xid), None
            )
            if live is not None:
                activate_window(live, Gdk)

        overlay = SnapAssistOverlay(
            Gtk,
            Gdk,
            cfg,
            _on_pick,
            on_close=Gtk.main_quit,
            thumbnails_enabled=bool(cfg.thumbnails),
        )
        if not overlay.show(chosen_preset, candidates, work_area):
            return 0
        Gtk.main()
        return 0

    if preset is None:
        chosen: dict[str, object] = {"template": None, "zone": None}

        def _chosen(template: SnapTemplate, zone: SnapZone) -> None:
            chosen["template"] = template
            chosen["zone"] = zone
            Gtk.main_quit()

        picker = SnapLayoutPicker(
            Gtk,
            Gdk,
            cfg,
            _chosen,
            on_close=Gtk.main_quit,
            work_area=work_area,
            GLib=GLib,
        )
        picker.show()
        Gtk.main()
        zone = chosen["zone"]
        template = chosen["template"]
        if zone is None or template is None:
            return 0
        geom = zone_geometry(zone, work_area)
        if geom is None:
            return 1
        target_xid = int(active.get_xid()) if active is not None else None
        if target_xid is not None:
            snap.window_service.unmaximize(hex(target_xid))
            ok = snap.window_service.set_geometry(hex(target_xid), *geom)
        else:
            ok = snap.window_service.snap_active(*geom)
        if not ok:
            print("Snap failed. Check that wmctrl is installed and an active X11 window exists.")
            return 1
        if not assist or screen is None:
            return 0
        rem = list(complementary_zones(template, zone))
        if not rem:
            return 0
        used = {target_xid} if target_xid is not None else set()
        _chain_remaining_zones(
            Gtk,
            Gdk,
            Wnck,
            cfg,
            snap,
            screen,
            work_area,
            rem,
            used,
            on_done=Gtk.main_quit,
        )
        Gtk.main()
        return 0

    return _snap_and_assist(preset)
