"""Phase 7–8 resilience, edge-case, large-document, and release-candidate tests for Writer."""

from __future__ import annotations

import json
import time

import pytest

from kali_ux.cli import main
from kali_ux.features.writer import (
    AdapterError,
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    FormatRegistry,
    RecentDocumentsStore,
    RecoveryManager,
    TextRun,
    TextStyle,
    WriterDocument,
    WriterSessionController,
    export_document_to_pdf,
)


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("bad.docx", b"not-a-zip"),
        ("bad.odt", b"not-a-zip"),
        ("bad.rtf", b"plain text without rtf header"),
        ("bad.txt", b"\xff\xfe\xfd\x80"),
        ("bad.md", b"\xff\xfe\xfd\x80"),
        ("bad.html", b"\xff\xfe\xfd\x80"),
    ],
)
def test_malformed_files_across_all_six_formats_fail_safely_without_modifying_source(
    tmp_path, filename, payload
):
    target = tmp_path / filename
    target.write_bytes(payload)
    ctrl = WriterSessionController(
        recovery=RecoveryManager(tmp_path / "recovery"),
        recent=RecentDocumentsStore(tmp_path / "recent.json", sync_gtk_recent=False),
    )

    outcome = ctrl.open_document(target)
    assert outcome.ok is False
    assert outcome.error is not None
    assert outcome.error.next_step
    assert target.read_bytes() == payload


def test_empty_document_round_trips_cleanly_across_all_formats_and_pdf(tmp_path):
    registry = FormatRegistry()
    empty_doc = WriterDocument()
    assert empty_doc.word_count() == 0

    for ext in (".docx", ".odt", ".html", ".rtf", ".md", ".txt"):
        p = tmp_path / f"empty{ext}"
        sr = registry.save(empty_doc, p)
        assert p.is_file()
        assert sr.bytes_written >= 0
        lr = registry.load(p)
        assert lr.document.word_count() == 0

    pdf_path = tmp_path / "empty.pdf"
    size, pages = export_document_to_pdf(empty_doc, pdf_path)
    assert size > 100 and pages == 1
    assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_large_5000_word_document_round_trip_and_pdf_performance(tmp_path):
    blocks = [DocumentBlock(BlockType.HEADING_1, [TextRun("Large Document Stress Test")])]
    sentence = "Kali UX Writer remains responsive with realistic multi-page documents and formatting. "
    for i in range(100):
        blocks.append(
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun(f"Section {i + 1}: ", TextStyle(bold=True)),
                    TextRun(sentence * 4),
                ],
            )
        )
    doc = WriterDocument(blocks=blocks, metadata=DocumentMetadata(title="Large Doc"))
    assert doc.word_count() >= 4500

    registry = FormatRegistry()
    for ext in (".docx", ".odt", ".html"):
        p = tmp_path / f"large{ext}"
        t0 = time.perf_counter()
        registry.save(doc, p)
        loaded = registry.load(p).document
        elapsed = time.perf_counter() - t0
        assert loaded.word_count() >= 4500
        assert elapsed < 3.0

    pdf_path = tmp_path / "large.pdf"
    size, pages = export_document_to_pdf(doc, pdf_path)
    assert size > 2000
    assert pages >= 5


def test_phase8_release_candidate_cli_check(capsys):
    assert main(["writer", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["phase"] == "phase-8-rc"
    assert payload["gtk3_available"] is True
    assert payload["pdf_export"] is True
    assert len(payload["formats"]) == 6
