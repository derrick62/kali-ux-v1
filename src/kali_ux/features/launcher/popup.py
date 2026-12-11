"""Floating Spotlight-style GTK3 Application Launcher popup."""

from __future__ import annotations

import os

from kali_ux.features.launcher.service import ApplicationLauncher
from kali_ux.features.window_switcher.engine.config import load_config
from kali_ux.features.window_switcher.engine.theme import ThemeManager
from kali_ux.platform.gtk import load_gtk3


class LauncherPopup:
    """Compact centered search-and-launch popup."""

    def __init__(self, Gtk, Gdk, config, launcher: ApplicationLauncher, *, on_close=None):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.launcher = launcher
        self.on_close = on_close
        self._entries = []

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Kali UX Launcher")
        self.window.set_name("kali-ux-popup")
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_app_paintable(True)
        self.window.set_default_size(560, 400)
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

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        frame.get_style_context().add_class("frame")

        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Search applications… (Enter to launch, Esc to close)")
        self.entry.connect("changed", lambda *_: self._refresh())
        self.entry.connect("activate", lambda *_: self._launch_selected())
        frame.pack_start(self.entry, False, False, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", lambda _lb, row: self._launch_row(row))
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(280)
        scroll.add(self.listbox)
        frame.pack_start(scroll, True, True, 0)

        self.window.add(frame)
        self.window.connect("key-press-event", self._on_key)
        self.window.connect("focus-out-event", lambda *_: self.hide() or False)
        self._refresh()

    def _refresh(self) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        self._entries = self.launcher.search(self.entry.get_text())[:12]
        for item in self._entries:
            row = self.Gtk.ListBoxRow()
            outer = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=10)
            outer.set_border_width(6)
            if item.icon:
                if os.path.isabs(item.icon) and os.path.exists(item.icon):
                    img = self.Gtk.Image.new_from_file(item.icon)
                else:
                    img = self.Gtk.Image.new_from_icon_name(
                        item.icon, self.Gtk.IconSize.DND
                    )
                img.set_pixel_size(28)
                outer.pack_start(img, False, False, 0)
            box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=2)
            name = self.Gtk.Label(label=item.name)
            name.set_halign(self.Gtk.Align.START)
            name.get_style_context().add_class("title")
            box.pack_start(name, False, False, 0)
            if item.description:
                desc = self.Gtk.Label(label=item.description[:80])
                desc.set_halign(self.Gtk.Align.START)
                desc.get_style_context().add_class("subheading")
                box.pack_start(desc, False, False, 0)
            outer.pack_start(box, True, True, 0)
            row.add(outer)
            self.listbox.add(row)
        self.listbox.show_all()
        first = self.listbox.get_row_at_index(0)
        if first is not None:
            self.listbox.select_row(first)

    def _launch_selected(self) -> None:
        row = self.listbox.get_selected_row()
        if row is not None:
            self._launch_row(row)
        elif self._entries:
            self.launcher.launch(self._entries[0])
            self.hide()

    def _launch_row(self, row) -> None:
        idx = row.get_index()
        if 0 <= idx < len(self._entries):
            self.launcher.launch(self._entries[idx])
            self.hide()

    def _on_key(self, _window, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.hide()
            return True
        if event.keyval in (self.Gdk.KEY_Down, self.Gdk.KEY_Up):
            cur = self.listbox.get_selected_row()
            idx = cur.get_index() if cur is not None else 0
            nxt = idx + (1 if event.keyval == self.Gdk.KEY_Down else -1)
            target = self.listbox.get_row_at_index(max(0, min(len(self._entries) - 1, nxt)))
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


def run_launcher_popup() -> int:
    if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        print("Application Launcher popup requires an active X11 session.")
        return 1
    Gdk, _GLib, Gtk, _Pango, _Wnck = load_gtk3()
    popup = LauncherPopup(
        Gtk, Gdk, load_config(), ApplicationLauncher(), on_close=Gtk.main_quit
    )
    popup.show()
    Gtk.main()
    return 0
