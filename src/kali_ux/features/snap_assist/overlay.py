"""Windows 11-style floating Snap Assist picker overlay for XFCE/X11."""

from __future__ import annotations

import logging
import math

from kali_ux.features.snap_assist.diagrams import make_snap_diagram
from kali_ux.features.snap_assist.layouts import (
    SNAP_TEMPLATES,
    SnapTemplate,
    SnapZone,
    complementary_zones,
    zone_geometry,
)
from kali_ux.features.snap_assist.service import COMPLEMENTARY_PRESETS, PRESETS, SnapService
from kali_ux.features.snap_assist.watcher import SnapEdgeWatcher
from kali_ux.features.window_switcher.engine.helpers import WindowPropertyHelpers
from kali_ux.features.window_switcher.engine.theme import ThemeManager
from kali_ux.features.window_switcher.engine.thumbs import capture_thumbnail

log = logging.getLogger(__name__)


def compute_snap_overlay_rect(
    snapped_preset: str,
    work_area: tuple[int, int, int, int],
    *,
    target_preset: str | None = None,
    margin: int = 16,
) -> tuple[str, tuple[int, int, int, int]] | None:
    """Return (target_preset, (x, y, width, height)) for the Snap Assist overlay."""
    candidates = COMPLEMENTARY_PRESETS.get(snapped_preset)
    if not candidates:
        return None
    chosen = target_preset if target_preset in candidates else candidates[0]
    wa_x, wa_y, wa_w, wa_h = work_area
    region = SnapService.geometry_for_preset(chosen, wa_w, wa_h, wa_x, wa_y)
    if region is None:
        return None
    rx, ry, rw, rh = region
    pad = min(margin, max(0, min(rw, rh) // 8))
    return chosen, (
        rx + pad,
        ry + pad,
        max(260, rw - 2 * pad),
        max(220, rh - 2 * pad),
    )


class SnapAssistOverlay:
    """Floating glass picker positioned in the complementary work-area region."""

    def __init__(
        self,
        Gtk,
        Gdk,
        config,
        on_pick,
        *,
        on_close=None,
        thumbnails_enabled: bool = True,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.config = config
        self.on_pick = on_pick
        self.on_close = on_close
        self.thumbnails_enabled = thumbnails_enabled
        self._helpers = WindowPropertyHelpers()

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Snap Assist")
        self.window.set_name("swipeswitch-task-view")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)

        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None:
                self.window.set_visual(rgba)
        except Exception:
            log.debug("RGBA visual unavailable for SnapAssistOverlay")

        self._theme = ThemeManager(config)
        self._theme.watch_system_changes()
        self._theme.apply()

        self.frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.frame.get_style_context().add_class("frame")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.heading = Gtk.Label(label="Snap Assist")
        self.heading.set_halign(Gtk.Align.START)
        self.heading.get_style_context().add_class("heading")
        self.subheading = Gtk.Label(label="Choose a window to fill the remaining space")
        self.subheading.set_halign(Gtk.Align.START)
        self.subheading.get_style_context().add_class("subheading")
        title_box.pack_start(self.heading, False, False, 0)
        title_box.pack_start(self.subheading, False, False, 0)
        header.pack_start(title_box, True, True, 0)

        self.preset_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.pack_end(self.preset_bar, False, False, 0)
        self.frame.pack_start(header, False, False, 0)

        self.grid = Gtk.FlowBox()
        self.grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self.grid.set_min_children_per_line(1)
        self.grid.set_column_spacing(12)
        self.grid.set_row_spacing(12)
        self.grid.set_homogeneous(True)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.grid)
        self.frame.pack_start(scroll, True, True, 0)

        footer = Gtk.Label(label="Click or press Enter to snap  ·  Esc to dismiss")
        footer.set_halign(Gtk.Align.END)
        footer.get_style_context().add_class("footer")
        self.frame.pack_start(footer, False, False, 0)

        self.window.add(self.frame)
        self.window.connect("key-press-event", self._on_key)
        self.window.connect("delete-event", self._on_delete)
        self.window.connect("focus-out-event", self._on_focus_out)

        self._target_preset = "right"
        self._snapped_preset = "left"
        self._work_area = (0, 0, 1280, 720)
        self._cards: list = []
        self._selected_index = 0
        self.window.hide()

    def show(
        self,
        snapped_preset: str,
        windows: list,
        work_area: tuple[int, int, int, int],
        *,
        target_preset: str | None = None,
    ) -> bool:
        rect_info = compute_snap_overlay_rect(
            snapped_preset, work_area, target_preset=target_preset
        )
        if rect_info is None or not windows:
            return False
        chosen_preset, (rx, ry, rw, rh) = rect_info
        self._snapped_preset = snapped_preset
        self._target_preset = chosen_preset
        self._work_area = work_area

        self.subheading.set_text(
            f"Choose a window for {chosen_preset.replace('-', ' ').title()}"
        )
        self._rebuild_preset_pills(snapped_preset, chosen_preset)
        self._rebuild_cards(windows, rw)

        self.window.set_default_size(rw, rh)
        self.window.resize(rw, rh)
        self.window.move(rx, ry)
        self.window.show_all()
        self.window.present()
        self._select_card(0)
        return True

    def _rebuild_preset_pills(self, snapped_preset: str, active_target: str) -> None:
        for child in self.preset_bar.get_children():
            self.preset_bar.remove(child)
        for preset in COMPLEMENTARY_PRESETS.get(snapped_preset, ()):
            btn = self.Gtk.Button()
            row = self.Gtk.Box(spacing=6)
            row.pack_start(make_snap_diagram(self.Gtk, preset, width=24, height=16), False, False, 0)
            row.pack_start(
                self.Gtk.Label(label=preset.replace("-", " ").title()), False, False, 0
            )
            btn.add(row)
            if preset == active_target:
                btn.get_style_context().add_class("suggested-action")
            btn.connect(
                "clicked",
                lambda _b, p=preset: self._switch_target_preset(p),
            )
            self.preset_bar.pack_start(btn, False, False, 0)
        self.preset_bar.show_all()

    def _switch_target_preset(self, preset: str) -> None:
        rect_info = compute_snap_overlay_rect(
            self._snapped_preset, self._work_area, target_preset=preset
        )
        if rect_info is None:
            return
        self._target_preset, (rx, ry, rw, rh) = rect_info
        self.subheading.set_text(
            f"Choose a window for {self._target_preset.replace('-', ' ').title()}"
        )
        self._rebuild_preset_pills(self._snapped_preset, self._target_preset)
        self.window.resize(rw, rh)
        self.window.move(rx, ry)

    def _rebuild_cards(self, windows: list, region_width: int) -> None:
        for child in self.grid.get_children():
            self.grid.remove(child)
        self._cards = []
        cols = max(1, min(3, (region_width - 48) // 210))
        self.grid.set_max_children_per_line(cols)
        pv_w = max(140, min(240, (region_width - 72 - 12 * (cols - 1)) // max(1, cols)))
        pv_h = max(84, round(pv_w * 9 / 16))
        h = self._helpers

        for win in windows[:12]:
            btn = self.Gtk.Button()
            btn.get_style_context().add_class("task-card")
            box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=8)

            preview = (
                capture_thumbnail(win, self.Gdk, max_width=pv_w, max_height=pv_h)
                if self.thumbnails_enabled
                else None
            )
            if preview is not None:
                img = self.Gtk.Image.new_from_pixbuf(preview)
                img.set_halign(self.Gtk.Align.CENTER)
                img.get_style_context().add_class("task-preview")
                box.pack_start(img, True, True, 0)
            else:
                icon = h.safe(win.get_icon)
                if icon is not None:
                    img = self.Gtk.Image.new_from_pixbuf(icon)
                    img.set_pixel_size(44)
                    img.set_halign(self.Gtk.Align.CENTER)
                    box.pack_start(img, True, True, 0)

            name = h.window_title(win)
            lbl = self.Gtk.Label(label=name[:60])
            lbl.set_line_wrap(True)
            lbl.set_max_width_chars(22)
            lbl.set_halign(self.Gtk.Align.CENTER)
            lbl.get_style_context().add_class("task-title")
            box.pack_start(lbl, False, False, 0)

            btn.add(box)
            btn.connect("clicked", self._on_card_clicked, int(win.get_xid()))
            self._cards.append(btn)
            self.grid.add(btn)

    def _select_card(self, index: int) -> None:
        if not self._cards:
            return
        self._selected_index = index % len(self._cards)
        for i, card in enumerate(self._cards):
            ctx = card.get_style_context()
            if i == self._selected_index:
                ctx.add_class("selected")
                card.grab_focus()
            else:
                ctx.remove_class("selected")

    def _on_card_clicked(self, _button, xid: int) -> None:
        target = self._target_preset
        self.hide()
        self.on_pick(xid, target, self._work_area)

    def _on_key(self, _window, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        if event.keyval in (self.Gdk.KEY_Right, self.Gdk.KEY_Down):
            self._select_card(self._selected_index + 1)
            return True
        if event.keyval in (self.Gdk.KEY_Left, self.Gdk.KEY_Up):
            self._select_card(self._selected_index - 1)
            return True
        if event.keyval in (self.Gdk.KEY_Return, self.Gdk.KEY_KP_Enter, self.Gdk.KEY_space):
            if self._cards:
                self._cards[self._selected_index].clicked()
            return True
        return False

    def _on_delete(self, *_args) -> bool:
        self.hide()
        return True

    def _on_focus_out(self, *_args) -> bool:
        self.hide()
        return False

    def hide(self) -> None:
        self.window.hide()
        if self.on_close is not None:
            self.on_close()


class SnapLayoutPicker:
    """Windows 11-style floating multi-pane Snap Layouts flyout."""

    def __init__(
        self,
        Gtk,
        Gdk,
        config,
        on_choose,
        *,
        on_close=None,
        flyout_mode: bool = False,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.on_choose = on_choose
        self.on_close = on_close
        self.flyout_mode = flyout_mode

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Snap Layouts")
        self.window.set_name("swipeswitch-task-view")
        if flyout_mode:
            from kali_ux.features.snap_assist.hover_watcher import configure_flyout_window

            configure_flyout_window(self.window, Gdk)
        else:
            self.window.set_decorated(False)
            self.window.set_keep_above(True)
            self.window.set_skip_taskbar_hint(True)
            self.window.set_position(Gtk.WindowPosition.CENTER)

        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None:
                self.window.set_visual(rgba)
        except Exception:
            pass

        self._theme = ThemeManager(config)
        self._theme.apply()

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10 if flyout_mode else 12)
        frame.get_style_context().add_class("frame")
        if not flyout_mode:
            title = Gtk.Label(label="Snap Layouts")
            title.set_halign(Gtk.Align.START)
            title.get_style_context().add_class("heading")
            frame.pack_start(title, False, False, 0)

        grid = Gtk.Grid(
            column_spacing=10 if flyout_mode else 14,
            row_spacing=10 if flyout_mode else 14,
        )
        tpl_w, tpl_h = (116, 72) if flyout_mode else (168, 102)
        gap = 3 if flyout_mode else 4
        for idx, template in enumerate(SNAP_TEMPLATES):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4 if flyout_mode else 6)
            card.get_style_context().add_class("card")
            fixed = Gtk.Fixed()
            fixed.set_size_request(tpl_w, tpl_h)
            for zone in template.zones:
                zx = round(zone.fx * tpl_w) + gap // 2
                zy = round(zone.fy * tpl_h) + gap // 2
                zw = max(14, round(zone.fw * tpl_w) - gap)
                zh = max(14, round(zone.fh * tpl_h) - gap)
                pane = Gtk.Button()
                pane.set_size_request(zw, zh)
                pane.set_tooltip_text(f"{template.name}: {zone.label}")
                pane.get_style_context().add_class("task-card")
                pane.connect(
                    "clicked",
                    lambda _b, t=template, z=zone: self._pick(t, z),
                )
                fixed.put(pane, zx, zy)
            card.pack_start(fixed, False, False, 0)
            if not flyout_mode:
                lbl = Gtk.Label(label=template.name)
                lbl.get_style_context().add_class("subheading")
                card.pack_start(lbl, False, False, 0)
            grid.attach(card, idx % 3, idx // 3, 1, 1)
        frame.pack_start(grid, True, True, 0)

        if not flyout_mode:
            footer = Gtk.Label(
                label="Click any pane to snap the active window  ·  Esc to cancel"
            )
            footer.set_halign(Gtk.Align.END)
            footer.get_style_context().add_class("footer")
            frame.pack_start(footer, False, False, 0)

        self.window.add(frame)
        if not flyout_mode:
            self.window.connect("key-press-event", self._on_key)
            self.window.connect("focus-out-event", lambda *_: self.hide() or False)
        self.window.hide()

    def show(self, anchor_pos: tuple[int, int] | None = None) -> None:
        if anchor_pos is not None:
            self.window.move(anchor_pos[0], anchor_pos[1])
        self.window.show_all()
        if not self.flyout_mode:
            self.window.present()

    def _pick(self, template: SnapTemplate, zone: SnapZone) -> None:
        self.window.hide()
        self.on_choose(template, zone)

    def _on_key(self, _window, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def hide(self) -> None:
        self.window.hide()
        if self.on_close is not None:
            self.on_close()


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

    Gdk, _GLib, Gtk, _Pango, Wnck = load_gtk3()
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

        picker = SnapLayoutPicker(Gtk, Gdk, cfg, _chosen, on_close=Gtk.main_quit)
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
        rem = complementary_zones(template, zone)
        if not rem:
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
        next_zone = rem[0]
        next_geom = zone_geometry(next_zone, work_area)
        if next_geom is None:
            return 0

        def _on_pick_zone(xid: int, _tp: str, _wa: tuple[int, int, int, int]) -> None:
            snap.window_service.unmaximize(hex(xid))
            snap.window_service.set_geometry(hex(xid), *next_geom)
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
            _on_pick_zone,
            on_close=Gtk.main_quit,
            thumbnails_enabled=bool(cfg.thumbnails),
        )
        # Position directly inside the complementary template zone
        zx, zy, zw, zh = next_geom
        overlay._rebuild_cards(candidates, zw)
        overlay.subheading.set_text(f"Choose a window for {next_zone.label}")
        overlay.window.set_default_size(max(260, zw - 32), max(220, zh - 32))
        overlay.window.resize(max(260, zw - 32), max(220, zh - 32))
        overlay.window.move(zx + 16, zy + 16)
        overlay.window.show_all()
        overlay.window.present()
        Gtk.main()
        return 0

    return _snap_and_assist(preset)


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

    def _on_tile(xid: int, preset: str, work_area: tuple[int, int, int, int]) -> None:
        screen.force_update()
        active_ws = screen.get_active_workspace()
        candidates = [
            win
            for win in (screen.get_windows() or [])
            if not win.is_skip_tasklist()
            and win.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)
            and int(win.get_xid()) != xid
            and (active_ws is None or win.is_on_workspace(active_ws))
        ]
        if not candidates:
            return

        def _on_pick(picked_xid: int, target_preset: str, wa: tuple[int, int, int, int]) -> None:
            watcher.suppress_next()
            snap.snap_window(hex(picked_xid), target_preset, wa[2], wa[3], wa[0], wa[1])
            screen.force_update()
            live = next(
                (w for w in (screen.get_windows() or []) if int(w.get_xid()) == picked_xid),
                None,
            )
            if live is not None:
                activate_window(live, Gdk)

        overlay = SnapAssistOverlay(
            Gtk, Gdk, cfg, _on_pick, thumbnails_enabled=bool(cfg.thumbnails)
        )
        overlay.show(preset, candidates, work_area)

    watcher = SnapEdgeWatcher(_on_tile)

    def _poll() -> bool:
        screen.force_update()
        active = screen.get_active_window()
        if active is not None and not active.is_skip_tasklist():
            monitor = LayoutEngine.pick_monitor(Gdk, cfg)
            rect = (
                monitor.get_workarea()
                if hasattr(monitor, "get_workarea")
                else monitor.get_geometry()
            )
            gx, gy, gw, gh = active.get_geometry()
            watcher.observe(
                int(active.get_xid()), (gx, gy, gw, gh), (rect.x, rect.y, rect.width, rect.height)
            )
        return True

    from kali_ux.features.snap_assist.hover_watcher import (
        GtkWindowFlyout,
        SnapButtonHoverWatcher,
    )
    from kali_ux.features.snap_assist.hover_zone import flyout_position

    def _flyout_factory(target, workarea, gap, notify_closed):
        wa_tuple = (workarea.x, workarea.y, workarea.width, workarea.height)

        def _on_choose(template: SnapTemplate, zone: SnapZone) -> None:
            notify_closed()
            watcher.suppress_next()
            geom = zone_geometry(zone, wa_tuple)
            if geom is None:
                return
            xid = target.window_id
            snap.window_service.unmaximize(hex(xid))
            if not snap.window_service.set_geometry(hex(xid), *geom):
                return
            screen.force_update()
            live = next(
                (w for w in (screen.get_windows() or []) if int(w.get_xid()) == xid), None
            )
            if live is not None:
                activate_window(live, Gdk)

            rem = complementary_zones(template, zone)
            if not rem:
                return
            active_ws = screen.get_active_workspace()
            candidates = [
                win
                for win in (screen.get_windows() or [])
                if not win.is_skip_tasklist()
                and win.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)
                and int(win.get_xid()) != xid
                and (active_ws is None or win.is_on_workspace(active_ws))
            ]
            if not candidates:
                return
            next_zone = rem[0]
            next_geom = zone_geometry(next_zone, wa_tuple)
            if next_geom is None:
                return

            def _on_pick_zone(picked_xid: int, _tp: str, _wa: tuple[int, int, int, int]) -> None:
                watcher.suppress_next()
                snap.window_service.unmaximize(hex(picked_xid))
                snap.window_service.set_geometry(hex(picked_xid), *next_geom)
                screen.force_update()
                picked_live = next(
                    (w for w in (screen.get_windows() or []) if int(w.get_xid()) == picked_xid),
                    None,
                )
                if picked_live is not None:
                    activate_window(picked_live, Gdk)

            assist_overlay = SnapAssistOverlay(
                Gtk, Gdk, cfg, _on_pick_zone, thumbnails_enabled=bool(cfg.thumbnails)
            )
            zx, zy, zw, zh = next_geom
            assist_overlay._rebuild_cards(candidates, zw)
            assist_overlay.subheading.set_text(f"Choose a window for {next_zone.label}")
            assist_overlay.window.set_default_size(max(260, zw - 32), max(220, zh - 32))
            assist_overlay.window.resize(max(260, zw - 32), max(220, zh - 32))
            assist_overlay.window.move(zx + 16, zy + 16)
            assist_overlay.window.show_all()
            assist_overlay.window.present()

        picker = SnapLayoutPicker(
            Gtk, Gdk, cfg, _on_choose, on_close=notify_closed, flyout_mode=True
        )
        _min_req, nat_req = picker.window.get_preferred_size()
        fw = max(380, nat_req.width)
        fh = max(180, nat_req.height)
        fx, fy = flyout_position(target.button, (fw, fh), workarea, gap=gap)
        picker.show(anchor_pos=(fx, fy))
        return GtkWindowFlyout(picker.window, on_close=picker.hide)

    hover_watcher = SnapButtonHoverWatcher(Gtk, Gdk, GLib, Wnck, _flyout_factory)
    hover_watcher.start()

    GLib.timeout_add(350, _poll)
    signal.signal(signal.SIGINT, lambda *_: (hover_watcher.stop(), Gtk.main_quit()))
    signal.signal(signal.SIGTERM, lambda *_: (hover_watcher.stop(), Gtk.main_quit()))
    print("Snap Assist edge-tile + maximize-hover watcher running (Ctrl+C to stop)...")
    Gtk.main()
    hover_watcher.stop()
    return 0
