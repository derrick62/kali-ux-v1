"""Windows 11-style floating Snap Assist picker overlay for XFCE/X11."""

from __future__ import annotations

import logging
import time
import math

from kali_ux.features.snap_assist.diagrams import make_snap_diagram
from kali_ux.features.snap_assist.drag_bar import Rect, TopDragBarTracker, top_bar_position
from kali_ux.features.snap_assist.layouts import (
    SNAP_TEMPLATES,
    SnapTemplate,
    SnapZone,
    complementary_zones,
    templates_for_work_area,
    zone_geometry,
)
from kali_ux.features.snap_assist.service import COMPLEMENTARY_PRESETS, PRESETS, SnapService
from kali_ux.features.snap_assist.watcher import SnapEdgeWatcher
from kali_ux.features.window_switcher.engine.animations import AnimationMixer
from kali_ux.features.window_switcher.engine.helpers import WindowPropertyHelpers
from kali_ux.features.window_switcher.engine.theme import ThemeManager
from kali_ux.features.window_switcher.engine.thumbs import capture_thumbnail

log = logging.getLogger(__name__)


_QUARTER_PAIRS = {
    ("left", "top-right"): "bottom-right",
    ("left", "bottom-right"): "top-right",
    ("right", "top-left"): "bottom-left",
    ("right", "bottom-left"): "top-left",
    ("top", "bottom-left"): "bottom-right",
    ("top", "bottom-right"): "bottom-left",
    ("bottom", "top-left"): "top-right",
    ("bottom", "top-right"): "top-left",
}


def next_quarter_preset(snapped_preset: str, picked_preset: str) -> str | None:
    """Return the remaining quarter preset when a half-snap is followed by a quarter pick."""
    return _QUARTER_PAIRS.get((snapped_preset, picked_preset))


