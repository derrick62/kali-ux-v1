"""Windows 11-style floating Snap Assist picker overlay for XFCE/X11."""

from __future__ import annotations

import logging
import time

from kali_ux.features.snap_assist.diagrams import make_snap_diagram
from kali_ux.features.snap_assist.service import COMPLEMENTARY_PRESETS, SnapService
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


# Backward-compatible re-exports from extracted Snap Assist submodules.
from kali_ux.features.snap_assist.layout_picker import (  # noqa: E402, F401
    SnapLayoutPicker,
    SnapPreviewOutline,
    _configure_nonfocus_window,
)
from kali_ux.features.snap_assist.runner import (  # noqa: E402, F401
    _chain_remaining_zones,
    run_snap_command,
)
from kali_ux.features.snap_assist.watcher_daemon import (  # noqa: E402, F401
    run_snap_watcher,
)
