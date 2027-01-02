"""Phase 1 GTK3 technical spike for Kali UX Writer.

Proves rich text (headings, bold, italic, underline, lists, alignment),
selection, deterministic undo/redo, embedded GdkPixbuf images, and a
page-like centered canvas using only standard Kali GTK3 libraries.
"""

from __future__ import annotations

from pathlib import Path

from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.features.writer.adapters import AdapterError, FormatRegistry
from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    TextAlignment,
    TextRun,
    TextStyle,
    UndoRedoStack,
    WriterDocument,
)
from kali_ux.features.writer.state import DocumentState, DocumentStateMachine

WRITER_SPIKE_CSS = """
.kali-writer-viewport {
    background-color: @theme_bg_color;
}
.kali-writer-toolbar {
    padding: 6px 10px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.14);
}
.kali-writer-page {
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_fg_color, 0.18);
    border-radius: 6px;
    padding: 36px 48px;
}
.kali-writer-textview,
.kali-writer-textview text {
    background-color: @theme_base_color;
    color: @theme_text_color;
    font-size: 11.5pt;
}
.kali-writer-statusbar {
    padding: 4px 12px;
    border-top: 1px solid alpha(@theme_fg_color, 0.12);
    font-size: 9.5pt;
}
"""


def _load_writer_gtk3():
    """Load GTK3/Pango/GdkPixbuf with explicit version pinning."""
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
        from gi.repository import Gdk, GdkPixbuf, Gtk, Pango
    except (ValueError, gi.RepositoryError) as exc:
        raise RuntimeError(
            "Kali UX Writer needs GTK3, Pango, and GdkPixbuf (gir1.2-gtk-3.0)."
        ) from exc
    return Gdk, GdkPixbuf, Gtk, Pango


def check_writer_environment() -> dict[str, object]:
    """Verify GTK3/Pango/GdkPixbuf and format adapter readiness without opening a window."""
    registry = FormatRegistry()
    gtk_ok = True
    gtk_error: str | None = None
    gtk_version: str | None = None
    try:
        _, _, Gtk, _ = _load_writer_gtk3()
        gtk_version = f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}"
    except RuntimeError as exc:
        gtk_ok = False
        gtk_error = str(exc)

    return {
        "feature": "writer",
        "phase": "phase-1-spike",
        "gtk3_available": gtk_ok,
        "gtk3_version": gtk_version,
        "gtk3_error": gtk_error,
        "formats": [fmt.key for fmt in registry.list_formats()],
    }


def configure_writer_tags(text_buffer, Pango) -> None:
    """Register standard formatting and heading tags on a Gtk.TextBuffer."""
    table = text_buffer.get_tag_table()
    if table.lookup("bold") is not None:
        return
    text_buffer.create_tag("bold", weight=Pango.Weight.BOLD)
    text_buffer.create_tag("italic", style=Pango.Style.ITALIC)
    text_buffer.create_tag("underline", underline=Pango.Underline.SINGLE)
    text_buffer.create_tag(
        "heading_1",
        weight=Pango.Weight.BOLD,
        scale=1.75,
        pixels_above_lines=14,
        pixels_below_lines=6,
    )
    text_buffer.create_tag(
        "heading_2",
        weight=Pango.Weight.BOLD,
        scale=1.4,
        pixels_above_lines=12,
        pixels_below_lines=4,
    )
    text_buffer.create_tag(
        "heading_3",
        weight=Pango.Weight.SEMIBOLD,
        scale=1.18,
        pixels_above_lines=8,
        pixels_below_lines=2,
    )
    text_buffer.create_tag("list_item", left_margin=24, indent=-12)


