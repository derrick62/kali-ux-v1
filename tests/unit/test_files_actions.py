"""Tests for Phase 6 file actions, clipboard, conflict handling, progress, and cancellation."""

from __future__ import annotations

from pathlib import Path

from gi.repository import Gio, GLib

from kali_ux.features.files import (
    ClipboardMode,
    ConflictPolicy,
    FakeFileOperationsBackend,
    FileClipboard,
    FileItem,
    FilesWindowModel,
    GioFileOperationsBackend,
    Location,
    OperationProgress,
    OperationResult,
    OperationStatus,
    TabLoadState,
    compute_action_availability,
    run_operation_async,
    unique_copy_name,
)
from kali_ux.features.files.views import FilesShellController


def test_action_availability_tracks_location_selection_clipboard_and_busy() -> None:
    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None
    clip = FileClipboard()

    # On virtual Home, all file mutation actions are disabled.
    home_avail = compute_action_availability(tab, clip)
    assert not any(
        (
            home_avail.can_create_folder,
            home_avail.can_rename,
            home_avail.can_cut,
            home_avail.can_copy,
            home_avail.can_paste,
            home_avail.can_trash,
        )
    )

    # In a ready directory with no selection: only Create Folder is enabled.
    tab.navigate(Location.from_path("/tmp/work"))
    tab.set_items(
        [
            FileItem(uri="file:///tmp/work/a.txt", name="a.txt", is_dir=False),
            FileItem(uri="file:///tmp/work/b.txt", name="b.txt", is_dir=False),
        ]
    )
    none_sel = compute_action_availability(tab, clip)
    assert none_sel.can_create_folder is True
    assert none_sel.can_rename is False
    assert none_sel.can_copy is False
    assert none_sel.can_paste is False

    # Single selection enables rename, cut, copy, trash.
    tab.set_selection(["file:///tmp/work/a.txt"])
    one_sel = compute_action_availability(tab, clip)
    assert one_sel.can_rename is True
    assert one_sel.can_cut is True
    assert one_sel.can_copy is True
    assert one_sel.can_trash is True

    # Multi-selection disables rename while keeping cut/copy/trash.
    tab.set_selection(["file:///tmp/work/a.txt", "file:///tmp/work/b.txt"])
    multi_sel = compute_action_availability(tab, clip)
    assert multi_sel.can_rename is False
    assert multi_sel.can_copy is True
    assert multi_sel.can_trash is True

    # Populated clipboard enables paste; busy disables all actions.
    clip.set_copy(["file:///tmp/work/a.txt"])
    assert compute_action_availability(tab, clip).can_paste is True
    assert compute_action_availability(tab, clip, busy=True).can_paste is False


def test_unique_copy_name_preserves_extensions_and_increments() -> None:
    existing = {"report.pdf", "report (copy).pdf"}
    assert unique_copy_name("report.pdf", existing) == "report (copy 2).pdf"
    assert unique_copy_name("folder", {"folder"}, is_dir=True) == "folder (copy)"
    assert unique_copy_name(".bashrc", {".bashrc"}) == ".bashrc (copy)"


def test_controller_file_actions_with_fake_backend() -> None:
    src = Location.from_path("/tmp/src")
    dst = Location.from_path("/tmp/dst")
    item_a = FileItem(uri="file:///tmp/src/a.txt", name="a.txt", is_dir=False, size=10)
    backend = FakeFileOperationsBackend(directories={src.uri: [item_a], dst.uri: []})

    controller = FilesShellController(
        model=FilesWindowModel(),
        directory_loader=lambda uri, _h: backend.list_directory(uri),
        ops_backend=backend,
    )
    controller.navigate_to(src)
    assert controller.create_folder("newdir").status == OperationStatus.COMPLETED
    assert any(i.name == "newdir" for i in controller.model.active_tab.items)  # type: ignore[union-attr]

    # Copy keeps clipboard intact after paste.
    controller.model.active_tab.set_selection([item_a.uri])  # type: ignore[union-attr]
    assert controller.copy_selected() is True
    assert controller.clipboard.mode == ClipboardMode.COPY

    controller.navigate_to(dst)
    assert controller.paste().status == OperationStatus.COMPLETED
    assert controller.clipboard.has_items is True

    # Second paste hits CONFLICT under ASK, succeeds under KEEP_BOTH.
    assert controller.paste(conflict=ConflictPolicy.ASK).status == OperationStatus.CONFLICT
    assert controller.paste(conflict=ConflictPolicy.KEEP_BOTH).status == OperationStatus.COMPLETED
    assert len(controller.model.active_tab.items) == 2  # type: ignore[union-attr]

    # Cut clears clipboard after successful move.
    controller.navigate_to(src)
    controller.model.active_tab.set_selection([item_a.uri])  # type: ignore[union-attr]
    assert controller.cut_selected() is True
    controller.navigate_to(dst)
    assert controller.paste(conflict=ConflictPolicy.REPLACE).status == OperationStatus.COMPLETED
    assert controller.clipboard.has_items is False

    # Rename and trash.
    target_uri = controller.model.active_tab.items[0].uri  # type: ignore[union-attr]
    controller.model.active_tab.set_selection([target_uri])  # type: ignore[union-attr]
    renamed = controller.rename_selected("renamed.txt")
    assert renamed.status == OperationStatus.COMPLETED
    controller.model.active_tab.set_selection(list(renamed.affected_uris))  # type: ignore[union-attr]
    trashed = controller.trash_selected()
    assert trashed.status == OperationStatus.COMPLETED
    assert renamed.affected_uris[0] in backend.trashed_uris


