"""Comprehensive tests for search, desktop clipboard, DnD, Quick Access pinning, undo, sessions, and text previews."""

from __future__ import annotations

from pathlib import Path

from kali_ux.features.files import (
    ClipboardMode,
    ConflictPolicy,
    FakeFileOperationsBackend,
    FileItem,
    FilesWindowModel,
    GioFileOperationsBackend,
    GioHomeDataProvider,
    GioMetadataProvider,
    Location,
    OperationStatus,
    PinnedLocation,
    SortKey,
    ViewMode,
    decode_gnome_copied_files,
    decode_uri_list,
    encode_gnome_copied_files,
    encode_uri_list,
    filter_file_items,
    load_gtk_bookmarks,
    pin_location,
    read_safe_text_preview,
    reorder_pinned,
    resolve_drop_transfer,
    save_gtk_bookmarks,
    unpin_location,
)
from kali_ux.features.files.views import (
    FilesShellController,
    load_files_session,
    save_files_session,
)


def test_folder_scoped_live_search_per_tab() -> None:
    items = [
        FileItem(uri="file:///tmp/report.pdf", name="report.pdf", is_dir=False, mime_type="application/pdf"),
        FileItem(uri="file:///tmp/notes.txt", name="notes.txt", is_dir=False, mime_type="text/plain"),
        FileItem(uri="file:///tmp/Reports", name="Reports", is_dir=True, mime_type="inode/directory"),
    ]
    assert [i.name for i in filter_file_items(items, "rep")] == ["report.pdf", "Reports"]
    assert [i.name for i in filter_file_items(items, "pdf")] == ["report.pdf"]
    assert filter_file_items(items, "nonexistent") == []

    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None
    tab.navigate(Location.from_path("/tmp"))
    tab.set_items(items)
    tab.set_selection(["file:///tmp/notes.txt", "file:///tmp/report.pdf"])

    # Setting search prunes selection to matching visible items.
    visible = tab.set_search_query("report")
    assert [i.name for i in visible] == ["Reports", "report.pdf"]
    assert tab.selection == ["file:///tmp/report.pdf"]

    # Navigating clears search query.
    tab.navigate(Location.from_path("/var"))
    assert tab.search_query == ""


def test_desktop_clipboard_codecs_and_cross_app_paste() -> None:
    uris = ("file:///tmp/a.txt", "file:///tmp/b.txt")
    encoded = encode_gnome_copied_files(ClipboardMode.CUT, uris)
    assert encoded == "cut\nfile:///tmp/a.txt\nfile:///tmp/b.txt"
    assert decode_gnome_copied_files(encoded) == (ClipboardMode.CUT, uris)
    assert decode_gnome_copied_files("invalid\nfile:///tmp/a.txt") is None

    uri_list = encode_uri_list(uris)
    assert decode_uri_list("# comment\r\n" + uri_list) == uris

    # Simulate files copied in Thunar being pasted into Kali UX Files via bridge.
    class FakeDesktopBridge:
        def __init__(self) -> None:
            self.data: tuple[ClipboardMode, tuple[str, ...]] | None = None

        def publish(self, mode: ClipboardMode, published_uris) -> None:
            self.data = (mode, tuple(published_uris))

        def read(self):
            return self.data

    src = Location.from_path("/tmp/src")
    dst = Location.from_path("/tmp/dst")
    item = FileItem(uri="file:///tmp/src/from_thunar.txt", name="from_thunar.txt", is_dir=False)
    backend = FakeFileOperationsBackend(directories={src.uri: [item], dst.uri: []})
    bridge = FakeDesktopBridge()
    bridge.data = (ClipboardMode.COPY, (item.uri,))

    controller = FilesShellController(
        model=FilesWindowModel(),
        directory_loader=lambda uri, _h: backend.list_directory(uri),
        ops_backend=backend,
        clipboard_bridge=bridge,
    )
    controller.navigate_to(dst)
    assert controller.action_availability().can_paste is True
    assert controller.paste().status == OperationStatus.COMPLETED
    assert [i.name for i in backend.list_directory(dst.uri)] == ["from_thunar.txt"]


def test_drag_and_drop_resolution_and_transfer(tmp_path: Path) -> None:
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    f = src / "dragged.txt"
    f.write_text("payload", encoding="utf-8")

    src_uri = Location.from_path(src).uri
    dst_uri = Location.from_path(dst).uri
    f_uri = Location.from_path(f).uri

    # Dropping onto current parent as a move is a safe no-op; copy modifier allows it.
    assert resolve_drop_transfer([f_uri], src_uri, copy_requested=False) is None
    assert resolve_drop_transfer([f_uri], src_uri, copy_requested=True) == (
        ClipboardMode.COPY,
        (f_uri,),
    )
    assert resolve_drop_transfer([f_uri], dst_uri, copy_requested=False) == (
        ClipboardMode.CUT,
        (f_uri,),
    )

    controller = FilesShellController(
        model=FilesWindowModel(),
        ops_backend=GioFileOperationsBackend(),
    )
    controller.navigate_to(Location.from_path(src))
    res = controller.drop_uris_into_sync([f_uri], dst_uri, copy_requested=False)
    assert res.status == OperationStatus.COMPLETED
    assert not f.exists()
    assert (dst / "dragged.txt").read_text(encoding="utf-8") == "payload"

    # Undo reverses the move cleanly!
    assert controller.can_undo is True
    undo_res = controller.undo_last()
    assert undo_res.status == OperationStatus.COMPLETED
    assert f.exists()
    assert not (dst / "dragged.txt").exists()


