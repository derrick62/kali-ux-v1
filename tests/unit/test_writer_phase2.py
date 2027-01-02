"""Phase 2 unit tests for Kali UX Writer shell, lifecycle, recovery, backups, and errors."""

from __future__ import annotations

import errno
import time
from pathlib import Path

from kali_ux.features.writer import (
    AdapterError,
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    DocumentState,
    RecentDocumentsStore,
    RecoveryManager,
    TextRun,
    TextStyle,
    WriterDocument,
    WriterSessionController,
    create_backup_copy,
    extract_document_from_buffer_fast,
    format_actionable_error,
)
from kali_ux.features.writer.spike_view import _load_writer_gtk3, load_document_into_buffer


def _make_controller(tmp_path: Path) -> WriterSessionController:
    return WriterSessionController(
        recovery=RecoveryManager(tmp_path / "recovery"),
        recent=RecentDocumentsStore(tmp_path / "recent.json", sync_gtk_recent=False),
        backup_dir=tmp_path / "backups",
    )


def test_full_create_edit_save_reopen_lifecycle_and_backup(tmp_path):
    ctrl = _make_controller(tmp_path)
    assert ctrl.state == DocumentState.NEW
    assert ctrl.needs_save_confirmation() is False
    assert "Untitled Document" in ctrl.window_title()

    # Edit untitled doc -> dirty
    edited = WriterDocument.from_plain_text("First draft line", title="Notes")
    ctrl.mark_edited(edited, write_recovery=True)
    assert ctrl.state == DocumentState.DIRTY
    assert ctrl.needs_save_confirmation() is True
    assert ctrl.window_title().startswith("• ")
    assert len(ctrl.list_recoverable()) == 1

    # Save without path -> requests Save As path
    needs_path = ctrl.save_document()
    assert needs_path.ok is False
    assert needs_path.needs_path is True

    # Save As .odt -> clean, recovery cleared, recorded in recents
    target = tmp_path / "notes.odt"
    saved = ctrl.save_document(path=target)
    assert saved.ok is True
    assert saved.path == target
    assert ctrl.state == DocumentState.CLEAN
    assert ctrl.needs_save_confirmation() is False
    assert ctrl.list_recoverable() == []
    assert [r.path for r in ctrl.list_recent()] == [target.resolve()]

    # Second edit + save overwrites safely and creates a pre-save backup
    second = WriterDocument.from_plain_text("Second draft line", title="Notes")
    ctrl.mark_edited(second)
    saved2 = ctrl.save_document()
    assert saved2.ok is True
    assert saved2.backup_path is not None and saved2.backup_path.is_file()

    # Reopen in a fresh controller -> zero data loss
    ctrl2 = _make_controller(tmp_path)
    opened = ctrl2.open_document(target)
    assert opened.ok is True
    assert ctrl2.state == DocumentState.CLEAN
    assert "Second draft line" in ctrl2.document.plain_text()

    # New document resets state cleanly
    ctrl2.new_document()
    assert ctrl2.state == DocumentState.NEW
    assert ctrl2.current_path is None


def test_recovery_snapshot_permissions_restore_and_discard(tmp_path):
    rec = RecoveryManager(tmp_path / "recovery")
    doc = WriterDocument(
        metadata=DocumentMetadata(title="Crash Test"),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Crash Test")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Unsaved work", TextStyle(bold=True))]),
        ],
    )
    entry = rec.write_snapshot("sess_01", doc, original_path=tmp_path / "orig.html")
    assert entry.snapshot_path.is_file()
    assert entry.meta_path.is_file()
    assert (rec.recovery_dir.stat().st_mode & 0o777) == 0o700
    assert (entry.snapshot_path.stat().st_mode & 0o777) == 0o600

    # New session discovers and recovers the snapshot
    ctrl = _make_controller(tmp_path)
    found = ctrl.list_recoverable()
    assert len(found) == 1 and found[0].recovery_id == "sess_01"

    outcome = ctrl.recover_snapshot("sess_01")
    assert outcome.ok is True
    assert ctrl.state == DocumentState.DIRTY
    assert ctrl.current_path == tmp_path / "orig.html"
    assert "Unsaved work" in ctrl.document.plain_text()

    # Discard clears files cleanly
    ctrl.discard_recovery("sess_01")
    assert ctrl.list_recoverable() == []