def load_document_into_buffer(document: WriterDocument, text_buffer, Gtk, Pango, GdkPixbuf) -> None:
    """Render a WriterDocument into a Gtk.TextBuffer with tags and optional images."""
    configure_writer_tags(text_buffer, Pango)
    text_buffer.set_text("")
    end_iter = text_buffer.get_end_iter()

    numbered_idx = 1
    for idx, block in enumerate(document.blocks):
        if idx > 0:
            text_buffer.insert(end_iter, "\n")
            end_iter = text_buffer.get_end_iter()

        if block.block_type != BlockType.NUMBERED_LIST:
            numbered_idx = 1

        line_start_offset = end_iter.get_offset()
        if block.block_type == BlockType.PAGE_BREAK:
            text_buffer.insert(end_iter, "──────── Page Break ────────")
            end_iter = text_buffer.get_end_iter()
            continue

        if block.block_type == BlockType.IMAGE and block.image_path:
            img_path = Path(block.image_path)
            if img_path.is_file():
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(img_path), 480, 320, True)
                    text_buffer.insert_pixbuf(end_iter, pixbuf)
                    end_iter = text_buffer.get_end_iter()
                    continue
                except Exception:
                    pass
            text_buffer.insert(end_iter, f"[Image: {block.image_alt or block.image_path}]")
            end_iter = text_buffer.get_end_iter()
            continue

        if block.block_type == BlockType.BULLET_LIST:
            text_buffer.insert(end_iter, "• ")
            end_iter = text_buffer.get_end_iter()
        elif block.block_type == BlockType.NUMBERED_LIST:
            text_buffer.insert(end_iter, f"{numbered_idx}. ")
            numbered_idx += 1
            end_iter = text_buffer.get_end_iter()

        for run in block.runs:
            run_start_offset = end_iter.get_offset()
            text_buffer.insert(end_iter, run.text)
            end_iter = text_buffer.get_end_iter()
            run_start = text_buffer.get_iter_at_offset(run_start_offset)
            if run.style.bold:
                text_buffer.apply_tag_by_name("bold", run_start, end_iter)
            if run.style.italic:
                text_buffer.apply_tag_by_name("italic", run_start, end_iter)
            if run.style.underline:
                text_buffer.apply_tag_by_name("underline", run_start, end_iter)

        line_start = text_buffer.get_iter_at_offset(line_start_offset)
        if block.block_type in {BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3}:
            text_buffer.apply_tag_by_name(block.block_type.value, line_start, end_iter)
        elif block.block_type in {BlockType.BULLET_LIST, BlockType.NUMBERED_LIST}:
            text_buffer.apply_tag_by_name("list_item", line_start, end_iter)


def extract_document_from_buffer(text_buffer, title: str = "Untitled Document") -> WriterDocument:
    """Extract a WriterDocument snapshot from a Gtk.TextBuffer."""
    start, end = text_buffer.get_bounds()
    raw = text_buffer.get_text(start, end, False)
    lines = raw.split("\n")
    blocks: list[DocumentBlock] = []
    offset = 0

    for line in lines:
        line_start = text_buffer.get_iter_at_offset(offset)
        tag_names = {tag.get_property("name") for tag in line_start.get_tags() if tag.get_property("name")}

        if line == "──────── Page Break ────────":
            blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
        elif "heading_1" in tag_names:
            blocks.append(DocumentBlock(BlockType.HEADING_1, [TextRun(line)]))
        elif "heading_2" in tag_names:
            blocks.append(DocumentBlock(BlockType.HEADING_2, [TextRun(line)]))
        elif "heading_3" in tag_names:
            blocks.append(DocumentBlock(BlockType.HEADING_3, [TextRun(line)]))
        elif line.startswith("• "):
            blocks.append(DocumentBlock(BlockType.BULLET_LIST, [TextRun(line[2:])]))
        else:
            runs: list[TextRun] = []
            if not line:
                runs.append(TextRun(""))
            else:
                cur_text: list[str] = []
                cur_style: TextStyle | None = None
                for i, ch in enumerate(line):
                    it = text_buffer.get_iter_at_offset(offset + i)
                    ch_tags = {
                        t.get_property("name") for t in it.get_tags() if t.get_property("name")
                    }
                    style = TextStyle(
                        bold="bold" in ch_tags,
                        italic="italic" in ch_tags,
                        underline="underline" in ch_tags,
                    )
                    if cur_style is None:
                        cur_style = style
                        cur_text = [ch]
                    elif style == cur_style:
                        cur_text.append(ch)
                    else:
                        runs.append(TextRun("".join(cur_text), cur_style))
                        cur_style = style
                        cur_text = [ch]
                if cur_style is not None and cur_text:
                    runs.append(TextRun("".join(cur_text), cur_style))
            blocks.append(
                DocumentBlock(
                    BlockType.PARAGRAPH,
                    runs or [TextRun("")],
                    alignment=TextAlignment.LEFT,
                )
            )
        offset += len(line) + 1

    doc = WriterDocument(blocks=blocks or [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])])
    doc.metadata.title = title
    return doc


