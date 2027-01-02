"""Phase 3 Focused Writing MVP GTK3 application shell for Kali UX Writer."""

from __future__ import annotations

import json
from pathlib import Path

from kali_ux.core.paths import CONFIG_HOME
from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.features.writer.adapters import AdapterError, AdapterWarning, FormatRegistry
from kali_ux.features.writer.export_print import (
    export_document_to_pdf,
    run_print_dialog,
    run_print_preview,
)
from kali_ux.features.writer.formatting import (
    FONT_SIZES_PT,
    adjust_indent,
    apply_alignment,
    apply_block_style,
    apply_font_size,
    apply_text_color,
    configure_writer_tags,
    extract_rich_document_from_buffer,
    find_matches,
    insert_hyperlink,
    insert_page_break,
    insert_table,
    load_rich_document_into_buffer,
)
from kali_ux.features.writer.integration import (
    discover_advanced_editor,
    open_in_advanced_editor,
)
from kali_ux.features.writer.model import (
    PAPER_SIZES_PT,
    BlockType,
    TextAlignment,
    WriterDocument,
)
from kali_ux.features.writer.recent import RecentDocumentsStore
from kali_ux.features.writer.recovery import RecoveryEntry, RecoveryManager
from kali_ux.features.writer.session import (
    ActionableError,
    WriterSessionController,
    format_actionable_error,
)
from kali_ux.features.writer.spellcheck import SpellCheckService
from kali_ux.features.writer.spike_view import check_writer_environment
from kali_ux.features.writer.templates import BUILT_IN_TEMPLATES
from kali_ux.ui.window_state import clamp_geometry_to_workareas

DEBOUNCE_EDIT_MS = 600
AUTOSAVE_INTERVAL_SEC = 30
WRITER_GEOMETRY_PATH = CONFIG_HOME / "writer-window.json"

WRITER_MVP_CSS = """
.kali-writer-viewport {
    background-color: @theme_bg_color;
}
.kali-writer-toolbar {
    padding: 6px 10px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.14);
}
.kali-writer-findbar {
    padding: 6px 12px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.14);
    background-color: @theme_base_color;
}
.kali-writer-page {
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_fg_color, 0.18);
    border-radius: 6px;
    padding: 40px 54px;
}
.kali-writer-textview,
.kali-writer-textview text {
    background-color: @theme_base_color;
    color: @theme_text_color;
    font-size: 11.5pt;
}
.kali-writer-statusbar {
    padding: 5px 12px;
    border-top: 1px solid alpha(@theme_fg_color, 0.12);
    font-size: 9.5pt;
}
.kali-writer-start-shell {
    padding: 28px 36px;
}
.kali-writer-start-title {
    font-size: 20pt;
    font-weight: 700;
}
.kali-writer-start-subtitle {
    opacity: 0.78;
    font-size: 10.5pt;
}
.kali-writer-section-heading {
    font-size: 11pt;
    font-weight: 600;
    margin-top: 14px;
    margin-bottom: 6px;
}
.kali-writer-card-btn {
    padding: 12px 14px;
    border-radius: 8px;
}
"""

# Backward-compatible alias used by Phase 2 tests and callers.
extract_document_from_buffer_fast = extract_rich_document_from_buffer


