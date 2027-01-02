"""Phase 1 unit tests for Kali UX Writer model, state machine, adapters, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kali_ux.cli import build_parser, main
from kali_ux.features.writer import (
    AdapterError,
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    DocumentState,
    DocumentStateMachine,
    FormatRegistry,
    InvalidStateTransitionError,
    TextAlignment,
    TextRun,
    TextStyle,
    UndoRedoStack,
    WriterDocument,
    check_writer_environment,
)
from kali_ux.features.writer.spike_view import (
    _load_writer_gtk3,
    extract_document_from_buffer,
    load_document_into_buffer,
)


def _sample_rich_document() -> WriterDocument:
    return WriterDocument(
        metadata=DocumentMetadata(title="Quarterly Notes", author="Tester"),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Quarterly Notes")]),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Highlights")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("This is "),
                    TextRun("bold", TextStyle(bold=True)),
                    TextRun(" and "),
                    TextRun("italic", TextStyle(italic=True)),
                    TextRun(" and "),
                    TextRun("underlined", TextStyle(underline=True, color="#1a73e8", font_size=14)),
                    TextRun(" with a "),
                    TextRun("link", TextStyle(link="https://www.kali.org")),
                    TextRun("."),
                ],
                alignment=TextAlignment.CENTER,
                indent_level=1,
            ),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("First bullet")]),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Second bullet")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Step one")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Step two")]),
            DocumentBlock(BlockType.PAGE_BREAK),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Closing remarks.")]),
        ],
    )


def test_document_model_counts_and_plain_text():
    doc = _sample_rich_document()
    assert doc.has_rich_formatting() is True
    assert doc.word_count() == 23
    assert doc.character_count(include_spaces=True) > doc.character_count(include_spaces=False)
    assert "\f" in doc.plain_text()

    plain = WriterDocument.from_plain_text("Hello world\nSecond line")
    assert plain.has_rich_formatting() is False
    assert plain.word_count() == 4
    assert len(plain.blocks) == 2


def test_undo_redo_stack_commit_undo_redo_and_max_depth():
    d0 = WriterDocument.from_plain_text("v0")
    d1 = WriterDocument.from_plain_text("v1")
    d2 = WriterDocument.from_plain_text("v2")
    d3 = WriterDocument.from_plain_text("v3")

    stack = UndoRedoStack(d0, max_depth=2)
    assert stack.can_undo is False
    assert stack.can_redo is False

    stack.commit(d1)
    stack.commit(d2)
    stack.commit(d3)
    assert stack.undo_depth == 2

    prev = stack.undo()
    assert prev is not None and prev.plain_text() == "v2"
    assert stack.can_redo is True

    nxt = stack.redo()
    assert nxt is not None and nxt.plain_text() == "v3"
    assert stack.can_redo is False

    stack.undo()
    stack.commit(WriterDocument.from_plain_text("branch"))
    assert stack.can_redo is False
    assert stack.current.plain_text() == "branch"


def test_document_state_machine_covers_all_seven_states():
    sm = DocumentStateMachine()
    assert sm.state == DocumentState.NEW
    assert sm.is_dirty is False

    sm.mark_dirty()
    assert sm.state == DocumentState.DIRTY
    assert sm.is_dirty is True

    sm.begin_save(Path("/tmp/doc.html"))
    assert sm.state == DocumentState.SAVING
    assert sm.is_saving is True

    sm.complete_save(Path("/tmp/doc.html"))
    assert sm.state == DocumentState.CLEAN
    assert DocumentState.SAVED in sm.history
    assert sm.is_dirty is False

    sm.begin_save()
    sm.fail("Disk full")
    assert sm.state == DocumentState.FAILED
    assert sm.last_error == "Disk full"
    assert sm.is_dirty is True

    sm.begin_recovery()
    assert sm.state == DocumentState.RECOVERING
    sm.transition(DocumentState.CLEAN)
    assert sm.last_error is None

    with pytest.raises(InvalidStateTransitionError):
        sm.transition(DocumentState.SAVED)


def test_format_adapters_round_trip_and_warnings(tmp_path):
    registry = FormatRegistry()
    doc = _sample_rich_document()

    # HTML: lossless for MVP rich formatting, no warnings
    html_path = tmp_path / "notes.html"
    html_save = registry.save(doc, html_path)
    assert html_save.warnings == []
    html_load = registry.load(html_path)
    assert html_load.document.metadata.title == "Quarterly Notes"
    assert html_load.document.blocks[0].block_type == BlockType.HEADING_1
    assert html_load.document.blocks[2].alignment == TextAlignment.CENTER
    assert html_load.document.blocks[2].indent_level == 1
    assert any(r.style.underline and r.style.color == "#1a73e8" for r in html_load.document.blocks[2].runs)
    assert any(r.style.link == "https://www.kali.org" for r in html_load.document.blocks[2].runs)
    assert any(b.block_type == BlockType.PAGE_BREAK for b in html_load.document.blocks)

    # ODT: valid ZIP + XML, round-trips headings, styles, lists
    odt_path = tmp_path / "notes.odt"
    odt_save = registry.save(doc, odt_path)
    assert odt_save.bytes_written > 0
    odt_load = registry.load(odt_path)
    assert odt_load.document.metadata.title == "Quarterly Notes"
    assert odt_load.document.blocks[0].block_type == BlockType.HEADING_1
    assert any(b.block_type == BlockType.BULLET_LIST for b in odt_load.document.blocks)
    assert any(b.block_type == BlockType.NUMBERED_LIST for b in odt_load.document.blocks)

    # Markdown: warns about underline/color/alignment
    md_path = tmp_path / "notes.md"
    md_save = registry.save(doc, md_path)
    assert any(w.code == "lossy_markdown_styles" for w in md_save.warnings)
    md_load = registry.load(md_path)
    assert md_load.document.blocks[0].block_type == BlockType.HEADING_1
    assert any(b.block_type == BlockType.NUMBERED_LIST for b in md_load.document.blocks)

    # Plain text: warns about rich formatting loss
    txt_path = tmp_path / "notes.txt"
    txt_save = registry.save(doc, txt_path)
    assert any(w.code == "lossy_plain_text" for w in txt_save.warnings)
    txt_load = registry.load(txt_path)
    assert "Quarterly Notes" in txt_load.document.plain_text()


def test_adapters_sanitize_links_and_reject_corrupt_files(tmp_path):
    registry = FormatRegistry()
    unsafe_html = tmp_path / "unsafe.html"
    unsafe_html.write_text(
        '<html><body><p><a href="javascript:alert(1)">Click</a>'
        '<span style="color:expression(evil)">Text</span></p></body></html>',
        encoding="utf-8",
    )
    loaded = registry.load(unsafe_html)
    runs = loaded.document.blocks[0].runs
    assert all(run.style.link is None for run in runs)
    assert all(run.style.color is None for run in runs)

    bad_odt = tmp_path / "corrupt.odt"
    bad_odt.write_bytes(b"not a zip archive")
    with pytest.raises(AdapterError):
        registry.load(bad_odt)

    with pytest.raises(AdapterError):
        registry.for_path(tmp_path / "unknown.xyz")


def test_writer_cli_contract_and_environment_check(capsys):
    args = build_parser().parse_args(["writer", "--check", "draft.odt"])
    assert args.command == "writer"
    assert args.check is True
    assert args.documents == ["draft.odt"]

    assert main(["writer", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["feature"] == "writer"
    assert "html" in payload["formats"]
    assert "odt" in payload["formats"]

    env = check_writer_environment()
    assert env["gtk3_available"] is True

    assert main(["features"]) == 0
    assert "Kali UX Writer" in capsys.readouterr().out


def test_gtk_buffer_load_and_extract_round_trip():
    _, GdkPixbuf, Gtk, Pango = _load_writer_gtk3()
    doc = WriterDocument(
        metadata=DocumentMetadata(title="Buffer Test"),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Title")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("Normal "),
                    TextRun("Bold", TextStyle(bold=True)),
                    TextRun(" "),
                    TextRun("Italic", TextStyle(italic=True)),
                ],
            ),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Item A")]),
        ],
    )
    buf = Gtk.TextBuffer()
    load_document_into_buffer(doc, buf, Gtk, Pango, GdkPixbuf)
    extracted = extract_document_from_buffer(buf, "Buffer Test")

    assert extracted.blocks[0].block_type == BlockType.HEADING_1
    assert extracted.blocks[0].plain_text() == "Title"
    assert any(r.style.bold and r.text == "Bold" for r in extracted.blocks[1].runs)
    assert any(r.style.italic and r.text == "Italic" for r in extracted.blocks[1].runs)
    assert extracted.blocks[2].block_type == BlockType.BULLET_LIST
    assert extracted.blocks[2].plain_text() == "Item A"