def run_writer_window(paths: list[str] | None = None, *, check_only: bool = False) -> int:
    """Launch the Phase 1 Kali UX Writer GTK3 spike window (or run --check)."""
    if check_only:
        import json

        print(json.dumps(check_writer_environment(), indent=2))
        return 0

    Gdk, GdkPixbuf, Gtk, Pango = _load_writer_gtk3()
    registry = FormatRegistry()
    state_machine = DocumentStateMachine()
    document = WriterDocument()

    if paths:
        target = Path(paths[0]).expanduser()
        if target.exists():
            try:
                loaded = registry.load(target)
                document = loaded.document
                state_machine.transition(DocumentState.CLEAN, path=target)
            except AdapterError as exc:
                state_machine.fail(str(exc))
                raise RuntimeError(str(exc)) from exc
        else:
            state_machine.path = target

    history = UndoRedoStack(document)
    suppress_change = False

    css_provider = Gtk.CssProvider()
    css_provider.load_from_data((build_css(DesignTokens()) + "\n" + WRITER_SPIKE_CSS).encode())
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    window = Gtk.Window(title=f"{document.metadata.title} — Kali UX Writer (Spike)")
    window.set_default_size(960, 720)
    window.connect("destroy", Gtk.main_quit)

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    window.add(root)

    toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    toolbar.get_style_context().add_class("kali-writer-toolbar")
    root.pack_start(toolbar, False, False, 0)

    text_view = Gtk.TextView()
    text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    text_view.set_pixels_above_lines(2)
    text_view.set_pixels_below_lines(4)
    text_view.get_style_context().add_class("kali-writer-textview")
    text_buffer = text_view.get_buffer()
    load_document_into_buffer(document, text_buffer, Gtk, Pango, GdkPixbuf)

    status_label = Gtk.Label(xalign=0.0)
    status_label.get_style_context().add_class("kali-writer-statusbar")

    def refresh_status() -> None:
        snap = extract_document_from_buffer(text_buffer, document.metadata.title)
        marker = " • Unsaved" if state_machine.is_dirty else ""
        status_label.set_text(
            f"State: {state_machine.state.value}{marker}   |   "
            f"Words: {snap.word_count()}   |   Characters: {snap.character_count()}"
        )

    def toggle_selection_tag(tag_name: str) -> None:
        bounds = text_buffer.get_selection_bounds()
        if not bounds:
            return
        start, end = bounds
        tag = text_buffer.get_tag_table().lookup(tag_name)
        if tag is None:
            return
        if start.has_tag(tag):
            text_buffer.remove_tag(tag, start, end)
        else:
            text_buffer.apply_tag(tag, start, end)
        history.commit(extract_document_from_buffer(text_buffer, document.metadata.title))
        state_machine.mark_dirty()
        refresh_status()

    def do_undo(*_args) -> None:
        nonlocal suppress_change
        prev = history.undo()
        if prev is None:
            return
        suppress_change = True
        load_document_into_buffer(prev, text_buffer, Gtk, Pango, GdkPixbuf)
        suppress_change = False
        refresh_status()

    def do_redo(*_args) -> None:
        nonlocal suppress_change
        nxt = history.redo()
        if nxt is None:
            return
        suppress_change = True
        load_document_into_buffer(nxt, text_buffer, Gtk, Pango, GdkPixbuf)
        suppress_change = False
        refresh_status()

    def on_buffer_changed(_buf) -> None:
        if suppress_change:
            return
        history.commit(extract_document_from_buffer(text_buffer, document.metadata.title))
        if state_machine.state != DocumentState.DIRTY:
            state_machine.mark_dirty()
        refresh_status()

    text_buffer.connect("changed", on_buffer_changed)

    for label, tag_name in (
        ("B", "bold"),
        ("I", "italic"),
        ("U", "underline"),
        ("H1", "heading_1"),
        ("H2", "heading_2"),
    ):
        btn = Gtk.Button(label=label)
        btn.connect("clicked", lambda _w, tn=tag_name: toggle_selection_tag(tn))
        toolbar.pack_start(btn, False, False, 0)

    undo_btn = Gtk.Button(label="Undo")
    undo_btn.connect("clicked", do_undo)
    redo_btn = Gtk.Button(label="Redo")
    redo_btn.connect("clicked", do_redo)
    toolbar.pack_start(undo_btn, False, False, 0)
    toolbar.pack_start(redo_btn, False, False, 0)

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
    page.pack_start(text_view, True, True, 0)

    outer.pack_start(page, False, False, 0)
    scroller.add(outer)

    root.pack_start(status_label, False, False, 0)
    refresh_status()

    window.show_all()
    Gtk.main()
    return 0
