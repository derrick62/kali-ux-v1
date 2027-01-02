"""Phase 5 unit tests for DOCX and RTF format compatibility, warnings, and round-trips."""

from __future__ import annotations

import json
import zipfile

import pytest

from kali_ux.cli import main
from kali_ux.features.writer import (
    AdapterError,
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    FormatRegistry,
    PageSetup,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
)


def _comprehensive_fixture() -> WriterDocument:
    return WriterDocument(
        metadata=DocumentMetadata(
            title="Compatibility Fixture",
            author="Kali UX Team",
            subject="Round-trip corpus",
            language="en-US",
        ),
        page_setup=PageSetup(
            paper_size="Letter",
            orientation="landscape",
            margin_top_pt=72.0,
            margin_bottom_pt=72.0,
            margin_left_pt=60.0,
            margin_right_pt=60.0,
            header_text="Kali UX Header",
            footer_text="Kali UX Footer",
            show_page_numbers=True,
        ),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Compatibility Fixture")]),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Inline Styles & Alignment")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("Regular "),
                    TextRun("Bold", TextStyle(bold=True)),
                    TextRun(" "),
                    TextRun("Italic", TextStyle(italic=True)),
                    TextRun(" "),
                    TextRun("Underlined", TextStyle(underline=True, color="#1a73e8", font_size=14)),
                    TextRun(" "),
                    TextRun("Kali Site", TextStyle(link="https://www.kali.org")),
                ],
                alignment=TextAlignment.CENTER,
                indent_level=1,
            ),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Bullet alpha")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Step one")]),
            DocumentBlock(
                BlockType.TABLE,
                table_rows=[
                    ["Feature", "Status"],
                    ["DOCX", "Supported"],
                    ["RTF", "Supported"],
                ],
            ),
            DocumentBlock(BlockType.PAGE_BREAK),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Second page text — café.")]),
        ],
    )


def test_docx_round_trip_preserves_structure_styles_links_tables_and_headers(tmp_path):
    registry = FormatRegistry()
    doc = _comprehensive_fixture()
    docx_path = tmp_path / "fixture.docx"

    save_res = registry.save(doc, docx_path)
    assert save_res.format_key == "docx"
    assert save_res.bytes_written > 0
    assert save_res.warnings == []

    load_res = registry.load(docx_path)
    out = load_res.document

    assert out.metadata.title == "Compatibility Fixture"
    assert out.metadata.author == "Kali UX Team"
    assert out.metadata.subject == "Round-trip corpus"
    assert out.page_setup.paper_size == "Letter"
    assert out.page_setup.orientation == "landscape"
    assert out.page_setup.header_text == "Kali UX Header"
    assert out.page_setup.footer_text == "Kali UX Footer"
    assert out.page_setup.margin_left_pt == 60.0

    assert out.blocks[0].block_type == BlockType.HEADING_1
    assert out.blocks[1].block_type == BlockType.HEADING_2
    assert out.blocks[2].alignment == TextAlignment.CENTER
    assert out.blocks[2].indent_level == 1
    assert any(r.style.bold and r.text == "Bold" for r in out.blocks[2].runs)
    assert any(r.style.italic and r.text == "Italic" for r in out.blocks[2].runs)
    assert any(
        r.style.underline and r.style.color == "#1a73e8" and r.style.font_size == 14
        for r in out.blocks[2].runs
    )
    assert any(r.style.link == "https://www.kali.org" for r in out.blocks[2].runs)
    assert any(b.block_type == BlockType.BULLET_LIST for b in out.blocks)
    assert any(b.block_type == BlockType.NUMBERED_LIST for b in out.blocks)
    assert any(b.block_type == BlockType.TABLE and len(b.table_rows) == 3 for b in out.blocks)
    assert any(b.block_type == BlockType.PAGE_BREAK for b in out.blocks)
    assert "café" in out.plain_text()


def test_docx_import_warns_on_tracked_changes_comments_and_drawings_without_modifying_file(tmp_path):
    word_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p>"
        "<w:r><w:t>Keep </w:t></w:r>"
        "<w:ins><w:r><w:t>inserted</w:t></w:r></w:ins>"
        "<w:del><w:r><w:delText>removed</w:delText></w:r></w:del>"
        "<w:r><w:commentReference w:id='0'/><w:drawing/></w:r>"
        "</w:p></w:body></w:document>"
    )
    docx_path = tmp_path / "word_review.docx"
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("word/document.xml", word_xml)
    original_bytes = docx_path.read_bytes()

    registry = FormatRegistry()
    loaded = registry.load(docx_path)
    codes = {w.code for w in loaded.warnings}
    assert "docx_tracked_changes" in codes
    assert "docx_comments_unsupported" in codes
    assert "docx_drawing_unsupported" in codes
    assert "Keep inserted" in loaded.document.plain_text()
    assert docx_path.read_bytes() == original_bytes


def test_docx_image_export_warns_and_corrupt_docx_never_overwrites(tmp_path):
    registry = FormatRegistry()
    doc_with_img = WriterDocument(
        blocks=[DocumentBlock(BlockType.IMAGE, image_path="/tmp/x.png", image_alt="Diagram")]
    )
    save_res = registry.save(doc_with_img, tmp_path / "img.docx")
    assert any(w.code == "docx_image_placeholder" for w in save_res.warnings)

    bad_zip = tmp_path / "broken.docx"
    bad_zip.write_bytes(b"corrupt")
    with pytest.raises(AdapterError):
        registry.load(bad_zip)
    assert bad_zip.read_bytes() == b"corrupt"

    empty_zip = tmp_path / "missing_doc_xml.docx"
    with zipfile.ZipFile(empty_zip, "w") as zf:
        zf.writestr("readme.txt", "no document xml")
    with pytest.raises(AdapterError, match="missing word/document.xml"):
        registry.load(empty_zip)


def test_rtf_round_trip_warnings_and_validation(tmp_path):
    registry = FormatRegistry()
    doc = _comprehensive_fixture()
    rtf_path = tmp_path / "fixture.rtf"

    save_res = registry.save(doc, rtf_path)
    assert save_res.format_key == "rtf"
    assert any(w.code == "lossy_rtf_layout" for w in save_res.warnings)

    load_res = registry.load(rtf_path)
    out = load_res.document
    assert "Compatibility Fixture" in out.plain_text()
    assert "café" in out.plain_text()
    assert any(b.block_type == BlockType.PAGE_BREAK for b in out.blocks)
    assert any(r.style.bold for b in out.blocks for r in b.runs)
    assert any(r.style.italic for b in out.blocks for r in b.runs)
    assert any(r.style.underline for b in out.blocks for r in b.runs)
    assert any(b.alignment == TextAlignment.CENTER for b in out.blocks)

    bad_rtf = tmp_path / "bad.rtf"
    bad_rtf.write_text("plain text without rtf header", encoding="utf-8")
    with pytest.raises(AdapterError):
        registry.load(bad_rtf)


def test_phase5_registry_and_cli_expose_all_six_formats(capsys):
    assert main(["writer", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["phase"] == "phase-5-compatibility"
    assert set(payload["formats"]) == {"docx", "odt", "html", "rtf", "md", "txt"}