def test_gio_backend_create_rename_copy_move_conflicts_and_guards(tmp_path: Path) -> None:
    backend = GioFileOperationsBackend()
    src_dir = tmp_path / "src"
    dst_dir = tmp_path / "dst"
    src_dir.mkdir()
    dst_dir.mkdir()

    src_uri = Location.from_path(src_dir).uri
    dst_uri = Location.from_path(dst_dir).uri

    # Create folder + conflict + invalid names.
    assert backend.create_folder(src_uri, "sub").status == OperationStatus.COMPLETED
    assert (src_dir / "sub").is_dir()
    assert backend.create_folder(src_uri, "sub").status == OperationStatus.CONFLICT
    assert backend.create_folder(src_uri, "bad/name").status == OperationStatus.FAILED
    assert backend.create_folder(src_uri, "..").status == OperationStatus.FAILED

    # Populate sub/note.txt and copy directory recursively with progress.
    note = src_dir / "sub" / "note.txt"
    note.write_text("kali ux files", encoding="utf-8")
    progress_events: list[OperationProgress] = []

    sub_uri = Location.from_path(src_dir / "sub").uri
    copy_res = backend.copy([sub_uri], dst_uri, on_progress=progress_events.append)
    assert copy_res.status == OperationStatus.COMPLETED
    assert (dst_dir / "sub" / "note.txt").read_text(encoding="utf-8") == "kali ux files"
    assert len(progress_events) >= 1

    # Self/descendant guard refuses copying a folder into itself.
    assert backend.copy([sub_uri], sub_uri).status == OperationStatus.FAILED

    # Conflict policies on file copy.
    file_src = src_dir / "doc.txt"
    file_src.write_text("v1", encoding="utf-8")
    file_uri = Location.from_path(file_src).uri

    assert backend.copy([file_uri], dst_uri).status == OperationStatus.COMPLETED
    assert backend.copy([file_uri], dst_uri, conflict=ConflictPolicy.ASK).status == OperationStatus.CONFLICT
    assert backend.copy([file_uri], dst_uri, conflict=ConflictPolicy.SKIP).status == OperationStatus.COMPLETED
    assert backend.copy([file_uri], dst_uri, conflict=ConflictPolicy.KEEP_BOTH).status == OperationStatus.COMPLETED
    assert (dst_dir / "doc (copy).txt").exists()

    file_src.write_text("v2", encoding="utf-8")
    assert backend.copy([file_uri], dst_uri, conflict=ConflictPolicy.REPLACE).status == OperationStatus.COMPLETED
    assert (dst_dir / "doc.txt").read_text(encoding="utf-8") == "v2"

    # Rename file + conflict check.
    renamed = backend.rename(file_uri, "moved_me.txt")
    assert renamed.status == OperationStatus.COMPLETED
    assert (src_dir / "moved_me.txt").exists()

    # Move file to dst.
    moved = backend.move(list(renamed.affected_uris), dst_uri)
    assert moved.status == OperationStatus.COMPLETED
    assert not (src_dir / "moved_me.txt").exists()
    assert (dst_dir / "moved_me.txt").exists()


def test_gio_backend_cancellation_and_async_worker(tmp_path: Path) -> None:
    backend = GioFileOperationsBackend()
    src_dir = tmp_path / "src"
    dst_dir = tmp_path / "dst"
    src_dir.mkdir()
    dst_dir.mkdir()
    f = src_dir / "item.txt"
    f.write_text("data", encoding="utf-8")

    # Pre-cancelled Gio.Cancellable returns CANCELLED immediately without copying.
    cancel = Gio.Cancellable()
    cancel.cancel()
    res = backend.copy([Location.from_path(f).uri], Location.from_path(dst_dir).uri, cancellable=cancel)
    assert res.status == OperationStatus.CANCELLED
    assert not (dst_dir / "item.txt").exists()

    # Async worker marshals completion back to GLib.MainLoop.
    loop = GLib.MainLoop()
    results: list[OperationResult] = []

    def _done(result: OperationResult) -> None:
        results.append(result)
        loop.quit()

    timeout_id = GLib.timeout_add(3000, lambda: (loop.quit(), False)[1])
    run_operation_async(
        lambda c, prog: backend.copy(
            [Location.from_path(f).uri],
            Location.from_path(dst_dir).uri,
            cancellable=c,
            on_progress=prog,
        ),
        on_complete=_done,
    )
    loop.run()
    GLib.source_remove(timeout_id)

    assert len(results) == 1
    assert results[0].status == OperationStatus.COMPLETED
    assert (dst_dir / "item.txt").read_text(encoding="utf-8") == "data"
