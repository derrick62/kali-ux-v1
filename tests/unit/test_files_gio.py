"""Tests for Phase 5 async GIO directory loading, cancellation, XBEL parsing, and file opening."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from gi.repository import GLib

from kali_ux.features.files.gio_backend import (
    DirectoryLoadResult,
    OpenFileResult,
    describe_mime_type,
    discover_gio_volumes,
    enumerate_directory_async,
    parse_recently_used_xbel,
)
from kali_ux.features.files.model import FileItem, FilesWindowModel, Location, TabLoadState
from kali_ux.features.files.views import FilesShellController


def _run_async_enumerate(uri: str, *, show_hidden: bool = False) -> DirectoryLoadResult:
    loop = GLib.MainLoop()
    results: list[DirectoryLoadResult] = []

    def _done(res: DirectoryLoadResult) -> None:
        results.append(res)
        loop.quit()

    def _timeout() -> bool:
        loop.quit()
        return False

    timeout_id = GLib.timeout_add(3000, _timeout)
    enumerate_directory_async(uri, show_hidden=show_hidden, on_complete=_done)
    loop.run()
    GLib.source_remove(timeout_id)
    assert len(results) == 1
    return results[0]


def test_gio_async_enumerate_lists_dirs_files_symlinks_and_hidden(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    target = tmp_path / "notes.txt"
    target.write_text("hello gio", encoding="utf-8")
    (tmp_path / ".hidden").write_text("secret", encoding="utf-8")
    (tmp_path / "link.txt").symlink_to(target)

    uri = Location.from_path(tmp_path).uri
    visible = _run_async_enumerate(uri, show_hidden=False)
    assert visible.state == TabLoadState.READY
    assert [i.name for i in visible.items] == ["docs", "link.txt", "notes.txt"]
    assert visible.items[0].is_dir is True
    assert visible.items[1].is_symlink is True
    assert visible.items[2].size == 9
    assert visible.items[2].modified_ts is not None

    all_res = _run_async_enumerate(uri, show_hidden=True)
    assert [i.name for i in all_res.items] == ["docs", ".hidden", "link.txt", "notes.txt"]


def test_gio_async_enumerate_handles_empty_missing_and_inaccessible(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    empty_res = _run_async_enumerate(Location.from_path(empty).uri)
    assert empty_res.state == TabLoadState.EMPTY
    assert empty_res.items == ()

    missing_res = _run_async_enumerate(Location.from_path(tmp_path / "gone").uri)
    assert missing_res.state == TabLoadState.DISAPPEARED
    assert missing_res.error_message

    if os.geteuid() != 0:
        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0o000)
        try:
            denied_res = _run_async_enumerate(Location.from_path(locked).uri)
            assert denied_res.state == TabLoadState.INACCESSIBLE
            assert denied_res.error_message
        finally:
            locked.chmod(0o755)


def test_controller_async_load_cancels_previous_and_ignores_stale_results() -> None:
    callbacks: list[tuple[str, object, object]] = []

    class FakeCancellable:
        def __init__(self) -> None:
            self.cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

    def fake_async_loader(uri: str, *, show_hidden: bool, on_complete):
        c = FakeCancellable()
        callbacks.append((uri, c, on_complete))
        return c

    controller = FilesShellController(
        model=FilesWindowModel(),
        async_loader=fake_async_loader,
    )
    dir_a = Location.from_path("/tmp/a")
    dir_b = Location.from_path("/tmp/b")

    controller.navigate_to(dir_a)
    assert controller.model.active_tab is not None
    assert controller.model.active_tab.load_state == TabLoadState.LOADING
    assert len(callbacks) == 1
    first_uri, first_cancel, first_cb = callbacks[0]

    # Navigating to dir_b cancels dir_a's in-flight load.
    controller.navigate_to(dir_b)
    assert first_cancel.cancelled is True  # type: ignore[attr-defined]
    assert len(callbacks) == 2
    second_uri, _second_cancel, second_cb = callbacks[1]

    # Stale callback from dir_a is ignored.
    first_cb(
        DirectoryLoadResult(
            uri=first_uri,
            state=TabLoadState.READY,
            items=(FileItem(uri="file:///tmp/a/old.txt", name="old.txt", is_dir=False),),
        )
    )
    assert controller.model.active_tab.location == dir_b
    assert controller.model.active_tab.load_state == TabLoadState.LOADING

    # Fresh callback for dir_b populates the active tab.
    second_cb(
        DirectoryLoadResult(
            uri=second_uri,
            state=TabLoadState.READY,
            items=(FileItem(uri="file:///tmp/b/new.txt", name="new.txt", is_dir=False),),
        )
    )
    assert controller.model.active_tab.load_state == TabLoadState.READY
    assert [i.name for i in controller.model.active_tab.items] == ["new.txt"]


def test_controller_open_file_and_disappeared_location() -> None:
    opened: list[str] = []

    def fake_opener(uri: str) -> OpenFileResult:
        opened.append(uri)
        if uri.endswith(".unknown"):
            return OpenFileResult(uri=uri, ok=False, error_message="No default app")
        return OpenFileResult(uri=uri, ok=True)

    controller = FilesShellController(
        model=FilesWindowModel(),
        directory_loader=lambda _uri, _hidden: [],
        file_opener=fake_opener,
    )

    ok_res = controller.open_file("file:///tmp/doc.pdf")
    assert ok_res.ok is True
    assert controller.transient_error is None
    assert opened == ["file:///tmp/doc.pdf"]

    fail_res = controller.open_file("file:///tmp/foo.unknown")
    assert fail_res.ok is False
    assert controller.transient_error == "No default app"

    controller.navigate_to(Location.from_path("/tmp/ephemeral"))
    controller.mark_active_disappeared()
    assert controller.model.active_tab is not None
    assert controller.model.active_tab.load_state == TabLoadState.DISAPPEARED


def test_parse_recently_used_xbel_and_volumes(tmp_path: Path) -> None:
    # Missing file degrades cleanly.
    items, available = parse_recently_used_xbel(tmp_path / "missing.xbel")
    assert items == []
    assert available is False

    # Valid XBEL filters out deleted local targets and orders by recency.
    existing = tmp_path / "report.pdf"
    existing.write_bytes(b"%PDF-1.4")
    xbel = tmp_path / "recently-used.xbel"
    xbel.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<xbel version="1.0" xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info">
  <bookmark href="{Location.from_path(existing).uri}" modified="2026-12-27T12:00:00Z">
    <info><metadata owner="http://freedesktop.org"><mime:mime-type type="application/pdf"/></metadata></info>
  </bookmark>
  <bookmark href="file:///nonexistent/deleted.txt" modified="2026-12-27T13:00:00Z"/>
</xbel>
""",
        encoding="utf-8",
    )
    items, available = parse_recently_used_xbel(xbel)
    assert available is True
    assert len(items) == 1
    assert items[0].name == "report.pdf"
    assert items[0].mime_type == "application/pdf"

    # Malformed XML degrades cleanly.
    bad = tmp_path / "bad.xbel"
    bad.write_text("<xbel><unclosed>", encoding="utf-8")
    assert parse_recently_used_xbel(bad) == ([], False)

    # Volumes always include root File System.
    volumes = discover_gio_volumes()
    assert any(v.uri == "file:///" for v in volumes)
    assert describe_mime_type("inode/directory", is_dir=True) == "Folder"
