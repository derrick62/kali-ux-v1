"""Phase 2 GTK3 application shell and safe document lifecycle for Kali UX Writer."""

from __future__ import annotations

import json
from pathlib import Path

from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.features.writer.adapters import AdapterWarning, FormatRegistry
from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
)
from kali_ux.features.writer.recent import RecentDocumentsStore
from kali_ux.features.writer.recovery import RecoveryEntry, RecoveryManager
from kali_ux.features.writer.session import ActionableError, WriterSessionController
from kali_ux.features.writer.spike_view import (
    WRITER_SPIKE_CSS,
    check_writer_environment,
    configure_writer_tags,
    load_document_into_buffer,
)

DEBOUNCE_EDIT_MS = 600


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


def extract_document_from_buffer_fast(
    text_buffer,
    title: str = "Untitled Document",
) -> WriterDocument:
    """Fast Gtk.TextBuffer -> WriterDocument extraction using forward_to_tag_toggle()."""
    blocks: list[DocumentBlock] = []
    line_count = text_buffer.get_line_count()

    for line_idx in range(line_count):
        line_start = text_buffer.get_iter_at_line(line_idx)
        line_end = line_start.copy()
        if not line_end.ends_line():
            line_end.forward_to_line_end()

        line_text = text_buffer.get_text(line_start, line_end, False)
        start_tags = {
            tag.get_property("name")
            for tag in line_start.get_tags()
            if tag.get_property("name")
        }

        if line_text == "──────── Page Break ────────":
            blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
            continue

        if "heading_1" in start_tags:
            blocks.append(DocumentBlock(BlockType.HEADING_1, [TextRun(line_text)]))
            continue
        if "heading_2" in start_tags:
            blocks.append(DocumentBlock(BlockType.HEADING_2, [TextRun(line_text)]))
            continue
        if "heading_3" in start_tags:
            blocks.append(DocumentBlock(BlockType.HEADING_3, [TextRun(line_text)]))
            continue

        block_type = BlockType.PARAGRAPH
        iter_pos = line_start.copy()
        if line_text.startswith("• "):
            block_type = BlockType.BULLET_LIST
            iter_pos.forward_chars(2)

        runs: list[TextRun] = []
        if iter_pos.compare(line_end) >= 0:
            runs.append(TextRun(""))
        else:
            while iter_pos.compare(line_end) < 0:
                next_pos = iter_pos.copy()
                if not next_pos.forward_to_tag_toggle(None) or next_pos.compare(line_end) > 0:
                    next_pos = line_end.copy()
                if next_pos.compare(iter_pos) <= 0:
                    break
                segment = text_buffer.get_text(iter_pos, next_pos, False)
                seg_tags = {
                    t.get_property("name")
                    for t in iter_pos.get_tags()
                    if t.get_property("name")
                }
                style = TextStyle(
                    bold="bold" in seg_tags,
                    italic="italic" in seg_tags,
                    underline="underline" in seg_tags,
                )
                if runs and runs[-1].style == style:
                    runs[-1].text += segment
                else:
                    runs.append(TextRun(segment, style))
                iter_pos = next_pos

        blocks.append(
            DocumentBlock(
                block_type=block_type,
                runs=runs or [TextRun("")],
                alignment=TextAlignment.LEFT,
            )
        )

    doc = WriterDocument(blocks=blocks or [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])])
    doc.metadata.title = title
    return doc


