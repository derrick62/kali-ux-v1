"""Snap layout picker popover and translucent snap preview outline for XFCE/X11."""

from __future__ import annotations

from kali_ux.features.snap_assist.layouts import (
    SNAP_TEMPLATES,
    SnapTemplate,
    SnapZone,
    templates_for_work_area,
    zone_geometry,
)
from kali_ux.features.window_switcher.engine.animations import AnimationMixer
from kali_ux.features.window_switcher.engine.theme import ThemeManager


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