def test_undo_rename_with_real_gio_backend(tmp_path: Path) -> None:
    f = tmp_path / "before.txt"
    f.write_text("content", encoding="utf-8")
    controller = FilesShellController(
        model=FilesWindowModel(),
        ops_backend=GioFileOperationsBackend(),
    )
    controller.navigate_to(Location.from_path(tmp_path))
    controller.model.active_tab.set_selection([Location.from_path(f).uri])  # type: ignore[union-attr]

    assert controller.rename_selected("after.txt").status == OperationStatus.COMPLETED
    assert (tmp_path / "after.txt").exists()
    assert not f.exists()

    assert controller.undo_last().status == OperationStatus.COMPLETED
    assert f.exists()
    assert not (tmp_path / "after.txt").exists()


def test_gtk_bookmarks_pin_unpin_reorder_and_home_merge(tmp_path: Path) -> None:
    bm_file = tmp_path / "bookmarks"
    proj = tmp_path / "Projects"
    proj.mkdir()
    labs = tmp_path / "Labs"
    labs.mkdir()

    bms = load_gtk_bookmarks(bm_file)
    assert bms == []
    bms = pin_location(bms, Location.from_path(proj))
    bms = pin_location(bms, Location.from_path(labs), label="My Labs")
    bms = reorder_pinned(bms, 1, 0)
    save_gtk_bookmarks(bms, bm_file)

    reloaded = load_gtk_bookmarks(bm_file)
    assert [(b.label, b.uri) for b in reloaded] == [
        ("My Labs", Location.from_path(labs).uri),
        ("Projects", Location.from_path(proj).uri),
    ]

    provider = GioHomeDataProvider(
        pinned=[PinnedLocation(label="Home (~)", uri=Location.from_path(tmp_path).uri, is_xdg_default=True)],
        bookmarks_path=bm_file,
    )
    snap = provider.load_snapshot()
    assert [p.label for p in snap.pinned] == ["Home (~)", "My Labs", "Projects"]

    bms = unpin_location(reloaded, Location.from_path(labs).uri)
    save_gtk_bookmarks(bms, bm_file)
    assert [b.label for b in load_gtk_bookmarks(bm_file)] == ["Projects"]


def test_tab_close_is_permanent_and_new_window_lands_on_home(tmp_path: Path) -> None:
    window = FilesWindowModel()
    t1 = window.active_tab
    assert t1 is not None
    t1.navigate(Location.from_path("/etc"))
    t1.view_mode = ViewMode.ICONS
    t1.sort_key = SortKey.SIZE

    dup = window.duplicate_tab(t1.tab_id)
    assert dup is not None
    assert dup.location == Location.from_path("/etc")
    assert dup.view_mode == ViewMode.ICONS
    assert dup.sort_key == SortKey.SIZE

    t3 = window.new_tab(Location.from_path("/var"), activate=True)
    assert window.close_tab(t3.tab_id) is False
    # Closing a tab closes it permanently (not queued for resurrection).
    assert window.closed_tabs == []
    assert window.reopen_closed_tab() is None

    # Opening a new window lands on Home while preserving UI preferences.
    window.show_hidden = True
    window.show_recent_on_home = False
    session_file = tmp_path / "files-session.json"
    save_files_session(window, session_file)
    restored = load_files_session(session_file)
    assert len(restored.tabs) == 1
    assert restored.active_tab is not None
    assert restored.active_tab.location == Location.home()
    assert restored.show_hidden is True
    assert restored.show_recent_on_home is False

    assert window.close_other_tabs(t1.tab_id) == 1
    assert len(window.tabs) == 1


def test_safe_bounded_text_preview_and_binary_rejection(tmp_path: Path) -> None:
    txt = tmp_path / "script.py"
    txt.write_text("\n".join(f"line {i}" for i in range(30)), encoding="utf-8")
    snippet = read_safe_text_preview(txt, max_lines=5)
    assert snippet is not None
    assert "line 0" in snippet
    assert snippet.endswith("…")

    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\x00\x01\x02\x03binary")
    assert read_safe_text_preview(binary) is None

    provider = GioMetadataProvider(thumbnail_cache_dir=tmp_path / "empty_cache")
    details = provider.get_details(Location.from_path(txt).uri)
    assert details is not None
    assert details.text_preview is not None
    assert "line 0" in details.text_preview
