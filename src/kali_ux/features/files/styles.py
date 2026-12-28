"""GTK3 CSS styling, toolkit loader, and desktop clipboard bridge for Kali UX Files."""

from __future__ import annotations

from collections.abc import Sequence

from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.features.files.model import Location
from kali_ux.features.files.operations import (
    ClipboardMode,
    decode_gnome_copied_files,
    decode_uri_list,
    encode_gnome_copied_files,
    encode_uri_list,
)
from kali_ux.features.files.session import GNOME_COPIED_FILES_MIME, URI_LIST_MIME


def _load_files_gtk3():
    """Load GTK 3 / GDK 3 / GLib / Pango explicitly without requiring Wnck."""
    try:
        import gi
    except ImportError as exc:
        raise RuntimeError(
            "Kali UX Files needs PyGObject and GTK3. "
            "Install python3-gi and gir1.2-gtk-3.0 from apt."
        ) from exc

    try:
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("Pango", "1.0")
        from gi.repository import Gdk, GLib, Gtk, Pango
    except (ValueError, gi.RepositoryError) as exc:
        raise RuntimeError(
            "Kali UX Files needs a consistent GTK3 stack. "
            "Install python3-gi and gir1.2-gtk-3.0 from apt."
        ) from exc

    return Gdk, GLib, Gtk, Pango


def build_files_css(tokens: DesignTokens | None = None) -> str:
    """Return theme-respecting GTK3 CSS for the Kali UX Files shell."""
    t = tokens or DesignTokens()
    transition_rule = (
        f"transition: background-color {t.effective_transition_ms}ms ease;"
        if t.effective_transition_ms > 0
        else "transition: none;"
    )
    return (
        build_css(t)
        + f"""
.files-window {{
    background-color: @theme_base_color;
    color: @theme_fg_color;
}}
.files-tab-strip {{
    padding: 6px {t.space_sm}px 0 {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: shade(@theme_bg_color, 0.94);
}}
.files-tab-pill {{
    border-radius: 8px 8px 0 0;
    padding: 4px {t.space_sm}px;
    border: 1px solid transparent;
    border-bottom: none;
    background-color: transparent;
    {transition_rule}
}}
.files-tab-pill:hover {{
    background-color: alpha(@theme_fg_color, 0.06);
}}
.files-tab-pill-active {{
    background-color: @theme_base_color;
    border-color: alpha(@theme_fg_color, 0.13);
    font-weight: 600;
}}
.files-nav-bar {{
    padding: 6px {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.08);
    background-color: @theme_base_color;
}}
.files-command-bar {{
    padding: 4px {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: alpha(@theme_base_color, 0.96);
}}
.files-transfer-card {{
    margin: 6px {t.space_md}px;
    padding: 10px 14px;
    border-radius: {t.radius_md}px;
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_selected_bg_color, 0.35);
}}
.files-transfer-bar trough {{
    min-height: 6px;
    border-radius: 999px;
    background-color: alpha(@theme_fg_color, 0.12);
}}
.files-transfer-bar progress {{
    min-height: 6px;
    border-radius: 999px;
    background-color: @theme_selected_bg_color;
}}
.files-listbox {{
    background-color: @theme_base_color;
    padding: 4px 0;
}}
.files-listbox row {{
    border-radius: 8px;
    margin: 1px 8px;
    {transition_rule}
}}
.files-listbox row:hover {{
    background-color: alpha(@theme_fg_color, 0.05);
}}
.files-listbox row:selected {{
    background-image: none;
    background-color: alpha(@theme_selected_bg_color, 0.30);
    border: 1px solid @theme_selected_bg_color;
    color: @theme_fg_color;
}}
.files-flowbox {{
    background-color: @theme_base_color;
}}
.files-flowbox flowboxchild {{
    border-radius: 8px;
    padding: 2px;
    border: 1px solid transparent;
    {transition_rule}
}}
.files-flowbox flowboxchild:selected {{
    background-image: none;
    background-color: alpha(@theme_selected_bg_color, 0.30);
    border: 1px solid @theme_selected_bg_color;
    color: @theme_fg_color;
}}
.files-flowbox flowboxchild:selected .files-icon-tile {{
    background-color: alpha(@theme_selected_bg_color, 0.16);
}}
.files-cmd-btn {{
    padding: 5px {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    border: 1px solid transparent;
    background: transparent;
    {transition_rule}
}}
.files-cmd-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
}}
.files-cmd-btn:focus,
.files-crumb-btn:focus,
.files-sidebar-btn:focus {{
    outline: 2px solid @theme_selected_bg_color;
    outline-offset: -2px;
}}
.files-cmd-btn-active {{
    background-color: alpha(@theme_selected_bg_color, 0.22);
    border-color: alpha(@theme_selected_bg_color, 0.40);
}}
.files-address-box {{
    border-radius: {t.radius_sm}px;
    border: 1px solid alpha(@theme_fg_color, 0.16);
    background-color: alpha(@theme_bg_color, 0.55);
    padding: 2px {t.space_xs}px;
}}
.files-crumb-btn {{
    padding: 2px {t.space_xs}px;
    border-radius: {t.radius_sm}px;
    border: none;
    background: transparent;
    {transition_rule}
}}
.files-crumb-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
}}
.files-sidebar {{
    padding: {t.space_sm}px;
    border-right: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: shade(@theme_bg_color, 0.94);
}}
.files-sidebar-btn {{
    padding: 6px {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    border: none;
    background: transparent;
    {transition_rule}
}}
.files-sidebar-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
}}
.files-sidebar-btn-active {{
    background-color: alpha(@theme_selected_bg_color, 0.22);
    font-weight: 600;
}}
.files-row {{
    padding: 7px {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    margin: 1px {t.space_xs}px;
}}
.files-text-preview {{
    font-family: monospace;
    font-size: {t.font_caption_pt}pt;
    padding: {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    background-color: alpha(@theme_base_color, 0.78);
    border: 1px solid alpha(@theme_fg_color, 0.12);
}}
.files-search-entry {{
    border-radius: {t.radius_sm}px;
}}
.files-col-header {{
    padding: 4px {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.12);
    background-color: alpha(@theme_bg_color, 0.90);
    font-size: {t.font_caption_pt}pt;
    font-weight: 600;
}}
.files-broken-symlink {{
    opacity: 0.55;
    font-style: italic;
}}
.files-menu-heading {{
    font-size: {t.font_caption_pt}pt;
    font-weight: 700;
    opacity: 0.65;
    padding: 4px 8px 2px 8px;
}}
.files-menu-check {{
    padding: 5px 8px;
    border-radius: 6px;
}}
.files-menu-check:hover {{
    background-color: alpha(@theme_fg_color, 0.06);
}}
.files-menu-accel {{
    font-size: {t.font_caption_pt}pt;
    opacity: 0.55;
}}
.files-icon-tile {{
    padding: 6px 4px;
    border-radius: {t.radius_sm}px;
    border: 1px solid transparent;
    {transition_rule}
}}
.files-icon-tile:hover {{
    background-color: alpha(@theme_fg_color, 0.06);
}}
.files-details-pane {{
    padding: {t.space_md}px;
    border-left: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: alpha(@theme_bg_color, 0.94);
}}
.files-context-quick-row {{
    padding: {t.space_xs}px;
}}
.files-status-bar {{
    padding: {t.space_xs}px {t.space_md}px;
    border-top: 1px solid alpha(@theme_fg_color, 0.10);
    font-size: {t.font_caption_pt}pt;
    opacity: 0.82;
}}
.files-error-banner {{
    padding: {t.space_xs}px {t.space_md}px;
    background-color: alpha(@error_color, 0.16);
    border-bottom: 1px solid alpha(@error_color, 0.35);
}}
/* Native desktop finish */
.files-listbox row {{ margin: 0 4px; border-radius: 4px; transition: none; }}
.files-listbox row:selected {{ border: none; }}
.files-listbox row:selected:backdrop,
.files-flowbox flowboxchild:selected:backdrop {{
    background-color: alpha(@theme_fg_color, 0.10);
    border-color: transparent;
}}
.files-flowbox flowboxchild, .files-icon-tile {{ border-radius: 4px; transition: none; }}
.files-col-header {{ padding: 0 10px; font-weight: normal; background-color: @theme_base_color; }}
.files-col-header button {{ padding: 4px 0; min-width: 0; border: none; border-radius: 0; }}
.files-cmd-btn:active, .files-sidebar-btn:active, .files-crumb-btn:active {{
    background-color: alpha(@theme_fg_color, 0.14);
}}
.files-tab-pill {{ border-radius: 6px 6px 0 0; }}
"""
    )