def test_recent_documents_store_orders_deduplicates_and_filters_missing(tmp_path):
    store = RecentDocumentsStore(tmp_path / "recent.json", max_items=3, sync_gtk_recent=False)
    f1 = tmp_path / "a.txt"
    f2 = tmp_path / "b.md"
    f3 = tmp_path / "c.html"
    for f in (f1, f2, f3):
        f.write_text("hi", encoding="utf-8")

    store.record(f1, title="A")
    time.sleep(0.01)
    store.record(f2, title="B")
    time.sleep(0.01)
    store.record(f1, title="A Updated")

    items = store.list_recent()
    assert [i.path for i in items] == [f1.resolve(), f2.resolve()]
    assert items[0].title == "A Updated"

    # Deleting f2 hides it when existing_only=True
    f2.unlink()
    assert [i.path for i in store.list_recent(existing_only=True)] == [f1.resolve()]
    assert len(store.list_recent(existing_only=False)) == 2

    assert store.remove(f1) is True
    store.clear()
    assert store.list_recent(existing_only=False) == []


def test_failed_open_and_failed_save_preserve_original_file_and_report_actionable_errors(
    tmp_path, monkeypatch
):
    ctrl = _make_controller(tmp_path)

    # Opening missing file
    missing = ctrl.open_document(tmp_path / "does_not_exist.html")
    assert missing.ok is False
    assert missing.error is not None
    assert "not found" in missing.error.headline.lower()
    assert ctrl.state == DocumentState.FAILED

    # Opening a directory
    folder_err = ctrl.open_document(tmp_path)
    assert folder_err.ok is False
    assert folder_err.error is not None
    assert "folder" in folder_err.error.headline.lower()

    # Failed save must NEVER overwrite existing file
    existing = tmp_path / "important.html"
    ctrl.new_document()
    ctrl.mark_edited(WriterDocument.from_plain_text("Original safe content"))
    assert ctrl.save_document(path=existing).ok is True
    original_bytes = existing.read_bytes()

    def failing_save(_doc, _path):
        cause = OSError(errno.ENOSPC, "No space left on device")
        raise AdapterError("Disk full") from cause

    monkeypatch.setattr(ctrl.registry, "save", failing_save)
    ctrl.mark_edited(WriterDocument.from_plain_text("New unsaved content"))
    failed = ctrl.save_document()
    assert failed.ok is False
    assert ctrl.state == DocumentState.FAILED
    assert failed.error is not None
    assert "disk space" in failed.error.headline.lower()
    assert existing.read_bytes() == original_bytes
    assert failed.backup_path is not None and failed.backup_path.is_file()

    # Permission error formatting
    perm_err = format_actionable_error(PermissionError("denied"), action="save", path=existing)
    assert "permission" in perm_err.headline.lower()
    assert "Save As" in perm_err.next_step

    # Missing recovery snapshot fails cleanly
    rec_fail = ctrl.recover_snapshot("nonexistent_id")
    assert rec_fail.ok is False
    assert rec_fail.error is not None


def test_create_backup_copy_handles_missing_file(tmp_path):
    assert create_backup_copy(tmp_path / "missing.txt", tmp_path / "backups") is None


def test_fast_gtk_buffer_extraction_correctness_and_speed():
    _, GdkPixbuf, Gtk, Pango = _load_writer_gtk3()
    blocks = [DocumentBlock(BlockType.HEADING_1, [TextRun("Fast Extraction Test")])]
    for i in range(40):
        blocks.append(
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun(f"Line {i}: "),
                    TextRun("bold ", TextStyle(bold=True)),
                    TextRun("italic ", TextStyle(italic=True)),
                    TextRun("underlined", TextStyle(underline=True)),
                    TextRun(" trailing text repeated for length. " * 2),
                ],
            )
        )
    blocks.append(DocumentBlock(BlockType.BULLET_LIST, [TextRun("Bullet item")]))
    doc = WriterDocument(blocks=blocks, metadata=DocumentMetadata(title="Perf"))

    buf = Gtk.TextBuffer()
    load_document_into_buffer(doc, buf, Gtk, Pango, GdkPixbuf)

    t0 = time.perf_counter()
    extracted = extract_document_from_buffer_fast(buf, "Perf")
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert len(extracted.blocks) == len(doc.blocks)
    assert extracted.blocks[0].block_type == BlockType.HEADING_1
    assert extracted.blocks[-1].block_type == BlockType.BULLET_LIST
    assert any(r.style.bold for r in extracted.blocks[1].runs)
    assert any(r.style.italic for r in extracted.blocks[1].runs)
    assert any(r.style.underline for r in extracted.blocks[1].runs)
    # Must be dramatically faster than the 101 ms naive per-character scan
    assert elapsed_ms < 50.0
