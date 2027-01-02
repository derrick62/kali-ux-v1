"""Phase 4 unit tests for page setup, tables, metadata, PDF fidelity, and spell checking."""

from __future__ import annotations

import json
import subprocess

from kali_ux.cli import main
from kali_ux.features.writer import (
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    FormatRegistry,
    PageSetup,
    SpellCheckService,
    TextRun,
    WriterDocument,
    configure_writer_tags,
    export_document_to_pdf,
    extract_rich_document_from_buffer,
    insert_table,
    load_rich_document_into_buffer,
)
from kali_ux.features.writer.spike_view import _load_writer_gtk3


def test_page_setup_dimensions_and_html_metadata_round_trip(tmp_path):
    ps = PageSetup(
        paper_size="Letter",
        orientation="landscape",
        margin_top_pt=72.0,
        margin_bottom_pt=72.0,
        margin_left_pt=64.0,
        margin_right_pt=64.0,
        header_text="Internal Report",
        footer_text="Confidential",
        show_page_numbers=True,
    )
    assert ps.dimensions_pt() == (792.0, 612.0)

    doc = WriterDocument(
        metadata=DocumentMetadata(
            title="Annual Plan",
            author="Derick",
            subject="2027 Roadmap",
            language="en-GB",
        ),
        page_setup=ps,
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Annual Plan")]),
            DocumentBlock(
                BlockType.TABLE,
                table_rows=[
                    ["Quarter", "Goal", "Owner"],
                    ["Q1", "Writer MVP", "Core"],
                    ["Q2", "DOCX Adapter", "Compat"],
                ],
            ),
        ],
    )

    registry = FormatRegistry()
    html_path = tmp_path / "plan.html"
    registry.save(doc, html_path)
    loaded = registry.load(html_path).document

    assert loaded.metadata.title == "Annual Plan"
    assert loaded.metadata.author == "Derick"
    assert loaded.metadata.subject == "2027 Roadmap"
    assert loaded.metadata.language == "en-GB"
    assert loaded.page_setup.paper_size == "Letter"
    assert loaded.page_setup.orientation == "landscape"
    assert loaded.page_setup.header_text == "Internal Report"
    assert loaded.page_setup.footer_text == "Confidential"
    assert loaded.page_setup.show_page_numbers is True
    assert loaded.page_setup.margin_left_pt == 64.0
    assert loaded.blocks[1].block_type == BlockType.TABLE
    assert loaded.blocks[1].table_rows[2] == ["Q2", "DOCX Adapter", "Compat"]

    # ODT round-trip of tables
    odt_path = tmp_path / "plan.odt"
    registry.save(doc, odt_path)
    odt_doc = registry.load(odt_path).document
    assert any(b.block_type == BlockType.TABLE and len(b.table_rows) == 3 for b in odt_doc.blocks)

    # Markdown exports pipe table
    md_path = tmp_path / "plan.md"
    registry.save(doc, md_path)
    md_text = md_path.read_text(encoding="utf-8")
    assert "| Quarter | Goal | Owner |" in md_text


def test_table_buffer_insert_and_round_trip():
    _, GdkPixbuf, Gtk, Pango = _load_writer_gtk3()
    buf = Gtk.TextBuffer()
    configure_writer_tags(buf, Gtk, Pango)
    insert_table(buf, rows=3, cols=2)

    doc = extract_rich_document_from_buffer(buf, "Table Test")
    tables = [b for b in doc.blocks if b.block_type == BlockType.TABLE]
    assert len(tables) == 1
    assert len(tables[0].table_rows) == 3
    assert tables[0].table_rows[0] == ["Column 1", "Column 2"]

    buf2 = Gtk.TextBuffer()
    load_rich_document_into_buffer(doc, buf2, Gtk, Pango, GdkPixbuf)
    doc2 = extract_rich_document_from_buffer(buf2, "Table Test")
    assert any(b.block_type == BlockType.TABLE and len(b.table_rows) == 3 for b in doc2.blocks)


def test_pdf_export_renders_landscape_headers_footers_tables_and_inline_images(tmp_path):
    import cairo

    img_path = tmp_path / "sample.png"
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 48)
    cr = cairo.Context(surface)
    cr.set_source_rgb(0.2, 0.5, 0.8)
    cr.paint()
    surface.write_to_png(str(img_path))

    doc = WriterDocument(
        metadata=DocumentMetadata(title="Rich PDF"),
        page_setup=PageSetup(
            paper_size="A4",
            orientation="landscape",
            header_text="Kali UX Header",
            footer_text="Kali UX Footer",
            show_page_numbers=True,
        ),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Practical Document")]),
            DocumentBlock(
                BlockType.TABLE,
                table_rows=[["Metric", "Value"], ["Latency", "16 us"], ["Memory", "55 MB"]],
            ),
            DocumentBlock(BlockType.IMAGE, image_path=str(img_path), image_alt="Blue sample"),
        ],
    )
    pdf_path = tmp_path / "rich.pdf"
    size, pages = export_document_to_pdf(doc, pdf_path)
    assert pdf_path.is_file()
    assert size > 1000
    assert pages >= 1
    assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_spellcheck_parses_pipe_output_and_degrades_gracefully(monkeypatch):
    # 1. Mocked aspell pipe output with suggestions and unknown words
    def fake_runner(cmd, **_kwargs):
        if cmd[:2] == ["aspell", "dicts"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="en\nen_US\n", stderr="")
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=(
                "@(#) International Ispell Version 3.1.20\n"
                "& helo 3 1: hello, halo, help\n"
                "# zzzqqq 7\n"
                "\n"
            ),
            stderr="",
        )

    monkeypatch.setattr(
        "kali_ux.features.writer.spellcheck.shutil.which",
        lambda name: "/usr/bin/aspell" if name == "aspell" else None,
    )
    svc = SpellCheckService("en-US", command_runner=fake_runner)
    st = svc.status()
    assert st.available is True
    assert st.backend == "aspell"
    assert st.language == "en_US"

    issues = svc.check_text("helo zzzqqq")
    assert len(issues) == 2
    assert issues[0].word == "helo"
    assert issues[0].offset == 0
    assert "hello" in issues[0].suggestions
    assert issues[1].word == "zzzqqq"
    assert issues[1].suggestions == ()

    # 2. Graceful fallback when no spell-check binary exists
    monkeypatch.setattr("kali_ux.features.writer.spellcheck.shutil.which", lambda _name: None)
    missing_svc = SpellCheckService("en-US")
    missing_st = missing_svc.status()
    assert missing_st.available is False
    assert "unavailable" in missing_st.message.lower()
    assert missing_svc.check_text("helo wrld") == []


def test_phase4_cli_check_reports_practical_capabilities(capsys):
    assert main(["writer", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["phase"].startswith("phase-")
    assert "spellcheck_available" in payload