class GtkDesktopClipboardBridge:
    """Bridges Kali UX Files clipboard with GTK/X11 (x-special/gnome-copied-files + text/uri-list)."""

    def __init__(self, Gdk, Gtk) -> None:
        self._Gdk = Gdk
        self._Gtk = Gtk
        self._gnome_atom = Gdk.Atom.intern(GNOME_COPIED_FILES_MIME, False)
        self._uri_atom = Gdk.Atom.intern(URI_LIST_MIME, False)
        self._text_atom = Gdk.Atom.intern("UTF8_STRING", False)
        self._payload_gnome = ""
        self._payload_uris = ""
        self._payload_text = ""

    def publish(self, mode: ClipboardMode, uris: Sequence[str]) -> None:
        Gtk, Gdk = self._Gtk, self._Gdk
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self._payload_gnome = encode_gnome_copied_files(mode, uris)
        self._payload_uris = encode_uri_list(uris)
        self._payload_text = "\n".join(Location.from_uri(u).posix_path or u for u in uris)

        targets = [
            Gtk.TargetEntry.new(GNOME_COPIED_FILES_MIME, 0, 1),
            Gtk.TargetEntry.new(URI_LIST_MIME, 0, 2),
            Gtk.TargetEntry.new("UTF8_STRING", 0, 3),
        ]

        def _get_func(_cb, sel, info, _data=None) -> None:
            if info == 1:
                sel.set(self._gnome_atom, 8, self._payload_gnome.encode("utf-8"))
            elif info == 2:
                sel.set(self._uri_atom, 8, self._payload_uris.encode("utf-8"))
            else:
                sel.set_text(self._payload_text, -1)

        def _clear_func(_cb, _data=None) -> None:
            pass

        cb.set_with_data(targets, _get_func, _clear_func)
        cb.store()

    def read(self) -> tuple[ClipboardMode, tuple[str, ...]] | None:
        Gtk, Gdk = self._Gtk, self._Gdk
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        try:
            raw_gnome = cb.wait_for_contents(self._gnome_atom)
            if raw_gnome is not None:
                data = raw_gnome.get_data()
                if data:
                    parsed = decode_gnome_copied_files(bytes(data).decode("utf-8", errors="replace"))
                    if parsed is not None:
                        return parsed
            raw_uris = cb.wait_for_contents(self._uri_atom)
            if raw_uris is not None:
                data = raw_uris.get_data()
                if data:
                    uris = decode_uri_list(bytes(data).decode("utf-8", errors="replace"))
                    if uris:
                        return ClipboardMode.COPY, uris
        except Exception:
            return None
        return None