def order_snap_candidates(
    windows: list,
    mru_xids: list[int] | None = None,
    *,
    is_minimized_fn=None,
    get_xid_fn=None,
) -> list:
    """Order candidates with non-minimized MRU windows first."""
    rank = {xid: idx for idx, xid in enumerate(mru_xids or ())}
    fallback_rank = len(rank)

    def _key(win):
        minimized = (
            bool(is_minimized_fn(win))
            if is_minimized_fn is not None
            else bool(getattr(win, "is_minimized", lambda: False)())
        )
        xid = (
            int(get_xid_fn(win))
            if get_xid_fn is not None
            else int(win.get_xid())
        )
        return (minimized, rank.get(xid, fallback_rank))

    return sorted(windows, key=_key)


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
        GLib=None,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.config = config
        self.on_pick = on_pick
        self.on_close = on_close
        self.thumbnails_enabled = thumbnails_enabled
        self._GLib = GLib
        self._helpers = WindowPropertyHelpers()

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Snap Assist")
        self.window.set_name("snap-assist-overlay")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)

        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None and screen.is_composited():
                self.window.set_visual(rgba)
        except Exception:
            log.debug("RGBA visual unavailable for SnapAssistOverlay")

        self._theme = ThemeManager(config)
        self._theme.watch_system_changes()
        self._theme.apply()
        self._ignore_focus_out_until = 0.0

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
        close_btn = Gtk.Button(label="×")
        close_btn.set_tooltip_text("Dismiss Snap Assist (Esc)")
        close_btn.get_style_context().add_class("snap-pane")
        close_btn.set_size_request(28, 28)
        close_btn.connect("clicked", lambda *_: self.hide())
        header.pack_end(close_btn, False, False, 0)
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
        self._windows: list = []
        self._cards: list = []
        self._thumb_queue: list = []
        self._thumb_idle_id: int | None = None
        self._selected_index = 0
        self._anim = (
            AnimationMixer(self.window, None, GLib, lambda: True)
            if GLib is not None
            else None
        )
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
        self._windows = list(windows)

        self.subheading.set_text("Click a window or press 1–9 to place it here")
        self._rebuild_preset_pills(snapped_preset, chosen_preset)
        self._rebuild_cards(self._windows, rw)

        self.window.set_default_size(rw, rh)
        self.window.resize(rw, rh)
        self.window.move(rx, ry)
        self._ignore_focus_out_until = time.monotonic() + 0.35
        self.window.show_all()
        self.window.present()
        if self._anim is not None:
            self._anim.start_fade_in()
        self._select_card(0)
        return True

    def _rebuild_preset_pills(self, snapped_preset: str, active_target: str) -> None:
        for child in self.preset_bar.get_children():
            self.preset_bar.remove(child)
        for preset in COMPLEMENTARY_PRESETS.get(snapped_preset, ()):
            btn = self.Gtk.Button()
            btn.set_tooltip_text(f"Place in {preset.replace('-', ' ').title()}")
            btn.add(make_snap_diagram(self.Gtk, preset, width=30, height=20))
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
        self.subheading.set_text("Click a window or press 1–9 to place it here")
        self._rebuild_preset_pills(self._snapped_preset, self._target_preset)
        self._rebuild_cards(self._windows, rw)
        self.grid.show_all()
        self.window.resize(rw, rh)
        self.window.move(rx, ry)
        self._select_card(0)

    def _cancel_thumb_queue(self) -> None:
        if self._thumb_idle_id is not None and self._GLib is not None:
            try:
                self._GLib.source_remove(self._thumb_idle_id)
            except Exception:
                pass
            self._thumb_idle_id = None
        self._thumb_queue.clear()

    def _capture_next_thumb(self) -> bool:
        if not self._thumb_queue or not self.window.get_visible():
            self._thumb_idle_id = None
            return False
        img, win, pv_w, pv_h = self._thumb_queue.pop(0)
        try:
            preview = capture_thumbnail(win, self.Gdk, max_width=pv_w, max_height=pv_h)
            if preview is not None:
                img.set_from_pixbuf(preview)
                img.get_style_context().add_class("task-preview")
        except Exception:
            pass
        if not self._thumb_queue:
            self._thumb_idle_id = None
            return False
        return True

    def _rebuild_cards(self, windows: list, region_width: int) -> None:
        self._cancel_thumb_queue()
        for child in self.grid.get_children():
            self.grid.remove(child)
        self._cards = []
        ordered = order_snap_candidates(
            windows,
            is_minimized_fn=self._helpers.is_minimized,
            get_xid_fn=lambda w: int(w.get_xid()),
        )
        cols = max(1, min(3, (region_width - 48) // 170))
        self.grid.set_max_children_per_line(cols)
        pv_w = max(110, min(220, (region_width - 72 - 12 * (cols - 1)) // max(1, cols)))
        pv_h = max(66, round(pv_w * 9 / 16))
        h = self._helpers

        for idx, win in enumerate(ordered[:12]):
            btn = self.Gtk.Button()
            btn.get_style_context().add_class("snap-assist-card")
            minimized = h.is_minimized(win)
            if minimized:
                btn.set_opacity(0.65)
            box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=6)

            preview_box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=0)
            preview_box.set_size_request(pv_w, pv_h)
            preview_box.get_style_context().add_class("preview-area")

            icon = h.safe(win.get_icon)
            img = (
                self.Gtk.Image.new_from_pixbuf(icon)
                if icon is not None
                else self.Gtk.Image.new_from_icon_name("application-x-executable", self.Gtk.IconSize.DIALOG)
            )
            img.set_pixel_size(40)
            img.set_halign(self.Gtk.Align.CENTER)
            img.set_valign(self.Gtk.Align.CENTER)
            preview_box.pack_start(img, True, True, 0)
            box.pack_start(preview_box, True, True, 0)
            if self.thumbnails_enabled and self._GLib is not None:
                self._thumb_queue.append((img, win, pv_w, pv_h))
            elif self.thumbnails_enabled:
                preview = capture_thumbnail(win, self.Gdk, max_width=pv_w, max_height=pv_h)
                if preview is not None:
                    img.set_from_pixbuf(preview)
                    img.get_style_context().add_class("task-preview")

            name = h.window_title(win)
            meta = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=6)
            mini_icon = h.safe(win.get_mini_icon) or icon
            if mini_icon is not None:
                small_img = self.Gtk.Image.new_from_pixbuf(
                    mini_icon.scale_simple(20, 20, 2)
                    if hasattr(mini_icon, "scale_simple")
                    else mini_icon
                )
                meta.pack_start(small_img, False, False, 0)
            lbl = self.Gtk.Label(label=name[:48])
            lbl.set_max_width_chars(22)
            lbl.set_halign(self.Gtk.Align.START)
            lbl.set_tooltip_text(name)
            lbl.get_style_context().add_class("task-title")
            meta.pack_start(lbl, True, True, 0)
            if minimized:
                badge = self.Gtk.Label(label="Minimized")
                badge.get_style_context().add_class("subheading")
                meta.pack_end(badge, False, False, 0)
            elif idx < 9:
                num_badge = self.Gtk.Label(label=str(idx + 1))
                num_badge.get_style_context().add_class("subheading")
                meta.pack_end(num_badge, False, False, 0)
            box.pack_start(meta, False, False, 0)

            btn.add(box)
            btn.connect("clicked", self._on_card_clicked, int(win.get_xid()))
            self._cards.append(btn)
            self.grid.add(btn)

        if self._thumb_queue and self._GLib is not None:
            self._thumb_idle_id = self._GLib.idle_add(self._capture_next_thumb)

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
        for idx in range(1, 10):
            if event.keyval in (
                getattr(self.Gdk, f"KEY_{idx}", -1),
                getattr(self.Gdk, f"KEY_KP_{idx}", -1),
            ):
                if idx - 1 < len(self._cards):
                    self._cards[idx - 1].clicked()
                return True
        return False

    def _on_delete(self, *_args) -> bool:
        self.hide()
        return True

    def _on_focus_out(self, *_args) -> bool:
        if time.monotonic() < self._ignore_focus_out_until:
            return False
        self.hide()
        return False

    def hide(self) -> None:
        self._cancel_thumb_queue()
        if self._anim is not None:
            self._anim.cancel_all()
        self.window.hide()
        if self.on_close is not None:
            self.on_close()


def _configure_nonfocus_window(window, Gdk) -> None:
    """Apply non-focus-stealing floating window flags for preview outlines."""
    window.set_decorated(False)
    window.set_keep_above(True)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.set_accept_focus(False)
    window.set_focus_on_map(False)
    if hasattr(Gdk, "WindowTypeHint"):
        window.set_type_hint(Gdk.WindowTypeHint.UTILITY)


class SnapPreviewOutline:
    """Translucent desktop preview outline shown while hovering a Snap Layout pane."""

    def __init__(self, Gtk, Gdk, config, *, GLib=None, parent_window=None):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self._parent_window = parent_window
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_name("snap-preview-outline")
        self.window.set_title("Kali UX Snap Preview")
        _configure_nonfocus_window(self.window, Gdk)
        self.window.set_app_paintable(True)
        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None and screen.is_composited():
                self.window.set_visual(rgba)
        except Exception:
            pass
        self._theme = ThemeManager(config)
        self._theme.apply()
        self._anim = (
            AnimationMixer(self.window, None, GLib, lambda: True)
            if GLib is not None
            else None
        )
        self.window.hide()

    def show_rect(self, x: int, y: int, width: int, height: int) -> None:
        pad = 6
        w = max(40, width - 2 * pad)
        h = max(40, height - 2 * pad)
        self.window.set_default_size(w, h)
        self.window.resize(w, h)
        self.window.move(x + pad, y + pad)
        self.window.show_all()
        try:
            import cairo

            self.window.input_shape_combine_region(cairo.Region())
        except Exception:
            pass
        if self._anim is not None:
            self._anim.start_fade_in()
        # Keep the flyout/picker above the preview outline in Z-order.
        if self._parent_window is not None:
            try:
                self._parent_window.set_keep_above(True)
                self._parent_window.present()
            except Exception:
                pass

    def hide(self) -> None:
        if self._anim is not None:
            self._anim.cancel_all()
        self.window.hide()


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
        bar_mode: bool = False,
        work_area: tuple[int, int, int, int] | None = None,
        GLib=None,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.on_choose = on_choose
        self.on_close = on_close
        self.flyout_mode = flyout_mode
        self.bar_mode = bar_mode
        self.work_area = work_area
        self._templates = (
            templates_for_work_area(work_area) if work_area is not None else SNAP_TEMPLATES
        )
        self._active_template_idx: int | None = None
        self._template_cards: list = []
        self._panes: list[tuple[object, SnapTemplate, SnapZone]] = []
        self._hovered_pane: object | None = None

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Snap Layouts")
        self.window.set_name("kali-ux-popup")
        self.window.set_app_paintable(True)
        if flyout_mode:
            _configure_nonfocus_window(self.window, Gdk)
        else:
            self.window.set_decorated(False)
            self.window.set_keep_above(True)
            self.window.set_skip_taskbar_hint(True)
            self.window.set_position(Gtk.WindowPosition.CENTER)

        screen = Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual() if screen is not None else None
            if rgba is not None and screen.is_composited():
                self.window.set_visual(rgba)
        except Exception:
            pass

        self._theme = ThemeManager(config)
        self._theme.apply()
        self._preview = (
            SnapPreviewOutline(Gtk, Gdk, config, GLib=GLib, parent_window=self.window)
            if work_area is not None
            else None
        )

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10 if flyout_mode else 12)
        frame.get_style_context().add_class("snap-flyout" if flyout_mode else "frame")
        if not flyout_mode:
            title = Gtk.Label(label="Snap Layouts")
            title.set_halign(Gtk.Align.START)
            title.get_style_context().add_class("heading")
            frame.pack_start(title, False, False, 0)

        grid = Gtk.Grid(
            column_spacing=8 if flyout_mode else 14,
            row_spacing=8 if flyout_mode else 14,
        )
        tpl_w, tpl_h = (108, 64) if flyout_mode else (164, 98)
        gap = 3 if flyout_mode else 4
        cols = len(self._templates) if bar_mode else min(3, len(self._templates))
        for idx, template in enumerate(self._templates):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4 if flyout_mode else 6)
            card.get_style_context().add_class("snap-template")
            fixed = Gtk.Fixed()
            fixed.set_size_request(tpl_w, tpl_h)
            for z_idx, zone in enumerate(template.zones):
                zx = round(zone.fx * tpl_w) + gap // 2
                zy = round(zone.fy * tpl_h) + gap // 2
                zw = max(14, round(zone.fw * tpl_w) - gap)
                zh = max(14, round(zone.fh * tpl_h) - gap)
                pane = Gtk.Button(label=str(z_idx + 1) if not flyout_mode else "")
                pane.set_size_request(zw, zh)
                pane.set_tooltip_text(f"{template.name}: {zone.label}")
                pane.get_style_context().add_class("snap-pane")
                pane.add_events(
                    Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
                )
                pane.connect(
                    "enter-notify-event",
                    lambda _w, _e, z=zone: self._show_zone_preview(z),
                )
                pane.connect(
                    "leave-notify-event",
                    lambda _w, _e: self._hide_zone_preview(),
                )
                pane.connect(
                    "clicked",
                    lambda _b, t=template, z=zone: self._pick(t, z),
                )
                self._panes.append((pane, template, zone))
                fixed.put(pane, zx, zy)
            card.pack_start(fixed, False, False, 0)
            if not flyout_mode:
                lbl = Gtk.Label(label=f"[{idx + 1}] {template.name}")
                lbl.get_style_context().add_class("subheading")
                card.pack_start(lbl, False, False, 0)
            self._template_cards.append(card)
            grid.attach(card, idx % cols, idx // cols, 1, 1)
        frame.pack_start(grid, True, True, 0)

        if not flyout_mode:
            self.footer = Gtk.Label(
                label="Click any pane or press 1–6 to pick a layout  ·  Esc to cancel"
            )
            self.footer.set_halign(Gtk.Align.END)
            self.footer.get_style_context().add_class("footer")
            frame.pack_start(self.footer, False, False, 0)

        self.window.add(frame)
        if not flyout_mode:
            self.window.connect("key-press-event", self._on_key)
            self.window.connect("focus-out-event", lambda *_: self.hide() or False)
        self._anim = (
            AnimationMixer(self.window, None, GLib, lambda: True)
            if GLib is not None
            else None
        )
        self.window.hide()

    def _show_zone_preview(self, zone: SnapZone) -> None:
        if self._preview is None or self.work_area is None:
            return
        geom = zone_geometry(zone, self.work_area)
        if geom is not None:
            self._preview.show_rect(*geom)

    def _hide_zone_preview(self) -> None:
        if self._preview is not None:
            self._preview.hide()

    def show(self, anchor_pos: tuple[int, int] | None = None) -> None:
        if anchor_pos is not None:
            self.window.move(anchor_pos[0], anchor_pos[1])
        self.window.show_all()
        if not self.flyout_mode:
            self.window.present()
        if self._anim is not None:
            self._anim.start_fade_in()

    def pane_at(self, px: int, py: int) -> tuple[object, SnapTemplate, SnapZone] | None:
        """Return the (button, template, zone) under root screen coordinates (px, py)."""
        try:
            wx, wy = self.window.get_position()
        except Exception:
            return None
        for pane, template, zone in self._panes:
            try:
                coords = pane.translate_coordinates(self.window, 0, 0)
                if coords is None:
                    continue
                rx, ry = coords
                alloc = pane.get_allocation()
                if (
                    wx + rx <= px <= wx + rx + alloc.width
                    and wy + ry <= py <= wy + ry + alloc.height
                ):
                    return pane, template, zone
            except Exception:
                continue
        return None

    def highlight_at(self, px: int, py: int) -> tuple[SnapTemplate, SnapZone] | None:
        """Highlight the pane under (px, py) and show its destination preview outline."""
        hit = self.pane_at(px, py)
        target_pane = hit[0] if hit is not None else None
        if target_pane is not self._hovered_pane:
            if self._hovered_pane is not None:
                self._hovered_pane.get_style_context().remove_class("suggested-action")
            if target_pane is not None:
                target_pane.get_style_context().add_class("suggested-action")
            self._hovered_pane = target_pane
        if hit is not None:
            self._show_zone_preview(hit[2])
            return hit[1], hit[2]
        self._hide_zone_preview()
        return None

    def _pick(self, template: SnapTemplate, zone: SnapZone) -> None:
        self._hide_zone_preview()
        if self._anim is not None:
            self._anim.cancel_all()
        self.window.hide()
        self.on_choose(template, zone)

    def _on_key(self, _window, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        if event.keyval == self.Gdk.KEY_BackSpace and self._active_template_idx is not None:
            self._set_active_template(None)
            return True
        digit = None
        for idx in range(1, 10):
            if event.keyval in (
                getattr(self.Gdk, f"KEY_{idx}", -1),
                getattr(self.Gdk, f"KEY_KP_{idx}", -1),
            ):
                digit = idx
                break
        if digit is not None:
            if self._active_template_idx is None:
                if 1 <= digit <= len(self._templates):
                    self._set_active_template(digit - 1)
                return True
            template = self._templates[self._active_template_idx]
            if 1 <= digit <= len(template.zones):
                self._pick(template, template.zones[digit - 1])
            return True
        return False

    def _set_active_template(self, idx: int | None) -> None:
        self._active_template_idx = idx
        for i, card in enumerate(self._template_cards):
            ctx = card.get_style_context()
            if idx is not None and i == idx:
                ctx.add_class("selected")
            else:
                ctx.remove_class("selected")
        if hasattr(self, "footer"):
            if idx is None:
                self.footer.set_text(
                    "Click any pane or press 1–6 to pick a layout  ·  Esc to cancel"
                )
            else:
                tpl = self._templates[idx]
                self.footer.set_text(
                    f"{tpl.name}: press 1–{len(tpl.zones)} to snap  ·  Backspace to go back"
                )

    def hide(self) -> None:
        self._hide_zone_preview()
        if self._anim is not None:
            self._anim.cancel_all()
        self.window.hide()
        if self.on_close is not None:
            self.on_close()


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
