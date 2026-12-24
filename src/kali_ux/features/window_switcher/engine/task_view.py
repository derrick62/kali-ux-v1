"""Monitor-aware GTK3 window overview for the Task View gesture."""

from __future__ import annotations

import logging
import math
import time

from .activator import close_window
from .helpers import LayoutEngine, WindowPropertyHelpers
from .theme import ThemeManager
from .thumbs import capture_thumbnail

log = logging.getLogger(__name__)

_Gdk = _GLib = _Gtk = _Pango = None

_CHROME_H_FRACTION = 0.22
_CARD_PADDING = 20
_PREVIEW_ASPECT = 9 / 16
_CARD_MIN_W = 160
_CARD_MAX_W = 320
_GRID_PAD = 24
_GRID_GAP = 16
_MAX_PREFERRED_ROWS = 3


def _ensure_gtk():
    global _Gdk, _GLib, _Gtk, _Pango
    if _Gtk is None:
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            gi.require_version("Gdk", "3.0")
            gi.require_version("Pango", "1.0")
            from gi.repository import Gdk, GLib, Gtk, Pango

            _Gdk, _GLib, _Gtk, _Pango = Gdk, GLib, Gtk, Pango
        except (ImportError, ValueError) as exc:
            raise RuntimeError(f"GTK3 bindings unavailable: {exc}") from exc


