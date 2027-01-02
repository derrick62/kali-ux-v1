"""Unit tests for the redesigned Kali UX Writer presentation layer."""

from __future__ import annotations

import os

import pytest

from kali_ux.design.tokens import DesignTokens
from kali_ux.features.writer import (
    ZOOM_MAX,
    ZOOM_MIN,
    BlockType,
    DocumentBlock,
    RecentDocumentsStore,
    RecoveryManager,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
    WriterSessionController,
    WriterWindow,
    build_writer_css,
    clamp_zoom,
    document_to_editor_html,
    editor_html_to_document,
    inspect_active_formatting,
    is_webkit2_available,
    load_rich_document_into_buffer,
)
from kali_ux.features.writer.spike_view import _load_writer_gtk3


def test_webkit_html_bridge_round_trips_tables_lists_styles_links_and_breaks():
    doc = WriterDocument(
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Project Brief")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("Hello "),
                    TextRun("bold", TextStyle(bold=True, color="#1a73e8", font_size=14)),
                    TextRun(" and "),
                    TextRun("Kali", TextStyle(link="https://www.kali.org")),
                ],
                alignment=TextAlignment.CENTER,
            ),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Bullet one")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Step one")]),
            DocumentBlock(
                BlockType.TABLE,
                table_rows=[
                    ["Column 1", "Column 2"],
                    ["Alpha", "Beta"],
                    ["Gamma", "Delta"],
                ],
            ),
            DocumentBlock(BlockType.PAGE_BREAK),
        ]
    )
    html_body = document_to_editor_html(doc)
    assert "<table><tbody>" in html_body
    assert "<th>Column 1</th>" in html_body
    assert "<td>Alpha</td>" in html_body
    assert 'class="kali-ux-page-break"' in html_body

    # Also verify contenteditable <div> and <font color> normalization
    raw_from_editor = (
        html_body
        + '<div><font color="#cc0000">Red note</font></div>'
        + '<p><img src="file:///tmp/demo.png" alt="Demo" /></p>'
    )
    parsed = editor_html_to_document(raw_from_editor, metadata=doc.metadata, page_setup=doc.page_setup)
    assert parsed.blocks[0].block_type == BlockType.HEADING_1
    assert parsed.blocks[1].alignment == TextAlignment.CENTER
    assert any(b.block_type == BlockType.BULLET_LIST for b in parsed.blocks)
    assert any(b.block_type == BlockType.NUMBERED_LIST for b in parsed.blocks)
    tables = [b for b in parsed.blocks if b.block_type == BlockType.TABLE]
    assert len(tables) == 1 and len(tables[0].table_rows) == 3
    assert tables[0].table_rows[1] == ["Alpha", "Beta"]
    assert any(b.block_type == BlockType.PAGE_BREAK for b in parsed.blocks)
    assert any(r.style.color == "#cc0000" for b in parsed.blocks for r in b.runs)
    assert any(b.block_type == BlockType.IMAGE and b.image_path == "/tmp/demo.png" for b in parsed.blocks)
    assert isinstance(is_webkit2_available(), bool)


def test_writer_css_and_zoom_clamping():
    assert clamp_zoom(50) == ZOOM_MIN
    assert clamp_zoom(100) == 100
    assert clamp_zoom(350) == ZOOM_MAX

    css_100 = build_writer_css(DesignTokens(), zoom_percent=100)
    css_150 = build_writer_css(DesignTokens(), zoom_percent=150)
    assert ".kali-writer-commandbar" in css_100
    assert ".kali-writer-formatbar" in css_100
    assert ".kali-writer-inspector" in css_100
    assert ".kali-writer-template-card" in css_100
    assert "font-size: 11.5pt;" in css_100
    assert "font-size: 17.25pt;" in css_150


def test_inspect_active_formatting_tracks_styles_alignment_lists_and_headings():
    _, GdkPixbuf, Gtk, Pango = _load_writer_gtk3()
    doc = WriterDocument(
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Main Heading")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("Plain "),
                    TextRun("Strong", TextStyle(bold=True, italic=True, font_size=16, color="#1a73e8")),
                ],
                alignment=TextAlignment.CENTER,
                indent_level=2,
            ),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Bullet item")]),
        ]
    )
    buf = Gtk.TextBuffer()
    load_rich_document_into_buffer(doc, buf, Gtk, Pango, GdkPixbuf)

    # Cursor on Heading 1
    buf.place_cursor(buf.get_iter_at_line(0))
    st0 = inspect_active_formatting(buf)
    assert st0.block_type == BlockType.HEADING_1

    # Cursor inside "Strong" on line 1 (offset 8 in line 1)
    it1 = buf.get_iter_at_line_offset(1, 8)
    buf.place_cursor(it1)
    st1 = inspect_active_formatting(buf)
    assert st1.block_type == BlockType.PARAGRAPH
    assert st1.bold is True
    assert st1.italic is True
    assert st1.underline is False
    assert st1.font_size == 16
    assert st1.color == "#1a73e8"
    assert st1.alignment == TextAlignment.CENTER
    assert st1.indent_level == 2

    # Cursor on Bullet list
    buf.place_cursor(buf.get_iter_at_line(2))
    st2 = inspect_active_formatting(buf)
    assert st2.block_type == BlockType.BULLET_LIST


def test_writer_window_redesign_toolbar_sync_inspector_and_zoom(tmp_path):
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        pytest.skip("No GUI display available for GTK3 window smoke test")

    ctrl = WriterSessionController(
        recovery=RecoveryManager(tmp_path / "recovery"),
        recent=RecentDocumentsStore(tmp_path / "recent.json", sync_gtk_recent=False),
        backup_dir=tmp_path / "backups",
    )
    win = WriterWindow(controller=ctrl, show_start_screen=True)
    try:
        assert win.stack.get_visible_child_name() == "start"

        # Switch to a template -> opens editor
        assert win.action_new_from_template("meeting_notes") is True
        assert win.stack.get_visible_child_name() == "editor"

        # Cursor on line 0 (Heading 1) -> toolbar style combo reflects heading_1
        win.text_buffer.place_cursor(win.text_buffer.get_iter_at_line(0))
        win._sync_toolbar_state()
        assert win.toolbar.style_combo.get_active_id() == "heading_1"

        # Zoom control updates CSS & status bar button
        assert win.set_zoom(130) == 130
        assert win.zoom_label_btn.get_label() == "130%"

        # Inspector panel toggles cleanly
        win.set_inspector_visible(True)
        assert win.inspector.revealer.get_reveal_child() is True
        assert win.toolbar.inspector_btn.get_active() is True
        win.set_inspector_visible(False)
        assert win.inspector.revealer.get_reveal_child() is False
    finally:
        win._cancel_debounce()
        win._stop_autosave_timer()
        win.window.destroy()