class WriterWindow:
    """Phase 2 GTK3 application window with safe document lifecycle."""

    def __init__(
        self,
        *,
        controller: WriterSessionController | None = None,
        initial_path: Path | None = None,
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
        self._recent_menu = None

        self._apply_css()
        self._build_window()
        self._render_active_document()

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
        else:
            self._check_startup_recovery()

    def _apply_css(self) -> None:
        provider = self.Gtk.CssProvider()
        css = build_css(DesignTokens()) + "\n" + WRITER_SPIKE_CSS
        provider.load_from_data(css.encode("utf-8"))
        screen = self.Gdk.Screen.get_default()
        if screen is not None:
            self.Gtk.StyleContext.add_provider_for_screen(
                screen, provider, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_window(self) -> None:
        Gtk = self.Gtk
        self.window = Gtk.Window(title=self.controller.window_title())
        self.window.set_default_size(980, 740)
        self.window.connect("delete-event", self._on_delete_event)

        self.accel_group = Gtk.AccelGroup()
        self.window.add_accel_group(self.accel_group)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.window.add(root)

        root.pack_start(self._build_menubar(), False, False, 0)
        root.pack_start(self._build_toolbar(), False, False, 0)

        self.text_view = Gtk.TextView()
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.set_pixels_above_lines(2)
        self.text_view.set_pixels_below_lines(4)
        self.text_view.get_style_context().add_class("kali-writer-textview")
        self.text_buffer = self.text_view.get_buffer()
        configure_writer_tags(self.text_buffer, self.Pango)
        self.text_buffer.connect("changed", self._on_buffer_changed)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.get_style_context().add_class("kali-writer-viewport")
        root.pack_start(scroller, True, True, 0)

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        outer.set_margin_top(24)
        outer.set_margin_bottom(24)
        outer.set_halign(Gtk.Align.CENTER)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.set_size_request(720, 880)
        page.get_style_context().add_class("kali-writer-page")
        page.pack_start(self.text_view, True, True, 0)
        outer.pack_start(page, False, False, 0)
        scroller.add(outer)

        self.status_label = Gtk.Label(xalign=0.0)
        self.status_label.get_style_context().add_class("kali-writer-statusbar")
        root.pack_start(self.status_label, False, False, 0)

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

        # File menu
        file_item = Gtk.MenuItem.new_with_mnemonic("_File")
        file_menu = Gtk.Menu()
        file_item.set_submenu(file_menu)
        self._add_menu_item(file_menu, "_New", self.action_new, "<Primary>n")
        self._add_menu_item(file_menu, "_Open…", self.action_open, "<Primary>o")

        recent_item = Gtk.MenuItem.new_with_mnemonic("Open _Recent")
        self._recent_menu = Gtk.Menu()
        recent_item.set_submenu(self._recent_menu)
        file_menu.append(recent_item)
        self._rebuild_recent_menu()

        file_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(file_menu, "_Save", self.action_save, "<Primary>s")
        self._add_menu_item(file_menu, "Save _As…", self.action_save_as, "<Primary><Shift>s")
        file_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(file_menu, "_Close Document", self.action_close, "<Primary>w")
        self._add_menu_item(file_menu, "_Quit", self.action_quit, "<Primary>q")
        bar.append(file_item)

        # Edit menu
        edit_item = Gtk.MenuItem.new_with_mnemonic("_Edit")
        edit_menu = Gtk.Menu()
        edit_item.set_submenu(edit_menu)
        self._add_menu_item(edit_menu, "_Undo", self.action_undo, "<Primary>z")
        self._add_menu_item(edit_menu, "_Redo", self.action_redo, "<Primary>y")
        edit_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(edit_menu, "Cu_t", self._action_cut, "<Primary>x")
        self._add_menu_item(edit_menu, "_Copy", self._action_copy, "<Primary>c")
        self._add_menu_item(edit_menu, "_Paste", self._action_paste, "<Primary>v")
        bar.append(edit_item)

        # Format menu
        fmt_item = Gtk.MenuItem.new_with_mnemonic("F_ormat")
        fmt_menu = Gtk.Menu()
        fmt_item.set_submenu(fmt_menu)
        self._add_menu_item(fmt_menu, "_Bold", lambda: self.toggle_tag("bold"), "<Primary>b")
        self._add_menu_item(fmt_menu, "_Italic", lambda: self.toggle_tag("italic"), "<Primary>i")
        self._add_menu_item(
            fmt_menu, "_Underline", lambda: self.toggle_tag("underline"), "<Primary>u"
        )
        fmt_menu.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(fmt_menu, "Heading _1", lambda: self.toggle_tag("heading_1"))
        self._add_menu_item(fmt_menu, "Heading _2", lambda: self.toggle_tag("heading_2"))
        self._add_menu_item(fmt_menu, "Heading _3", lambda: self.toggle_tag("heading_3"))
        bar.append(fmt_item)

        return bar

    def _build_toolbar(self):
        Gtk = self.Gtk
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.get_style_context().add_class("kali-writer-toolbar")

        for label, tip, cb in (
            ("New", "New document (Ctrl+N)", self.action_new),
            ("Open", "Open document (Ctrl+O)", self.action_open),
            ("Save", "Save document (Ctrl+S)", self.action_save),
        ):
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(tip)
            btn.connect("clicked", lambda _w, fn=cb: fn())
            toolbar.pack_start(btn, False, False, 0)

        toolbar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        for label, tip, cb in (
            ("Undo", "Undo (Ctrl+Z)", self.action_undo),
            ("Redo", "Redo (Ctrl+Y)", self.action_redo),
        ):
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(tip)
            btn.connect("clicked", lambda _w, fn=cb: fn())
            toolbar.pack_start(btn, False, False, 0)

        toolbar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        for label, tag_name in (
            ("B", "bold"),
            ("I", "italic"),
            ("U", "underline"),
            ("H1", "heading_1"),
            ("H2", "heading_2"),
        ):
            btn = Gtk.Button(label=label)
            btn.connect("clicked", lambda _w, tn=tag_name: self.toggle_tag(tn))
            toolbar.pack_start(btn, False, False, 0)

        return toolbar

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
        load_document_into_buffer(
            self.controller.document,
            self.text_buffer,
            self.Gtk,
            self.Pango,
            self.GdkPixbuf,
        )
        self._suppress_change = False
        self._refresh_chrome()

    def _sync_buffer_to_document(self) -> WriterDocument:
        doc = extract_document_from_buffer_fast(
            self.text_buffer,
            title=self.controller.document.metadata.title,
        )
        return doc

    def _refresh_chrome(self) -> None:
        self.window.set_title(self.controller.window_title())
        doc = self.controller.document
        marker = " • Unsaved" if self.controller.is_dirty else ""
        path_label = str(self.controller.current_path) if self.controller.current_path else "Not saved yet"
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
        dialog.format_secondary_text(
            f"{bullets}\n\nDo you want to continue saving in this format?"
        )
        dialog.add_button("Cancel", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Save Anyway", self.Gtk.ResponseType.ACCEPT)
        response = dialog.run()
        dialog.destroy()
        return response == self.Gtk.ResponseType.ACCEPT

    def _confirm_unsaved_changes(self) -> bool:
        """Return True if it is safe to proceed (saved or discarded); False if cancelled."""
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
        supported.set_name("Supported Documents (*.odt, *.html, *.md, *.txt)")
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
        outcome = self.controller.open_document(Path(filename))
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            return False
        self._render_active_document()
        self._rebuild_recent_menu()
        return True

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
        return True

    def action_close(self) -> bool:
        return self.action_new()

    def action_quit(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self._cancel_debounce()
        self.window.destroy()
        self.Gtk.main_quit()
        return True

    def _on_delete_event(self, _widget, _event) -> bool:
        if not self._confirm_unsaved_changes():
            return True
        self._cancel_debounce()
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
        doc = self._sync_buffer_to_document()
        self.controller.mark_edited(doc, record_history=True, write_recovery=True)
        self._refresh_chrome()

    def show(self) -> None:
        self.window.show_all()


def run_writer_window(paths: list[str] | None = None, *, check_only: bool = False) -> int:
    """Launch the Phase 2 Kali UX Writer application shell (or run --check)."""
    if check_only:
        payload = check_writer_environment()
        payload["phase"] = "phase-2-shell"
        print(json.dumps(payload, indent=2))
        return 0

    _, _, _, Gtk, _ = _load_gtk3_app()
    initial = Path(paths[0]).expanduser() if paths else None
    app = WriterWindow(initial_path=initial)
    app.show()
    Gtk.main()
    return 0