def _solve_grid(count: int, geo_w: int, geo_h: int):
    usable_w = geo_w - 2 * _GRID_PAD
    usable_h = int(geo_h * (1.0 - _CHROME_H_FRACTION)) - 2 * _GRID_PAD
    min_cols = math.ceil(count / _MAX_PREFERRED_ROWS)

    for cols in range(min_cols, count + 1):
        rows = math.ceil(count / cols)
        card_w = max(
            _CARD_MIN_W,
            min(_CARD_MAX_W, (usable_w - _GRID_GAP * (cols - 1)) // cols),
        )
        pv_w = max(32, card_w - _CARD_PADDING)
        pv_h = max(28, round(pv_w * _PREVIEW_ASPECT))
        card_h = pv_h + 60
        total_h = card_h * rows + _GRID_GAP * (rows - 1)
        if total_h <= usable_h:
            return cols, card_w, pv_w, pv_h

    card_w = _CARD_MIN_W
    pv_w = max(32, card_w - _CARD_PADDING)
    pv_h = max(28, round(pv_w * _PREVIEW_ASPECT))
    return count, card_w, pv_w, pv_h


class TaskView:
    """Full-screen window overview with search, workspace filtering, and lazy previews."""

    def __init__(self, config, activate_callback):
        _ensure_gtk()
        Gtk = _Gtk

        self.config = config
        self.activate_callback = activate_callback
        self._helpers = WindowPropertyHelpers()

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("SwipeSwitch Task View")
        self.window.set_name("swipeswitch-task-view")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)

        screen = _Gdk.Screen.get_default()
        try:
            rgba = screen.get_rgba_visual()
            if rgba is not None and screen.is_composited():
                self.window.set_visual(rgba)
        except Exception:
            log.debug("RGBA visual unavailable for TaskView")

        self._theme = ThemeManager(config)
        self._theme.watch_system_changes()
        self._theme.apply()

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.root.set_border_width(24)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        heading = Gtk.Label(label="Open windows")
        heading.set_halign(Gtk.Align.START)
        heading.get_style_context().add_class("heading")
        header.pack_start(heading, False, False, 0)

        self.workspace_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.pack_start(self.workspace_bar, True, True, 0)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Filter windows…")
        self.search_entry.set_size_request(240, -1)
        self.search_entry.connect("search-changed", lambda *_: self._apply_filters())
        header.pack_end(self.search_entry, False, False, 0)
        self.root.pack_start(header, False, False, 0)

        self.grid = Gtk.FlowBox()
        self.grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self.grid.set_max_children_per_line(999)
        self.grid.set_min_children_per_line(1)
        self.grid.set_column_spacing(_GRID_GAP)
        self.grid.set_row_spacing(_GRID_GAP)
        self.grid.set_homogeneous(True)

        grid_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        grid_wrap.pack_start(self.grid, True, True, 0)
        self.root.pack_start(grid_wrap, True, True, 0)

        footer = Gtk.Label(
            label="Arrow keys + Enter to switch  ·  Type to filter  ·  Esc to close"
        )
        footer.set_halign(Gtk.Align.END)
        footer.get_style_context().add_class("footer")
        self.root.pack_start(footer, False, False, 0)

        self.window.add(self.root)
        self.window.connect("key-press-event", self._on_key)
        self.window.connect("delete-event", self._on_delete)
        self.window.connect("focus-out-event", self._on_focus_out)

        self._all_windows: list = []
        self._filtered_windows: list = []
        self._cards: list = []
        self._selected_index = 0
        self._workspace_filter: str | None = None
        self._geo = None
        self._preview_slots: list = []
        self._preview_gen = 0
        self._preview_source = None
        self._ignore_focus_out_until = 0.0
        self.window.hide()

    def update_config(self, config) -> None:
        self.config = config
        self._theme.update_config(config)

    def show(self, windows) -> None:
        self._cancel_previews()
        self._all_windows = list(windows)
        self._workspace_filter = None
        self.search_entry.set_text("")
        monitor = LayoutEngine.pick_monitor(_Gdk, self.config)
        self._geo = monitor.get_geometry()

        self.window.set_default_size(self._geo.width, self._geo.height)
        self.window.resize(self._geo.width, self._geo.height)
        self.window.move(self._geo.x, self._geo.y)

        self._rebuild_workspace_bar()
        self._apply_filters()
        self.window.show_all()
        self.window.present()

    def hide(self) -> None:
        self._cancel_previews()
        self.window.hide()

    def _rebuild_workspace_bar(self) -> None:
        for child in self.workspace_bar.get_children():
            self.workspace_bar.remove(child)
        names = []
        for win in self._all_windows:
            ws = self._helpers.workspace_name(win)
            if ws and ws not in names:
                names.append(ws)
        if len(names) < 2:
            return
        for label_text, target in [("All", None)] + [(n, n) for n in names]:
            btn = _Gtk.Button(label=label_text)
            if self._workspace_filter == target:
                btn.get_style_context().add_class("suggested-action")
            btn.connect("clicked", lambda _b, t=target: self._set_workspace_filter(t))
            self.workspace_bar.pack_start(btn, False, False, 0)
        self.workspace_bar.show_all()

    def _set_workspace_filter(self, target: str | None) -> None:
        self._workspace_filter = target
        self._rebuild_workspace_bar()
        self._apply_filters()

    def _apply_filters(self) -> None:
        self._cancel_previews()
        query = self.search_entry.get_text().casefold().strip()
        h = self._helpers
        filtered = []
        for win in self._all_windows:
            if self._workspace_filter is not None:
                if h.workspace_name(win) != self._workspace_filter:
                    continue
            if query:
                title = h.window_title(win).casefold()
                app = (h.app_name(win) or "").casefold()
                if query not in title and query not in app:
                    continue
            filtered.append(win)

        self._filtered_windows = filtered
        geo = self._geo
        geo_w = geo.width if geo is not None else 1280
        geo_h = geo.height if geo is not None else 800
        count = max(1, len(filtered))
        cols, card_w, pv_w, pv_h = _solve_grid(count, geo_w, geo_h)
        self.grid.set_max_children_per_line(cols)
        self.grid.set_min_children_per_line(cols)

        for child in self.grid.get_children():
            self.grid.remove(child)
        self._cards = []
        self._preview_slots = []
        for window in filtered:
            wrapper, card = self._make_card(window, card_w, pv_w, pv_h)
            self._cards.append(card)
            self.grid.add(wrapper)
        self.grid.show_all()
        self._select_card(0)
        self._schedule_previews(pv_w, pv_h)

    def _make_card(self, window, card_w: int, pv_w: int, pv_h: int):
        Gtk = _Gtk
        h = self._helpers

        button = Gtk.Button()
        button.get_style_context().add_class("task-card")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.set_size_request(card_w, -1)

        image = Gtk.Image()
        image.set_size_request(pv_w, pv_h)
        image.set_halign(Gtk.Align.CENTER)
        image.get_style_context().add_class("task-preview")
        icon = h.safe(window.get_icon)
        if icon is not None:
            image.set_from_pixbuf(icon)
            image.set_pixel_size(48)
        content.pack_start(image, True, True, 0)
        if getattr(self.config, "thumbnails", True):
            self._preview_slots.append((image, window))

        name = h.window_title(window)
        title = Gtk.Label(label=name[:90])
        title.set_line_wrap(True)
        title.set_max_width_chars(24)
        title.set_halign(Gtk.Align.CENTER)
        title.get_style_context().add_class("task-title")
        content.pack_start(title, False, False, 0)

        badges = []
        if h.is_minimized(window):
            badges.append("Minimized")
        if h.needs_attention(window):
            badges.append("Needs attention")
        if badges:
            badge_label = Gtk.Label(label="  ·  ".join(badges))
            badge_label.set_opacity(0.6)
            badge_label.get_style_context().add_class("subheading")
            content.pack_start(badge_label, False, False, 0)

        button.add(content)
        button.connect("clicked", self._on_select, int(window.get_xid()))

        overlay = Gtk.Overlay()
        overlay.add(button)

        close_btn = Gtk.Button(label="×")
        close_btn.get_style_context().add_class("task-close")
        close_btn.set_tooltip_text("Close window")
        close_btn.set_halign(Gtk.Align.END)
        close_btn.set_valign(Gtk.Align.START)
        close_btn.set_margin_top(6)
        close_btn.set_margin_end(6)
        close_btn.connect("clicked", self._on_close_window, window)
        overlay.add_overlay(close_btn)
        return overlay, button

    def _on_close_window(self, _button, window) -> None:
        self._ignore_focus_out_until = time.monotonic() + 0.45
        close_window(window, _Gdk)
        target_xid = int(window.get_xid())
        self._all_windows = [w for w in self._all_windows if int(w.get_xid()) != target_xid]
        if not self._all_windows:
            self.hide()
            return
        self._rebuild_workspace_bar()
        self._apply_filters()
        self.window.present()

    def _schedule_previews(self, pv_w: int, pv_h: int) -> None:
        if not self._preview_slots or _GLib is None:
            return
        self._preview_gen += 1
        gen = self._preview_gen
        slots = list(self._preview_slots)

        def _step() -> bool:
            if gen != self._preview_gen or not self.window.get_visible():
                self._preview_source = None
                return False
            if not slots:
                self._preview_source = None
                return False
            image, win = slots.pop(0)
            if not self._helpers.is_minimized(win):
                pix = capture_thumbnail(win, _Gdk, max_width=pv_w, max_height=pv_h)
                if pix is not None:
                    image.set_from_pixbuf(pix)
            return bool(slots)

        self._preview_source = _GLib.idle_add(_step, priority=_GLib.PRIORITY_DEFAULT_IDLE)

    def _cancel_previews(self) -> None:
        self._preview_gen += 1
        if self._preview_source is not None and _GLib is not None:
            _GLib.source_remove(self._preview_source)
            self._preview_source = None

    def _select_card(self, index: int) -> None:
        if not self._cards:
            return
        self._selected_index = index % len(self._cards)
        for i, card in enumerate(self._cards):
            ctx = card.get_style_context()
            if i == self._selected_index:
                ctx.add_class("selected")
                if not self.search_entry.has_focus():
                    card.grab_focus()
            else:
                ctx.remove_class("selected")

    def _on_select(self, _button, xid: int) -> None:
        self.hide()
        self.activate_callback(xid)

    def _on_key(self, _window, event) -> bool:
        if event.keyval == _Gdk.KEY_Escape:
            self.hide()
            return True
        if event.keyval in (_Gdk.KEY_Right, _Gdk.KEY_Down):
            self._select_card(self._selected_index + 1)
            return True
        if event.keyval in (_Gdk.KEY_Left, _Gdk.KEY_Up):
            self._select_card(self._selected_index - 1)
            return True
        if event.keyval in (_Gdk.KEY_Return, _Gdk.KEY_KP_Enter):
            if self._cards:
                self._cards[self._selected_index].clicked()
            return True
        if not self.search_entry.has_focus() and event.string and event.string.isprintable():
            self.search_entry.grab_focus()
        return False

    def _on_delete(self, *_args) -> bool:
        self.hide()
        return True

    def _on_focus_out(self, *_args) -> bool:
        if time.monotonic() < self._ignore_focus_out_until:
            return False
        self.hide()
        return False