def _load_gtk3_app():
    """Load GTK3, Gdk, GLib, Pango, and GdkPixbuf with explicit version pinning."""
    try:
        import gi
    except ImportError as exc:
        raise RuntimeError(
            "Kali UX Writer requires PyGObject and GTK3 (python3-gi, gir1.2-gtk-3.0)."
        ) from exc

    try:
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("Pango", "1.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
    except (ValueError, gi.RepositoryError) as exc:
        raise RuntimeError(
            "Kali UX Writer needs GTK3, Pango, and GdkPixbuf (gir1.2-gtk-3.0)."
        ) from exc
    return Gdk, GdkPixbuf, GLib, Gtk, Pango


class WriterWindow:
    """Phase 3 Focused Writing MVP GTK3 window."""

    def __init__(
        self,
        *,
        controller: WriterSessionController | None = None,
        initial_path: Path | None = None,
        show_start_screen: bool | None = None,
    ) -> None:
        Gdk, GdkPixbuf, GLib, Gtk, Pango = _load_gtk3_app()
        self.Gdk = Gdk
        self.GdkPixbuf = GdkPixbuf
        self.GLib = GLib
        self.Gtk = Gtk
        self.Pango = Pango

        self.controller = controller or WriterSessionController(
            registry=FormatRegistry(),
            recovery=RecoveryManager(),
            recent=RecentDocumentsStore(sync_gtk_recent=True),
        )
        self._suppress_change = False
        self._debounce_source_id: int | None = None
        self._autosave_source_id: int | None = None
        self._banner_timer_id: int | None = None
        self._recent_menu = None
        self._start_recent_box = None
        self._recovery_list_box = None
        self._page_box = None
        self._info_bar = None
        self._info_label = None
        self._find_matches: list[tuple[int, int]] = []
        self._find_index: int = -1
        self.spellcheck = SpellCheckService(self.controller.document.metadata.language)
        self.tokens = self._detect_tokens()

        self._apply_css()
        self._build_window()
        self._restore_geometry()
        self._render_active_document()
        self._start_autosave_timer()

        if initial_path is not None:
            if initial_path.exists():
                outcome = self.controller.open_document(initial_path)
                if outcome.ok:
                    self._render_active_document()
                elif outcome.error is not None:
                    self._show_error(outcome.error)
            else:
                self.controller.state_machine.path = initial_path
                self._refresh_chrome()
            self._show_editor_view()
        else:
            if self.controller.list_recoverable():
                self._show_recovery_view()
            else:
                start_mode = True if show_start_screen is None else show_start_screen
                if start_mode and not self.controller.is_dirty:
                    self._show_start_view()
                else:
                    self._show_editor_view()

    def _detect_tokens(self) -> DesignTokens:
        reduced = False
        try:
            settings = self.Gtk.Settings.get_default()
            if settings is not None and not settings.get_property("gtk-enable-animations"):
                reduced = True
        except Exception:
            pass
        return DesignTokens(reduced_motion=reduced)

    def _apply_css(self) -> None:
        provider = self.Gtk.CssProvider()
        css = build_css(self.tokens) + "\n" + WRITER_MVP_CSS
        provider.load_from_data(css.encode("utf-8"))
        screen = self.Gdk.Screen.get_default()
        if screen is not None:
            self.Gtk.StyleContext.add_provider_for_screen(
                screen, provider, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _restore_geometry(self) -> None:
        if not WRITER_GEOMETRY_PATH.is_file():
            return
        try:
            raw = json.loads(WRITER_GEOMETRY_PATH.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            workareas: list[tuple[int, int, int, int]] = []
            display = self.Gdk.Display.get_default()
            if display is not None:
                for i in range(display.get_n_monitors()):
                    mon = display.get_monitor(i)
                    if mon is not None:
                        wa = mon.get_workarea()
                        workareas.append((wa.x, wa.y, wa.width, wa.height))
            clamped = clamp_geometry_to_workareas(raw, workareas)
            self.window.resize(int(clamped["width"]), int(clamped["height"]))
            if clamped.get("x") is not None and clamped.get("y") is not None:
                self.window.move(int(clamped["x"]), int(clamped["y"]))
            if clamped.get("maximized"):
                self.window.maximize()
        except Exception:
            pass

    def _save_geometry(self) -> None:
        try:
            w, h = self.window.get_size()
            x, y = self.window.get_position()
            state = self.window.get_window().get_state() if self.window.get_window() else 0
            maximized = bool(state & self.Gdk.WindowState.MAXIMIZED)
            payload = {"x": int(x), "y": int(y), "width": int(w), "height": int(h), "maximized": maximized}
            WRITER_GEOMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
            WRITER_GEOMETRY_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def _set_accessible(widget, name: str, description: str = "") -> None:
        try:
            acc = widget.get_accessible()
            if acc is not None:
                acc.set_name(name)
                if description:
                    acc.set_description(description)
        except Exception:
            pass

    def _show_banner(self, message: str, msg_type=None) -> None:
        if self._info_bar is None or self._info_label is None:
            return
        self._info_bar.set_message_type(msg_type or self.Gtk.MessageType.INFO)
        self._info_label.set_text(message)
        self._info_bar.show()
        if self._banner_timer_id is not None:
            self.GLib.source_remove(self._banner_timer_id)
        self._banner_timer_id = self.GLib.timeout_add_seconds(5, self._hide_banner)

    def _hide_banner(self) -> bool:
        self._banner_timer_id = None
        if self._info_bar is not None:
            self._info_bar.hide()
        return False

    def _build_window(self) -> None:
        Gtk = self.Gtk
        self.window = Gtk.Window(title=self.controller.window_title())
        if hasattr(self.window, "set_wmclass"):
            self.window.set_wmclass("kali-ux-writer", "Kali UX Writer")
        self.window.set_icon_name("x-office-document")
        self.window.set_default_size(1040, 760)
        self.window.connect("delete-event", self._on_delete_event)

        self.accel_group = Gtk.AccelGroup()
        self.window.add_accel_group(self.accel_group)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.window.add(root)

        root.pack_start(self._build_menubar(), False, False, 0)

        self._info_bar = Gtk.InfoBar()
        self._info_bar.set_show_close_button(True)
        self._info_bar.connect("response", lambda bar, *_: bar.hide())
        self._info_bar.set_no_show_all(True)
        self._info_label = Gtk.Label(xalign=0.0)
        self._info_label.set_line_wrap(True)
        self._info_bar.get_content_area().pack_start(self._info_label, True, True, 0)
        root.pack_start(self._info_bar, False, False, 0)

        self.stack = Gtk.Stack()
        if self.tokens.reduced_motion:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.stack.set_transition_duration(0)
        else:
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self.stack.set_transition_duration(self.tokens.effective_transition_ms)
        root.pack_start(self.stack, True, True, 0)

        self.stack.add_named(self._build_start_screen(), "start")
        self.stack.add_named(self._build_recovery_screen(), "recovery")
        self.stack.add_named(self._build_editor_view(), "editor")

    def _add_menu_item(self, menu, label: str, callback, accel: str | None = None):
        item = self.Gtk.MenuItem.new_with_mnemonic(label)
        item.connect("activate", lambda _w: callback())
        if accel:
            key, mod = self.Gtk.accelerator_parse(accel)
            if key:
                item.add_accelerator(
                    "activate",
                    self.accel_group,
                    key,
                    mod,
                    self.Gtk.AccelFlags.VISIBLE,
                )
        menu.append(item)
        return item

    def _build_menubar(self):
        Gtk = self.Gtk
        bar = Gtk.MenuBar()

        # File
        file_item = Gtk.MenuItem.new_with_mnemonic("_File")
        file_menu = Gtk.Menu()
        file_item.set_submenu(file_menu)
        self._add_menu_item(file_menu, "_Start Screen", self._show_start_view)
        file_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(file_menu, "_New Blank Document", self.action_new, "<Primary>n")
        self._add_menu_item(file_menu, "_Open…", self.action_open, "<Primary>o")

        recent_item = Gtk.MenuItem.new_with_mnemonic("Open _Recent")
        self._recent_menu = Gtk.Menu()
        recent_item.set_submenu(self._recent_menu)
        file_menu.append(recent_item)
        self._rebuild_recent_menu()

        file_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(file_menu, "_Save", self.action_save, "<Primary>s")
        self._add_menu_item(file_menu, "Save _As…", self.action_save_as, "<Primary><Shift>s")
        self._add_menu_item(
            file_menu, "Export as _PDF…", self.action_export_pdf, "<Primary><Shift>e"
        )
        self._add_menu_item(file_menu, "Page Set_up…", self.action_page_setup)
        self._add_menu_item(file_menu, "Document P_roperties…", self.action_document_properties)
        self._add_menu_item(file_menu, "Print Pre_view…", self.action_print_preview)
        self._add_menu_item(file_menu, "_Print…", self.action_print, "<Primary>p")
        file_menu.append(Gtk.SeparatorMenuItem())
        adv = discover_advanced_editor()
        adv_label = (
            f"Open in {adv.display_name} (Advanced Editor)"
            if adv is not None
            else "Open in Advanced Editor (LibreOffice)"
        )
        self._add_menu_item(file_menu, adv_label, self.action_open_in_advanced_editor)
        file_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(file_menu, "_Close Document", self.action_close, "<Primary>w")
        self._add_menu_item(file_menu, "_Quit", self.action_quit, "<Primary>q")
        bar.append(file_item)

        # Edit
        edit_item = Gtk.MenuItem.new_with_mnemonic("_Edit")
        edit_menu = Gtk.Menu()
        edit_item.set_submenu(edit_menu)
        self._add_menu_item(edit_menu, "_Undo", self.action_undo, "<Primary>z")
        self._add_menu_item(edit_menu, "_Redo", self.action_redo, "<Primary>y")
        edit_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(edit_menu, "Cu_t", self._action_cut, "<Primary>x")
        self._add_menu_item(edit_menu, "_Copy", self._action_copy, "<Primary>c")
        self._add_menu_item(edit_menu, "_Paste", self._action_paste, "<Primary>v")
        edit_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(edit_menu, "_Find…", self.action_show_find, "<Primary>f")
        bar.append(edit_item)

        # Insert
        insert_item = Gtk.MenuItem.new_with_mnemonic("_Insert")
        insert_menu = Gtk.Menu()
        insert_item.set_submenu(insert_menu)
        self._add_menu_item(insert_menu, "_Table…", self.action_insert_table)
        self._add_menu_item(insert_menu, "_Image…", self.action_insert_image)
        self._add_menu_item(insert_menu, "_Link…", self.action_insert_link, "<Primary>k")
        self._add_menu_item(
            insert_menu, "_Page Break", self.action_insert_page_break, "<Primary>Return"
        )
        bar.append(insert_item)

        # Format
        fmt_item = Gtk.MenuItem.new_with_mnemonic("F_ormat")
        fmt_menu = Gtk.Menu()
        fmt_item.set_submenu(fmt_menu)
        self._add_menu_item(fmt_menu, "_Bold", lambda: self.toggle_tag("bold"), "<Primary>b")
        self._add_menu_item(fmt_menu, "_Italic", lambda: self.toggle_tag("italic"), "<Primary>i")
        self._add_menu_item(
            fmt_menu, "_Underline", lambda: self.toggle_tag("underline"), "<Primary>u"
        )
        fmt_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(
            fmt_menu, "Normal Paragraph", lambda: self.action_block_style(BlockType.PARAGRAPH)
        )
        self._add_menu_item(
            fmt_menu, "Heading _1", lambda: self.action_block_style(BlockType.HEADING_1)
        )
        self._add_menu_item(
            fmt_menu, "Heading _2", lambda: self.action_block_style(BlockType.HEADING_2)
        )
        self._add_menu_item(
            fmt_menu, "Heading _3", lambda: self.action_block_style(BlockType.HEADING_3)
        )
        fmt_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(
            fmt_menu, "Bullet List", lambda: self.action_block_style(BlockType.BULLET_LIST)
        )
        self._add_menu_item(
            fmt_menu, "Numbered List", lambda: self.action_block_style(BlockType.NUMBERED_LIST)
        )
        self._add_menu_item(fmt_menu, "Increase Indent", lambda: self.action_indent(1))
        self._add_menu_item(fmt_menu, "Decrease Indent", lambda: self.action_indent(-1))
        fmt_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(
            fmt_menu, "Align Left", lambda: self.action_align(TextAlignment.LEFT)
        )
        self._add_menu_item(
            fmt_menu, "Align Center", lambda: self.action_align(TextAlignment.CENTER)
        )
        self._add_menu_item(
            fmt_menu, "Align Right", lambda: self.action_align(TextAlignment.RIGHT)
        )
        self._add_menu_item(
            fmt_menu, "Justify", lambda: self.action_align(TextAlignment.JUSTIFY)
        )
        bar.append(fmt_item)

        # Tools
        tools_item = Gtk.MenuItem.new_with_mnemonic("_Tools")
        tools_menu = Gtk.Menu()
        tools_item.set_submenu(tools_menu)
        self._add_menu_item(tools_menu, "_Spell Check…", self.action_spell_check, "F7")
        self._add_menu_item(tools_menu, "_Recovery Manager", self._show_recovery_view)
        bar.append(tools_item)

        return bar

    def _build_start_screen(self):
        Gtk = self.Gtk
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        shell.get_style_context().add_class("kali-writer-start-shell")
        shell.set_halign(Gtk.Align.CENTER)
        shell.set_size_request(780, -1)

        title = Gtk.Label(label="Kali UX Writer", xalign=0.0)
        title.get_style_context().add_class("kali-writer-start-title")
        subtitle = Gtk.Label(
            label="A calm, native writing workspace for everyday documents.",
            xalign=0.0,
        )
        subtitle.get_style_context().add_class("kali-writer-start-subtitle")
        shell.pack_start(title, False, False, 0)
        shell.pack_start(subtitle, False, False, 0)

        primary_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        new_btn = Gtk.Button(label="New Blank Document")
        new_btn.get_style_context().add_class("suggested-action")
        new_btn.get_style_context().add_class("kali-writer-card-btn")
        new_btn.connect("clicked", lambda _w: self.action_new())
        open_btn = Gtk.Button(label="Open Document…")
        open_btn.get_style_context().add_class("kali-writer-card-btn")
        open_btn.connect("clicked", lambda _w: self.action_open())
        back_btn = Gtk.Button(label="Return to Current Document")
        back_btn.get_style_context().add_class("kali-writer-card-btn")
        back_btn.connect("clicked", lambda _w: self._show_editor_view())
        primary_row.pack_start(new_btn, False, False, 0)
        primary_row.pack_start(open_btn, False, False, 0)
        primary_row.pack_start(back_btn, False, False, 0)
        shell.pack_start(primary_row, False, False, 8)

        tpl_heading = Gtk.Label(label="Starter Templates", xalign=0.0)
        tpl_heading.get_style_context().add_class("kali-writer-section-heading")
        shell.pack_start(tpl_heading, False, False, 0)

        tpl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        for tpl in BUILT_IN_TEMPLATES:
            if tpl.key == "blank":
                continue
            card = Gtk.Button()
            card.get_style_context().add_class("kali-writer-card-btn")
            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            lbl_title = Gtk.Label(label=tpl.title, xalign=0.0)
            lbl_desc = Gtk.Label(label=tpl.description, xalign=0.0)
            lbl_desc.set_line_wrap(True)
            lbl_desc.set_max_width_chars(24)
            lbl_desc.get_style_context().add_class("kali-writer-start-subtitle")
            vbox.pack_start(lbl_title, False, False, 0)
            vbox.pack_start(lbl_desc, False, False, 0)
            card.add(vbox)
            card.connect("clicked", lambda _w, key=tpl.key: self.action_new_from_template(key))
            tpl_row.pack_start(card, True, True, 0)
        shell.pack_start(tpl_row, False, False, 0)

        rec_heading = Gtk.Label(label="Recent Documents", xalign=0.0)
        rec_heading.get_style_context().add_class("kali-writer-section-heading")
        shell.pack_start(rec_heading, False, False, 0)

        self._start_recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        shell.pack_start(self._start_recent_box, False, False, 0)
        self._rebuild_start_recents()

        scroller.add(shell)
        return scroller

    def _build_editor_view(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(self._build_toolbar(), False, False, 0)
        box.pack_start(self._build_find_bar(), False, False, 0)

        self.text_view = Gtk.TextView()
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.set_pixels_above_lines(2)
        self.text_view.set_pixels_below_lines(4)
        self.text_view.get_style_context().add_class("kali-writer-textview")
        self._set_accessible(
            self.text_view,
            "Document editor",
            "Main rich-text document canvas",
        )
        self.text_buffer = self.text_view.get_buffer()
        configure_writer_tags(self.text_buffer, Gtk, self.Pango)
        self.text_buffer.connect("changed", self._on_buffer_changed)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.get_style_context().add_class("kali-writer-viewport")
        box.pack_start(scroller, True, True, 0)

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        outer.set_margin_top(24)
        outer.set_margin_bottom(24)
        outer.set_halign(Gtk.Align.CENTER)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.set_size_request(740, 900)
        page.get_style_context().add_class("kali-writer-page")
        page.pack_start(self.text_view, True, True, 0)
        self._page_box = page
        outer.pack_start(page, False, False, 0)
        scroller.add(outer)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_row.get_style_context().add_class("kali-writer-statusbar")
        self.status_label = Gtk.Label(xalign=0.0)
        start_btn = Gtk.Button(label="Start Screen")
        start_btn.set_relief(Gtk.ReliefStyle.NONE)
        start_btn.connect("clicked", lambda _w: self._show_start_view())
        status_row.pack_start(self.status_label, True, True, 0)
        status_row.pack_end(start_btn, False, False, 0)
        box.pack_start(status_row, False, False, 0)

        return box

    def _build_toolbar(self):
        Gtk = self.Gtk
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        toolbar.get_style_context().add_class("kali-writer-toolbar")

        # Style selector
        style_combo = Gtk.ComboBoxText()
        style_options = (
            ("paragraph", "Normal", BlockType.PARAGRAPH),
            ("heading_1", "Heading 1", BlockType.HEADING_1),
            ("heading_2", "Heading 2", BlockType.HEADING_2),
            ("heading_3", "Heading 3", BlockType.HEADING_3),
        )
        for key, label, _btype in style_options:
            style_combo.append(key, label)
        style_combo.set_active_id("paragraph")
        style_combo.set_tooltip_text("Paragraph style")
        style_map = {key: btype for key, _l, btype in style_options}
        style_combo.connect(
            "changed",
            lambda cb: self.action_block_style(style_map[cb.get_active_id()])
            if cb.get_active_id() in style_map
            else None,
        )
        toolbar.pack_start(style_combo, False, False, 0)

        # Font size selector
        size_combo = Gtk.ComboBoxText()
        for pt in FONT_SIZES_PT:
            size_combo.append(str(pt), f"{pt} pt")
        size_combo.set_active_id("12")
        size_combo.set_tooltip_text("Font size")
        size_combo.connect(
            "changed",
            lambda cb: self.action_font_size(int(cb.get_active_id()))
            if cb.get_active_id()
            else None,
        )
        toolbar.pack_start(size_combo, False, False, 0)

        toolbar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)

        for label, tip, tag_name in (
            ("B", "Bold (Ctrl+B)", "bold"),
            ("I", "Italic (Ctrl+I)", "italic"),
            ("U", "Underline (Ctrl+U)", "underline"),
        ):
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(tip)
            btn.connect("clicked", lambda _w, tn=tag_name: self.toggle_tag(tn))
            toolbar.pack_start(btn, False, False, 0)

        color_btn = Gtk.ColorButton()
        color_btn.set_tooltip_text("Text color")
        color_btn.connect("color-set", self._on_color_selected)
        toolbar.pack_start(color_btn, False, False, 0)

        toolbar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)

        for label, tip, align in (
            ("L", "Align Left", TextAlignment.LEFT),
            ("C", "Align Center", TextAlignment.CENTER),
            ("R", "Align Right", TextAlignment.RIGHT),
            ("J", "Justify", TextAlignment.JUSTIFY),
        ):
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(tip)
            btn.connect("clicked", lambda _w, a=align: self.action_align(a))
            toolbar.pack_start(btn, False, False, 0)

        toolbar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)

        for label, tip, cb in (
            ("•", "Bullet List", lambda: self.action_block_style(BlockType.BULLET_LIST)),
            ("1.", "Numbered List", lambda: self.action_block_style(BlockType.NUMBERED_LIST)),
            ("←", "Decrease Indent", lambda: self.action_indent(-1)),
            ("→", "Increase Indent", lambda: self.action_indent(1)),
            ("Link", "Insert Link (Ctrl+K)", self.action_insert_link),
            ("Find", "Find (Ctrl+F)", self.action_show_find),
            ("PDF", "Export as PDF (Ctrl+Shift+E)", self.action_export_pdf),
        ):
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(tip)
            btn.connect("clicked", lambda _w, fn=cb: fn())
            toolbar.pack_start(btn, False, False, 0)

        return toolbar

    def _build_find_bar(self):
        Gtk = self.Gtk
        self.find_revealer = Gtk.Revealer()
        self.find_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.get_style_context().add_class("kali-writer-findbar")

        self.find_entry = Gtk.SearchEntry()
        self.find_entry.set_placeholder_text("Find in document…")
        self.find_entry.connect("search-changed", lambda _e: self._update_find_matches())
        self.find_entry.connect("activate", lambda _e: self._step_find(1))
        self.find_entry.connect("key-press-event", self._on_find_key_press)

        self.find_status = Gtk.Label(label="")
        prev_btn = Gtk.Button(label="Prev")
        prev_btn.connect("clicked", lambda _w: self._step_find(-1))
        next_btn = Gtk.Button(label="Next")
        next_btn.connect("clicked", lambda _w: self._step_find(1))
        close_btn = Gtk.Button(label="×")
        close_btn.set_tooltip_text("Close Find (Esc)")
        close_btn.connect("clicked", lambda _w: self.action_hide_find())

        bar.pack_start(self.find_entry, True, True, 0)
        bar.pack_start(self.find_status, False, False, 4)
        bar.pack_start(prev_btn, False, False, 0)
        bar.pack_start(next_btn, False, False, 0)
        bar.pack_start(close_btn, False, False, 0)

        self.find_revealer.add(bar)
        return self.find_revealer

    def _build_recovery_screen(self):
        Gtk = self.Gtk
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        shell.get_style_context().add_class("kali-writer-start-shell")
        shell.set_halign(Gtk.Align.CENTER)
        shell.set_size_request(760, -1)

        title = Gtk.Label(label="Document Recovery", xalign=0.0)
        title.get_style_context().add_class("kali-writer-start-title")
        subtitle = Gtk.Label(
            label="Recover unsaved documents from interrupted sessions, or discard snapshots you no longer need.",
            xalign=0.0,
        )
        subtitle.get_style_context().add_class("kali-writer-start-subtitle")
        shell.pack_start(title, False, False, 0)
        shell.pack_start(subtitle, False, False, 0)

        self._recovery_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        shell.pack_start(self._recovery_list_box, False, False, 8)

        nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        start_btn = Gtk.Button(label="Continue to Start Screen")
        start_btn.connect("clicked", lambda _w: self._show_start_view())
        nav_row.pack_start(start_btn, False, False, 0)
        shell.pack_start(nav_row, False, False, 8)

        scroller.add(shell)
        return scroller

    def _show_recovery_view(self) -> None:
        self._rebuild_recovery_list()
        self.stack.set_visible_child_name("recovery")

    def _rebuild_recovery_list(self) -> None:
        if self._recovery_list_box is None:
            return
        Gtk = self.Gtk
        for child in list(self._recovery_list_box.get_children()):
            self._recovery_list_box.remove(child)
        entries = self.controller.list_recoverable()
        if not entries:
            lbl = Gtk.Label(label="No pending recovery snapshots.", xalign=0.0)
            lbl.get_style_context().add_class("kali-writer-start-subtitle")
            self._recovery_list_box.pack_start(lbl, False, False, 4)
        else:
            for entry in entries:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                info.pack_start(Gtk.Label(label=entry.title, xalign=0.0), False, False, 0)
                orig = str(entry.original_path) if entry.original_path else "Untitled document"
                sub = Gtk.Label(label=orig, xalign=0.0)
                sub.get_style_context().add_class("kali-writer-start-subtitle")
                info.pack_start(sub, False, False, 0)

                rec_btn = Gtk.Button(label="Recover")
                rec_btn.get_style_context().add_class("suggested-action")
                rec_btn.connect("clicked", lambda _w, rid=entry.recovery_id: self._recover_entry(rid))
                disc_btn = Gtk.Button(label="Discard")
                disc_btn.connect("clicked", lambda _w, rid=entry.recovery_id: self._discard_entry(rid))

                row.pack_start(info, True, True, 0)
                row.pack_end(disc_btn, False, False, 0)
                row.pack_end(rec_btn, False, False, 0)
                self._recovery_list_box.pack_start(row, False, False, 4)
        self._recovery_list_box.show_all()

    def _recover_entry(self, recovery_id: str) -> None:
        outcome = self.controller.recover_snapshot(recovery_id)
        if outcome.ok:
            self._render_active_document()
            self._show_editor_view()
        elif outcome.error is not None:
            self._show_error(outcome.error)

    def _discard_entry(self, recovery_id: str) -> None:
        self.controller.discard_recovery(recovery_id)
        self._rebuild_recovery_list()

    def _start_autosave_timer(self) -> None:
        self._stop_autosave_timer()
        self._autosave_source_id = self.GLib.timeout_add_seconds(
            AUTOSAVE_INTERVAL_SEC,
            self._on_autosave_tick,
        )

    def _stop_autosave_timer(self) -> None:
        if self._autosave_source_id is not None:
            self.GLib.source_remove(self._autosave_source_id)
            self._autosave_source_id = None

    def _on_autosave_tick(self) -> bool:
        if self.controller.is_dirty:
            self.controller.save_recovery_snapshot()
        return True

    def _show_start_view(self) -> None:
        self._rebuild_start_recents()
        self.stack.set_visible_child_name("start")

    def _show_editor_view(self) -> None:
        self.stack.set_visible_child_name("editor")
        self.text_view.grab_focus()

    def _rebuild_start_recents(self) -> None:
        if self._start_recent_box is None:
            return
        for child in list(self._start_recent_box.get_children()):
            self._start_recent_box.remove(child)
        recents = self.controller.list_recent(limit=6, existing_only=True)
        if not recents:
            empty = self.Gtk.Label(
                label="No recent documents yet. Create a new document or open an existing file.",
                xalign=0.0,
            )
            empty.get_style_context().add_class("kali-writer-start-subtitle")
            self._start_recent_box.pack_start(empty, False, False, 4)
        else:
            for item in recents:
                btn = self.Gtk.Button()
                btn.set_relief(self.Gtk.ReliefStyle.NONE)
                row = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=12)
                row.pack_start(self.Gtk.Label(label=item.title, xalign=0.0), False, False, 0)
                path_lbl = self.Gtk.Label(label=str(item.path), xalign=1.0)
                path_lbl.get_style_context().add_class("kali-writer-start-subtitle")
                row.pack_end(path_lbl, True, True, 0)
                btn.add(row)
                btn.connect("clicked", lambda _w, p=item.path: self._open_specific_path(p))
                self._start_recent_box.pack_start(btn, False, False, 0)
        self._start_recent_box.show_all()

    def _rebuild_recent_menu(self) -> None:
        if self._recent_menu is None:
            return
        for child in list(self._recent_menu.get_children()):
            self._recent_menu.remove(child)
        recents = self.controller.list_recent(limit=8, existing_only=True)
        if not recents:
            empty = self.Gtk.MenuItem(label="(No recent documents)")
            empty.set_sensitive(False)
            self._recent_menu.append(empty)
        else:
            for item in recents:
                mi = self.Gtk.MenuItem(label=f"{item.title} — {item.path.name}")
                mi.connect("activate", lambda _w, p=item.path: self._open_specific_path(p))
                self._recent_menu.append(mi)
        self._recent_menu.show_all()

    def _render_active_document(self) -> None:
        self._cancel_debounce()
        self._suppress_change = True
        load_rich_document_into_buffer(
            self.controller.document,
            self.text_buffer,
            self.Gtk,
            self.Pango,
            self.GdkPixbuf,
        )
        self._suppress_change = False
        self._refresh_chrome()

    def _sync_buffer_to_document(self) -> WriterDocument:
        doc = extract_rich_document_from_buffer(
            self.text_buffer,
            title=self.controller.document.metadata.title,
        )
        doc.metadata = self.controller.document.metadata
        doc.page_setup = self.controller.document.page_setup
        return doc

    def _apply_page_canvas_metrics(self) -> None:
        if self._page_box is None:
            return
        w_pt, h_pt = self.controller.document.page_setup.dimensions_pt()
        scale = 1.24
        self._page_box.set_size_request(int(w_pt * scale), int(h_pt * scale))

    def _refresh_chrome(self) -> None:
        self._apply_page_canvas_metrics()
        self.window.set_title(self.controller.window_title())
        doc = self.controller.document
        marker = " • Unsaved" if self.controller.is_dirty else ""
        path_label = (
            str(self.controller.current_path) if self.controller.current_path else "Not saved yet"
        )
        self.status_label.set_text(
            f"State: {self.controller.state.value}{marker}   |   "
            f"Words: {doc.word_count()}   |   Characters: {doc.character_count()}   |   "
            f"{path_label}"
        )

    def _cancel_debounce(self) -> None:
        if self._debounce_source_id is not None:
            self.GLib.source_remove(self._debounce_source_id)
            self._debounce_source_id = None

    def _on_buffer_changed(self, _buf) -> None:
        if self._suppress_change:
            return
        if not self.controller.is_dirty:
            self.controller.state_machine.mark_dirty()
            self.window.set_title(self.controller.window_title())
        self._cancel_debounce()
        self._debounce_source_id = self.GLib.timeout_add(
            DEBOUNCE_EDIT_MS,
            self._commit_debounced_edit,
        )

    def _commit_debounced_edit(self) -> bool:
        self._debounce_source_id = None
        doc = self._sync_buffer_to_document()
        self.controller.mark_edited(doc, record_history=True, write_recovery=True)
        self._refresh_chrome()
        return False

    def _flush_pending_edits(self) -> WriterDocument:
        if self._debounce_source_id is not None:
            self._cancel_debounce()
            doc = self._sync_buffer_to_document()
            self.controller.mark_edited(doc, record_history=True, write_recovery=False)
            return doc
        return self._sync_buffer_to_document()

    def _record_immediate_edit(self) -> None:
        doc = self._sync_buffer_to_document()
        self.controller.mark_edited(doc, record_history=True, write_recovery=True)
        self._refresh_chrome()

    def _show_error(self, error: ActionableError) -> None:
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.ERROR,
            buttons=self.Gtk.ButtonsType.OK,
            text=error.headline,
        )
        dialog.format_secondary_text(f"{error.detail}\n\nNext step: {error.next_step}")
        dialog.run()
        dialog.destroy()

    def _confirm_lossy_warnings(self, warnings: list[AdapterWarning]) -> bool:
        if not warnings:
            return True
        bullets = "\n".join(f"• {w.message}" for w in warnings)
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.WARNING,
            buttons=self.Gtk.ButtonsType.NONE,
            text="Some formatting may not be preserved in this format",
        )
        dialog.format_secondary_text(f"{bullets}\n\nDo you want to continue saving in this format?")
        dialog.add_button("Cancel", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Save Anyway", self.Gtk.ResponseType.ACCEPT)
        response = dialog.run()
        dialog.destroy()
        return response == self.Gtk.ResponseType.ACCEPT

    def _confirm_unsaved_changes(self) -> bool:
        if not self.controller.needs_save_confirmation():
            return True
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.NONE,
            text="Save changes before closing?",
        )
        dialog.format_secondary_text(
            "Your document has unsaved edits. Save them now or discard them to continue."
        )
        dialog.add_button("Discard Changes", self.Gtk.ResponseType.REJECT)
        dialog.add_button("Cancel", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", self.Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(self.Gtk.ResponseType.ACCEPT)
        response = dialog.run()
        dialog.destroy()

        if response == self.Gtk.ResponseType.ACCEPT:
            return self.action_save()
        if response == self.Gtk.ResponseType.REJECT:
            self.controller.clear_active_recovery()
            return True
        return False

    def _check_startup_recovery(self) -> None:
        entries = self.controller.list_recoverable()
        if not entries:
            return
        latest: RecoveryEntry = entries[0]
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.INFO,
            buttons=self.Gtk.ButtonsType.NONE,
            text="Recover unsaved document?",
        )
        dialog.format_secondary_text(
            f"Kali UX Writer found an unsaved recovery snapshot for '{latest.title}' "
            "from an interrupted session."
        )
        dialog.add_button("Discard", self.Gtk.ResponseType.REJECT)
        dialog.add_button("Recover Document", self.Gtk.ResponseType.ACCEPT)
        response = dialog.run()
        dialog.destroy()
        if response == self.Gtk.ResponseType.ACCEPT:
            outcome = self.controller.recover_snapshot(latest.recovery_id)
            if outcome.ok:
                self._render_active_document()
            elif outcome.error is not None:
                self._show_error(outcome.error)
        else:
            self.controller.discard_recovery(latest.recovery_id)

    def _build_file_filters(self, dialog) -> None:
        Gtk = self.Gtk
        supported = Gtk.FileFilter()
        supported.set_name("Supported Documents (*.docx, *.odt, *.html, *.rtf, *.md, *.txt)")
        for fmt in self.controller.registry.list_formats():
            for ext in fmt.extensions:
                supported.add_pattern(f"*{ext}")
        dialog.add_filter(supported)

        for fmt in self.controller.registry.list_formats():
            f = Gtk.FileFilter()
            patterns = ", ".join(f"*{ext}" for ext in fmt.extensions)
            f.set_name(f"{fmt.display_name} ({patterns})")
            for ext in fmt.extensions:
                f.add_pattern(f"*{ext}")
            dialog.add_filter(f)

    def action_new(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self.controller.new_document()
        self._render_active_document()
        self._show_editor_view()
        return True

    def action_new_from_template(self, template_key: str) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        outcome = self.controller.new_from_template(template_key)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            return False
        self._render_active_document()
        self._show_editor_view()
        return True

    def _open_specific_path(self, path: Path) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        outcome = self.controller.open_document(path)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            return False
        self._render_active_document()
        self._rebuild_recent_menu()
        self._show_editor_view()
        return True

    def action_open(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Open Document",
            parent=self.window,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        self._build_file_filters(dialog)
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return False
        return self._open_specific_path(Path(filename))

    def action_save(self) -> bool:
        doc = self._flush_pending_edits()
        if self.controller.current_path is None:
            return self.action_save_as()
        warnings = self.controller.check_save_warnings(doc)
        if not self._confirm_lossy_warnings(warnings):
            return False
        outcome = self.controller.save_document(doc)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            self._refresh_chrome()
            return False
        self._refresh_chrome()
        self._rebuild_recent_menu()
        if outcome.path is not None:
            self._show_banner(f"Saved '{outcome.path.name}'.")
        return True

    def action_save_as(self) -> bool:
        doc = self._flush_pending_edits()
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Save Document As",
            parent=self.window,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_SAVE,
            Gtk.ResponseType.OK,
        )
        self._build_file_filters(dialog)
        suggested = (
            self.controller.current_path.name
            if self.controller.current_path is not None
            else f"{doc.metadata.title or 'Untitled Document'}.odt"
        )
        dialog.set_current_name(suggested)
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return False

        target = Path(filename)
        if not target.suffix:
            target = target.with_suffix(".odt")

        warnings = self.controller.check_save_warnings(doc, target)
        if not self._confirm_lossy_warnings(warnings):
            return False

        outcome = self.controller.save_document(doc, path=target)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            self._refresh_chrome()
            return False
        self._refresh_chrome()
        self._rebuild_recent_menu()
        if outcome.path is not None:
            self._show_banner(f"Saved '{outcome.path.name}'.")
        return True

    def action_export_pdf(self) -> bool:
        doc = self._flush_pending_edits()
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Export as PDF",
            parent=self.window,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_SAVE,
            Gtk.ResponseType.OK,
        )
        pdf_filter = Gtk.FileFilter()
        pdf_filter.set_name("PDF Document (*.pdf)")
        pdf_filter.add_pattern("*.pdf")
        dialog.add_filter(pdf_filter)
        dialog.set_current_name(f"{doc.metadata.title or 'Untitled Document'}.pdf")
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return False
        target = Path(filename)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        try:
            export_document_to_pdf(doc, target)
        except AdapterError as exc:
            self._show_error(format_actionable_error(exc, action="export", path=target))
            return False
        return True

    def action_print(self) -> bool:
        doc = self._flush_pending_edits()
        try:
            return run_print_dialog(doc, self.window)
        except AdapterError as exc:
            self._show_error(format_actionable_error(exc, action="print"))
            return False

    def action_print_preview(self) -> bool:
        doc = self._flush_pending_edits()
        try:
            return run_print_preview(doc, self.window)
        except AdapterError as exc:
            self._show_error(format_actionable_error(exc, action="preview"))
            return False

    def action_open_in_advanced_editor(self) -> bool:
        """Hand off the current saved document to LibreOffice Writer when installed."""
        if self.controller.current_path is None or self.controller.is_dirty:
            if not self.action_save():
                return False
        if self.controller.current_path is None:
            return False
        ok, message = open_in_advanced_editor(self.controller.current_path)
        if not ok:
            dialog = self.Gtk.MessageDialog(
                transient_for=self.window,
                flags=0,
                message_type=self.Gtk.MessageType.INFO,
                buttons=self.Gtk.ButtonsType.OK,
                text="Advanced editor unavailable",
            )
            dialog.format_secondary_text(message)
            dialog.run()
            dialog.destroy()
            return False
        return True

    def action_page_setup(self) -> None:
        Gtk = self.Gtk
        ps = self.controller.document.page_setup
        dialog = Gtk.Dialog(title="Page Setup", transient_for=self.window, flags=0)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK
        )
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(12)

        paper_combo = Gtk.ComboBoxText()
        for name in PAPER_SIZES_PT:
            paper_combo.append(name, name)
        paper_combo.set_active_id(ps.paper_size)

        orient_combo = Gtk.ComboBoxText()
        orient_combo.append("portrait", "Portrait")
        orient_combo.append("landscape", "Landscape")
        orient_combo.set_active_id(ps.orientation)

        margin_spin = Gtk.SpinButton.new_with_range(18, 144, 4)
        margin_spin.set_value(ps.margin_left_pt)

        header_entry = Gtk.Entry()
        header_entry.set_text(ps.header_text)
        footer_entry = Gtk.Entry()
        footer_entry.set_text(ps.footer_text)
        page_num_check = Gtk.CheckButton(label="Show page numbers in footer")
        page_num_check.set_active(ps.show_page_numbers)

        for lbl, widget in (
            ("Paper size:", paper_combo),
            ("Orientation:", orient_combo),
            ("Margins (pt):", margin_spin),
            ("Header text:", header_entry),
            ("Footer text:", footer_entry),
        ):
            area.pack_start(Gtk.Label(label=lbl, xalign=0.0), False, False, 0)
            area.pack_start(widget, False, False, 0)
        area.pack_start(page_num_check, False, False, 4)
        dialog.show_all()

        if dialog.run() == Gtk.ResponseType.OK:
            ps.paper_size = paper_combo.get_active_id() or "A4"
            ps.orientation = orient_combo.get_active_id() or "portrait"
            m = float(margin_spin.get_value())
            ps.margin_top_pt = ps.margin_bottom_pt = ps.margin_left_pt = ps.margin_right_pt = m
            ps.header_text = header_entry.get_text().strip()
            ps.footer_text = footer_entry.get_text().strip()
            ps.show_page_numbers = page_num_check.get_active()
            self._record_immediate_edit()
        dialog.destroy()

    def action_document_properties(self) -> None:
        Gtk = self.Gtk
        meta = self.controller.document.metadata
        dialog = Gtk.Dialog(title="Document Properties", transient_for=self.window, flags=0)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK
        )
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(12)

        title_e = Gtk.Entry()
        title_e.set_text(meta.title)
        author_e = Gtk.Entry()
        author_e.set_text(meta.author)
        subject_e = Gtk.Entry()
        subject_e.set_text(meta.subject)
        lang_e = Gtk.Entry()
        lang_e.set_text(meta.language)

        for lbl, w in (
            ("Title:", title_e),
            ("Author:", author_e),
            ("Subject:", subject_e),
            ("Language:", lang_e),
        ):
            area.pack_start(Gtk.Label(label=lbl, xalign=0.0), False, False, 0)
            area.pack_start(w, False, False, 0)
        dialog.show_all()

        if dialog.run() == Gtk.ResponseType.OK:
            meta.title = title_e.get_text().strip() or "Untitled Document"
            meta.author = author_e.get_text().strip()
            meta.subject = subject_e.get_text().strip()
            meta.language = lang_e.get_text().strip() or "en-US"
            self.spellcheck.set_language(meta.language)
            self._record_immediate_edit()
        dialog.destroy()

    def action_insert_table(self) -> None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Insert Table", transient_for=self.window, flags=0)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK
        )
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(12)
        rows_spin = Gtk.SpinButton.new_with_range(1, 20, 1)
        rows_spin.set_value(3)
        cols_spin = Gtk.SpinButton.new_with_range(1, 10, 1)
        cols_spin.set_value(3)
        area.pack_start(Gtk.Label(label="Rows:", xalign=0.0), False, False, 0)
        area.pack_start(rows_spin, False, False, 0)
        area.pack_start(Gtk.Label(label="Columns:", xalign=0.0), False, False, 0)
        area.pack_start(cols_spin, False, False, 0)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            insert_table(self.text_buffer, int(rows_spin.get_value()), int(cols_spin.get_value()))
            self._record_immediate_edit()
        dialog.destroy()

    def action_insert_image(self) -> None:
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Insert Image",
            parent=self.window,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )
        img_filter = Gtk.FileFilter()
        img_filter.set_name("Images (*.png, *.jpg, *.jpeg, *.webp, *.svg)")
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.svg"):
            img_filter.add_pattern(pat)
        dialog.add_filter(img_filter)
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return
        try:
            pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(filename, 480, 320, True)
            ins = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
            self.text_buffer.insert_pixbuf(ins, pixbuf)
            self._record_immediate_edit()
        except Exception as exc:
            self._show_error(format_actionable_error(exc, action="insert image", path=Path(filename)))

    def action_spell_check(self) -> None:
        st = self.spellcheck.status()
        if not st.available:
            dialog = self.Gtk.MessageDialog(
                transient_for=self.window,
                flags=0,
                message_type=self.Gtk.MessageType.INFO,
                buttons=self.Gtk.ButtonsType.OK,
                text="Spell checking is not available",
            )
            dialog.format_secondary_text(st.message)
            dialog.run()
            dialog.destroy()
            return
        doc = self._flush_pending_edits()
        issues = self.spellcheck.check_text(doc.plain_text())
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.INFO,
            buttons=self.Gtk.ButtonsType.OK,
            text=f"Spell Check ({st.language})",
        )
        if not issues:
            dialog.format_secondary_text("No spelling issues found.")
        else:
            lines = [
                f"• '{iss.word}' (line {iss.line + 1}): "
                + (", ".join(iss.suggestions) if iss.suggestions else "no suggestions")
                for iss in issues[:12]
            ]
            dialog.format_secondary_text("\n".join(lines))
        dialog.run()
        dialog.destroy()

    def action_close(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self.controller.new_document()
        self._render_active_document()
        self._show_start_view()
        return True

    def action_quit(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self._cancel_debounce()
        self._stop_autosave_timer()
        self._save_geometry()
        self.window.destroy()
        self.Gtk.main_quit()
        return True

    def _on_delete_event(self, _widget, _event) -> bool:
        if not self._confirm_unsaved_changes():
            return True
        self._cancel_debounce()
        self._stop_autosave_timer()
        self._save_geometry()
        self.Gtk.main_quit()
        return False

    def action_undo(self) -> None:
        self._cancel_debounce()
        prev = self.controller.undo()
        if prev is not None:
            self._render_active_document()

    def action_redo(self) -> None:
        self._cancel_debounce()
        nxt = self.controller.redo()
        if nxt is not None:
            self._render_active_document()

    def _action_cut(self) -> None:
        self.text_buffer.cut_clipboard(
            self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD), True
        )

    def _action_copy(self) -> None:
        self.text_buffer.copy_clipboard(self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD))

    def _action_paste(self) -> None:
        self.text_buffer.paste_clipboard(
            self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD), None, True
        )

    def toggle_tag(self, tag_name: str) -> None:
        bounds = self.text_buffer.get_selection_bounds()
        if not bounds:
            return
        start, end = bounds
        tag = self.text_buffer.get_tag_table().lookup(tag_name)
        if tag is None:
            return
        if start.has_tag(tag):
            self.text_buffer.remove_tag(tag, start, end)
        else:
            self.text_buffer.apply_tag(tag, start, end)
        self._record_immediate_edit()

    def action_block_style(self, block_type: BlockType) -> None:
        apply_block_style(self.text_buffer, block_type, self.Gtk, self.Pango)
        self._record_immediate_edit()

    def action_align(self, alignment: TextAlignment) -> None:
        apply_alignment(self.text_buffer, alignment, self.Gtk, self.Pango)
        self._record_immediate_edit()

    def action_indent(self, delta: int) -> None:
        adjust_indent(self.text_buffer, delta, self.Gtk, self.Pango)
        self._record_immediate_edit()

    def action_font_size(self, size_pt: int) -> None:
        if apply_font_size(self.text_buffer, size_pt, self.Gtk, self.Pango):
            self._record_immediate_edit()

    def _on_color_selected(self, button) -> None:
        rgba = button.get_rgba()
        hex_color = f"#{int(rgba.red * 255):02x}{int(rgba.green * 255):02x}{int(rgba.blue * 255):02x}"
        if apply_text_color(self.text_buffer, hex_color, self.Gtk, self.Pango):
            self._record_immediate_edit()

    def action_insert_link(self) -> None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(
            title="Insert Link",
            transient_for=self.window,
            flags=0,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK,
            Gtk.ResponseType.OK,
        )
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(12)

        label_entry = Gtk.Entry()
        label_entry.set_placeholder_text("Link text")
        bounds = self.text_buffer.get_selection_bounds()
        if bounds:
            label_entry.set_text(self.text_buffer.get_text(bounds[0], bounds[1], False))
        url_entry = Gtk.Entry()
        url_entry.set_placeholder_text("https://example.org")

        content.pack_start(Gtk.Label(label="Text:", xalign=0.0), False, False, 0)
        content.pack_start(label_entry, False, False, 0)
        content.pack_start(Gtk.Label(label="URL (http://, https://, mailto:):", xalign=0.0), False, False, 0)
        content.pack_start(url_entry, False, False, 0)
        dialog.show_all()

        response = dialog.run()
        label_val = label_entry.get_text()
        url_val = url_entry.get_text()
        dialog.destroy()

        if response == Gtk.ResponseType.OK and url_val.strip():
            if insert_hyperlink(self.text_buffer, label_val, url_val, self.Gtk, self.Pango):
                self._record_immediate_edit()

    def action_insert_page_break(self) -> None:
        insert_page_break(self.text_buffer)
        self._record_immediate_edit()

    def action_show_find(self) -> None:
        self._show_editor_view()
        self.find_revealer.set_reveal_child(True)
        self.find_entry.grab_focus()
        self._update_find_matches()

    def action_hide_find(self) -> None:
        self.find_revealer.set_reveal_child(False)
        self.text_view.grab_focus()

    def _on_find_key_press(self, _widget, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.action_hide_find()
            return True
        return False

    def _update_find_matches(self) -> None:
        query = self.find_entry.get_text()
        self._find_matches = find_matches(self.text_buffer, query)
        if not query:
            self._find_index = -1
            self.find_status.set_text("")
        elif not self._find_matches:
            self._find_index = -1
            self.find_status.set_text("No matches")
        else:
            self._find_index = 0
            self._select_find_match(0)

    def _step_find(self, delta: int) -> None:
        if not self._find_matches:
            self._update_find_matches()
            return
        self._find_index = (self._find_index + delta) % len(self._find_matches)
        self._select_find_match(self._find_index)

    def _select_find_match(self, idx: int) -> None:
        start_off, end_off = self._find_matches[idx]
        s_it = self.text_buffer.get_iter_at_offset(start_off)
        e_it = self.text_buffer.get_iter_at_offset(end_off)
        self.text_buffer.select_range(s_it, e_it)
        self.text_view.scroll_to_iter(s_it, 0.15, False, 0.0, 0.0)
        self.find_status.set_text(f"{idx + 1} of {len(self._find_matches)}")

    def show(self) -> None:
        self.window.show_all()


def run_writer_window(paths: list[str] | None = None, *, check_only: bool = False) -> int:
    """Launch the Phase 3 Kali UX Writer MVP window (or run --check)."""
    if check_only:
        payload = check_writer_environment()
        st = SpellCheckService().status()
        adv = discover_advanced_editor()
        payload["phase"] = "phase-8-rc"
        payload["templates"] = [tpl.key for tpl in BUILT_IN_TEMPLATES]
        payload["pdf_export"] = True
        payload["spellcheck_available"] = st.available
        payload["spellcheck_backend"] = st.backend
        payload["advanced_editor"] = adv.display_name if adv is not None else None
        print(json.dumps(payload, indent=2))
        return 0

    _, _, _, Gtk, _ = _load_gtk3_app()
    initial = Path(paths[0]).expanduser() if paths else None
    app = WriterWindow(initial_path=initial)
    app.show()
    Gtk.main()
    return 0
