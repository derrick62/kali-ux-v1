"""Floating Win+V-style GTK3 Clipboard History popup."""

from __future__ import annotations

import os
from datetime import datetime

from kali_ux.features.clipboard_history.service import ClipboardHistory
from kali_ux.features.window_switcher.engine.config import load_config
from kali_ux.features.window_switcher.engine.theme import ThemeManager
from kali_ux.platform.gtk import load_gtk3


class ClipboardPopup:
    """Compact centered clipboard history picker."""

    def __init__(
        self,
        Gtk,
        Gdk,
        config,
        history: ClipboardHistory | None = None,
        *,
        on_close=None,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.history = history or ClipboardHistory()
        self.on_close = on_close
        self._items = []

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Clipboard")
        self.window.set_name("kali-ux-popup")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_app_paintable(True)
        self.window.set_default_size(500, 400)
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

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        frame.get_style_context().add_class("frame")

        header = Gtk.Box(spacing=8)
        title = Gtk.Label(label="Clipboard")
        title.set_halign(Gtk.Align.START)
        title.get_style_context().add_class("heading")
        header.pack_start(title, True, True, 0)
        clear_btn = Gtk.Button(label="Clear unpinned")
        clear_btn.connect(
            "clicked", lambda *_: (self.history.clear(keep_pinned=True), self._refresh())
        )
        header.pack_end(clear_btn, False, False, 0)
        frame.pack_start(header, False, False, 0)

        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text("Filter clipboard… (Enter to copy, Esc to close)")
        self.entry.connect("search-changed", lambda *_: self._refresh())
        self.entry.connect("activate", lambda *_: self._copy_selected())
        frame.pack_start(self.entry, False, False, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", lambda _lb, row: self._copy_row(row))
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(250)
        scroll.add(self.listbox)
        frame.pack_start(scroll, True, True, 0)

        self.window.add(frame)
        self.window.connect("key-press-event", self._on_key)
        self.window.connect("focus-out-event", lambda *_: self.hide() or False)

        # Seed with current clipboard text if session history is empty
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        current = cb.wait_for_text()
        if current:
            self.history.add(current)
        self._refresh()

    def _refresh(self) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        self._items = self.history.search(self.entry.get_text())[:30]
        if not self._items:
            empty_row = self.Gtk.ListBoxRow()
            empty_row.set_selectable(False)
            empty_row.set_activatable(False)
            empty = self.Gtk.Label(label="No clipboard entries yet.")
            empty.get_style_context().add_class("subheading")
            empty_row.add(empty)
            self.listbox.add(empty_row)
        for clip in self._items:
            row = self.Gtk.ListBoxRow()
            box = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_border_width(6)
            details = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=2)
            snippet = clip.text.replace("\n", " ").replace("\r", " ")[:120]
            lbl = self.Gtk.Label(label=snippet)
            lbl.set_halign(self.Gtk.Align.START)
            lbl.get_style_context().add_class("title")
            ts = datetime.fromtimestamp(clip.captured_at).strftime("%H:%M:%S")
            sub = self.Gtk.Label(label=f"{ts} · Pinned" if clip.pinned else ts)
            sub.set_halign(self.Gtk.Align.START)
            sub.get_style_context().add_class("subheading")
            details.pack_start(lbl, False, False, 0)
            details.pack_start(sub, False, False, 0)
            pin_btn = self.Gtk.Button(label="Unpin" if clip.pinned else "Pin")
            pin_btn.connect(
                "clicked",
                lambda _b, d=clip.digest, p=not clip.pinned: (
                    self.history.pin(d, p),
                    self._refresh(),
                ),
            )
            box.pack_start(details, True, True, 0)
            box.pack_end(pin_btn, False, False, 0)
            row.add(box)
            self.listbox.add(row)
        self.listbox.show_all()
        first = self.listbox.get_row_at_index(0)
        if first is not None and self._items:
            self.listbox.select_row(first)

    def _copy_selected(self) -> None:
        row = self.listbox.get_selected_row()
        if row is not None:
            self._copy_row(row)

    def _copy_row(self, row) -> None:
        idx = row.get_index()
        if 0 <= idx < len(self._items):
            cb = self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD)
            cb.set_text(self._items[idx].text, -1)
            cb.store()
            while self.Gtk.events_pending():
                self.Gtk.main_iteration()
            self.hide()

    def _on_key(self, _w, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        if event.keyval in (self.Gdk.KEY_Return, self.Gdk.KEY_KP_Enter) and self._items:
            self._copy_selected()
            return True
        if event.keyval in (self.Gdk.KEY_Down, self.Gdk.KEY_Up) and self._items:
            cur = self.listbox.get_selected_row()
            idx = cur.get_index() if cur is not None else 0
            nxt = idx + (1 if event.keyval == self.Gdk.KEY_Down else -1)
            target = self.listbox.get_row_at_index(max(0, min(len(self._items) - 1, nxt)))
            if target is not None:
                self.listbox.select_row(target)
            return True
        return False

    def show(self) -> None:
        self.window.show_all()
        self.window.present()
        self.entry.grab_focus()

    def hide(self) -> None:
        self.window.hide()
        if self.on_close is not None:
            self.on_close()


def run_clipboard_popup() -> int:
    if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        print("Clipboard popup requires an active X11 session.")
        return 1
    Gdk, _GLib, Gtk, _Pango, _Wnck = load_gtk3()
    popup = ClipboardPopup(Gtk, Gdk, load_config(), on_close=Gtk.main_quit)
    popup.show()
    Gtk.main()
    return 0
