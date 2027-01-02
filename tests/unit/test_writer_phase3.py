"""Phase 3 unit tests for Kali UX Writer formatting, Find, templates, and PDF export."""

from __future__ import annotations

import json

import pytest

from kali_ux.cli import main
from kali_ux.features.writer import (
    BUILT_IN_TEMPLATES,
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    RecentDocumentsStore,
    RecoveryManager,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
    WriterSessionController,
    adjust_indent,
    apply_alignment,
    apply_block_style,
    apply_font_size,
    apply_text_color,
    configure_writer_tags,
    create_from_template,
    export_document_to_pdf,
    extract_rich_document_from_buffer,
    find_matches,
    insert_hyperlink,
    insert_page_break,
    load_rich_document_into_buffer,
)
from kali_ux.features.writer.spike_view import _load_writer_gtk3


def test_buffer_formatting_styles_alignment_indent_color_size_links_and_page_break():
    _, GdkPixbuf, Gtk, Pango = _load_writer_gtk3()
    buf = Gtk.TextBuffer()
    configure_writer_tags(buf, Gtk, Pango)
    buf.set_text("Heading line\nBody paragraph text\nItem one\nItem two")

    # Apply Heading 1 to line 0
    l0 = buf.get_iter_at_line(0)
    buf.place_cursor(l0)
    apply_block_style(buf, BlockType.HEADING_1, Gtk, Pango)

    # Apply alignment, indent, font size, and color to line 1
    l1_start = buf.get_iter_at_line(1)
    l1_end = l1_start.copy()
    l1_end.forward_to_line_end()
    buf.select_range(l1_start, l1_end)
    apply_alignment(buf, TextAlignment.CENTER, Gtk, Pango)
    assert adjust_indent(buf, 1, Gtk, Pango) == 1
    assert adjust_indent(buf, 1, Gtk, Pango) == 2
    assert adjust_indent(buf, -1, Gtk, Pango) == 1
    assert apply_font_size(buf, 16, Gtk, Pango) is True
    assert apply_text_color(buf, "#1a73e8", Gtk, Pango) is True
    assert apply_text_color(buf, "not-a-color", Gtk, Pango) is False

    # Convert lines 2-3 to numbered list
    l2 = buf.get_iter_at_line(2)
    l3_end = buf.get_iter_at_line(3)
    l3_end.forward_to_line_end()
    buf.select_range(l2, l3_end)
    apply_block_style(buf, BlockType.NUMBERED_LIST, Gtk, Pango)

    # Insert page break and sanitized hyperlink at end
    buf.place_cursor(buf.get_end_iter())
    insert_page_break(buf)
    assert insert_hyperlink(buf, "Evil", "javascript:alert(1)", Gtk, Pango) is False
    assert insert_hyperlink(buf, "Kali Linux", "https://www.kali.org", Gtk, Pango) is True

    doc = extract_rich_document_from_buffer(buf, "Formatted")
    assert doc.blocks[0].block_type == BlockType.HEADING_1
    assert doc.blocks[1].alignment == TextAlignment.CENTER
    assert doc.blocks[1].indent_level == 1
    assert any(r.style.font_size == 16 and r.style.color == "#1a73e8" for r in doc.blocks[1].runs)
    assert doc.blocks[2].block_type == BlockType.NUMBERED_LIST
    assert doc.blocks[3].block_type == BlockType.NUMBERED_LIST
    assert any(b.block_type == BlockType.PAGE_BREAK for b in doc.blocks)
    assert any(
        r.style.link == "https://www.kali.org"
        for b in doc.blocks
        for r in b.runs
    )

    # Round-trip back into a fresh buffer preserves rich metadata
    buf2 = Gtk.TextBuffer()
    load_rich_document_into_buffer(doc, buf2, Gtk, Pango, GdkPixbuf)
    doc2 = extract_rich_document_from_buffer(buf2, "Formatted")
    assert doc2.blocks[0].block_type == BlockType.HEADING_1
    assert doc2.blocks[1].alignment == TextAlignment.CENTER
    assert doc2.blocks[1].indent_level == 1
    assert any(r.style.link == "https://www.kali.org" for b in doc2.blocks for r in b.runs)


def test_find_matches_case_insensitive_and_sensitive():
    _, _, Gtk, _ = _load_writer_gtk3()
    buf = Gtk.TextBuffer()
    buf.set_text("Kali UX Writer writes clean Kali documents.")

    assert find_matches(buf, "") == []
    insensitive = find_matches(buf, "kali")
    assert len(insensitive) == 2
    assert insensitive[0] == (0, 4)

    sensitive = find_matches(buf, "kali", case_sensitive=True)
    assert sensitive == []
    assert len(find_matches(buf, "Kali", case_sensitive=True)) == 2


def test_starter_templates_and_session_creation(tmp_path):
    keys = [tpl.key for tpl in BUILT_IN_TEMPLATES]
    assert {"blank", "meeting_notes", "short_report", "letter"} <= set(keys)

    notes = create_from_template("meeting_notes")
    assert notes.metadata.title == "Meeting Notes"
    assert any(b.block_type == BlockType.HEADING_1 for b in notes.blocks)
    assert any(b.block_type == BlockType.NUMBERED_LIST for b in notes.blocks)

    with pytest.raises(KeyError):
        create_from_template("nonexistent")

    ctrl = WriterSessionController(
        recovery=RecoveryManager(tmp_path / "recovery"),
        recent=RecentDocumentsStore(tmp_path / "recent.json", sync_gtk_recent=False),
    )
    outcome = ctrl.new_from_template("short_report")
    assert outcome.ok is True
    assert ctrl.document.metadata.title == "Short Report"
    assert ctrl.is_dirty is False

    bad = ctrl.new_from_template("unknown_tpl")
    assert bad.ok is False
    assert bad.error is not None


def test_native_pdf_export_creates_valid_multipage_pdf(tmp_path):
    doc = WriterDocument(
        metadata=DocumentMetadata(title="PDF Export Test"),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Quarterly Summary")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("Normal text with "),
                    TextRun("bold", TextStyle(bold=True)),
                    TextRun(" and "),
                    TextRun("colored", TextStyle(color="#1a73e8", italic=True)),
                    TextRun(" words."),
                ],
                alignment=TextAlignment.CENTER,
            ),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("First item")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Step one")]),
            DocumentBlock(BlockType.PAGE_BREAK),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Page Two")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Content on the second page.")]),
        ],
    )
    pdf_path = tmp_path / "summary.pdf"
    size_bytes, page_count = export_document_to_pdf(doc, pdf_path)

    assert pdf_path.is_file()
    assert size_bytes > 500
    assert page_count >= 2
    assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_phase3_cli_check_reports_mvp_capabilities(capsys):
    assert main(["writer", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["phase"].startswith("phase-")
    assert payload["pdf_export"] is True
    assert "meeting_notes" in payload["templates"]
