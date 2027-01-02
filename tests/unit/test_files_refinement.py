"""Tests for Phase 7 visual refinement, sorting, Details metadata, thumbnails, and fallback."""

from __future__ import annotations

import hashlib
from pathlib import Path

from kali_ux.design.tokens import DesignTokens
from kali_ux.features.files import (
    FallbackTarget,
    FileItem,
    FilesWindowModel,
    GioMetadataProvider,
    Location,
    SortKey,
    ViewMode,
    format_unix_mode,
    freedesktop_thumbnail_path,
    sort_file_items,
)
from kali_ux.features.files.views import FilesShellController, build_files_css


def test_sorting_keeps_folders_before_files_for_all_keys() -> None:
    items = [
        FileItem(uri="file:///tmp/b.txt", name="b.txt", is_dir=False, size=50, modified_ts=200.0, mime_type="text/plain"),
        FileItem(uri="file:///tmp/a.pdf", name="a.pdf", is_dir=False, size=500, modified_ts=100.0, mime_type="application/pdf"),
        FileItem(uri="file:///tmp/zdir", name="zdir", is_dir=True, size=0, modified_ts=300.0, mime_type="inode/directory"),
        FileItem(uri="file:///tmp/adir", name="adir", is_dir=True, size=0, modified_ts=150.0, mime_type="inode/directory"),
    ]

    by_name = sort_file_items(items, sort_key=SortKey.NAME)
    assert [i.name for i in by_name] == ["adir", "zdir", "a.pdf", "b.txt"]

    by_size_desc = sort_file_items(items, sort_key=SortKey.SIZE, descending=True)
    assert [i.is_dir for i in by_size_desc[:2]] == [True, True]
    assert [i.name for i in by_size_desc[2:]] == ["a.pdf", "b.txt"]

    by_mtime_desc = sort_file_items(items, sort_key=SortKey.MODIFIED, descending=True)
    assert [i.name for i in by_mtime_desc] == ["zdir", "adir", "b.txt", "a.pdf"]

    by_type = sort_file_items(items, sort_key=SortKey.TYPE)
    assert [i.name for i in by_type[2:]] == ["a.pdf", "b.txt"]


def test_freedesktop_thumbnail_lookup_and_gio_metadata(tmp_path: Path) -> None:
    sample = tmp_path / "photo.png"
    sample.write_bytes(b"\x89PNG\r\n\x1a\n")
    uri = Location.from_path(sample).uri

    cache = tmp_path / "thumb_cache"
    digest = hashlib.md5(uri.encode("utf-8"), usedforsecurity=False).hexdigest()
    assert freedesktop_thumbnail_path(uri, cache_dir=cache) is None

    normal = cache / "normal" / f"{digest}.png"
    normal.parent.mkdir(parents=True)
    normal.write_bytes(b"png")
    assert freedesktop_thumbnail_path(uri, cache_dir=cache) == normal

    # Large bucket is preferred over normal when both exist.
    large = cache / "large" / f"{digest}.png"
    large.parent.mkdir(parents=True)
    large.write_bytes(b"png")
    assert freedesktop_thumbnail_path(uri, cache_dir=cache) == large

    provider = GioMetadataProvider(thumbnail_cache_dir=cache)
    details = provider.get_details(uri)
    assert details is not None
    assert details.name == "photo.png"
    assert details.size == 8
    assert details.permissions is not None and details.permissions.startswith("-")
    assert details.thumbnail_path == str(large)

    assert format_unix_mode(0o100644) == "-rw-r--r--"
    assert format_unix_mode(None) is None


def test_controller_view_mode_sort_details_and_native_fallback(tmp_path: Path) -> None:
    f1 = tmp_path / "alpha.txt"
    f1.write_text("abc", encoding="utf-8")
    f2 = tmp_path / "beta.txt"
    f2.write_text("abcdef", encoding="utf-8")

    launched: list[tuple[str, str | None]] = []

    def fake_launcher(uri: str, target: FallbackTarget | None):
        launched.append((uri, target.desktop_id if target else None))
        return True, None

    thunar = FallbackTarget(desktop_id="thunar.desktop", display_name="Thunar", executable="thunar")
    controller = FilesShellController(
        model=FilesWindowModel(),
        fallback_target=thunar,
        fallback_launcher=fake_launcher,
    )
    controller.navigate_to(Location.from_path(tmp_path))

    # View mode switches cleanly between LIST (default) and ICONS.
    assert controller.model.active_tab is not None
    assert controller.model.active_tab.view_mode == ViewMode.LIST
    controller.set_view_mode(ViewMode.ICONS)
    assert controller.model.active_tab.view_mode == ViewMode.ICONS

    # Sort toggles direction when clicking active key again.
    controller.set_sort(SortKey.SIZE, descending=True)
    assert [i.name for i in controller.model.active_tab.items] == ["beta.txt", "alpha.txt"]
    controller.set_sort(SortKey.SIZE)
    assert [i.name for i in controller.model.active_tab.items] == ["alpha.txt", "beta.txt"]

    # Preview pane starts off and toggles cleanly; Details fetches metadata for 1 selected item.
    assert controller.model.preview_pane_visible is False
    assert controller.toggle_preview_pane() is True
    controller.model.active_tab.set_selection([Location.from_path(f1).uri])
    details = controller.active_single_details()
    assert details is not None and details.name == "alpha.txt"

    # Native fallback delegates explicitly to configured target.
    ok, err = controller.open_in_native_fallback()
    assert ok is True and err is None
    assert launched == [(Location.from_path(tmp_path).uri, "thunar.desktop")]


def test_css_supports_focus_indicators_and_reduced_motion() -> None:
    normal_css = build_files_css(DesignTokens(reduced_motion=False))
    assert ":focus" in normal_css
    assert ".files-command-bar" in normal_css
    assert ".files-details-pane" in normal_css
    assert "transition: background-color" in normal_css

    reduced_css = build_files_css(DesignTokens(reduced_motion=True))
    assert "transition: none;" in reduced_css


def test_remote_file_uri_preserves_host_authority_and_tab_id_reorder() -> None:
    remote = Location.from_uri("file://fileserver/share/docs")
    assert remote.uri == "file://fileserver/share/docs"
    assert remote.posix_path is None
    assert remote.is_virtual is True
    assert remote.label == "docs"

    localhost_loc = Location.from_uri("file://localhost/tmp")
    assert localhost_loc.posix_path == "/tmp"
    assert localhost_loc.is_virtual is False

    window = FilesWindowModel()
    t1 = window.active_tab
    assert t1 is not None
    t2 = window.new_tab(Location.from_path("/etc"), activate=False)
    t3 = window.new_tab(Location.from_path("/var"), activate=False)

    assert window.reorder_tab_by_id(t3.tab_id, t1.tab_id) is True
    assert [t.tab_id for t in window.tabs] == [t3.tab_id, t1.tab_id, t2.tab_id]
    assert window.reorder_tab_by_id("tab-missing", t1.tab_id) is False


def test_open_file_uri_handles_false_return_from_gio(monkeypatch) -> None:
    from gi.repository import Gio

    from kali_ux.features.files.gio_backend import open_file_uri

    monkeypatch.setattr(Gio.AppInfo, "launch_default_for_uri", lambda _uri, _ctx: False)
    res = open_file_uri("file:///tmp/sample.txt")
    assert res.ok is False
    assert res.error_message is not None


def test_controller_async_create_folder_and_rename(tmp_path: Path) -> None:
    from gi.repository import GLib

    from kali_ux.features.files import OperationResult, OperationStatus

    controller = FilesShellController(model=FilesWindowModel())
    controller.navigate_to(Location.from_path(tmp_path))

    loop = GLib.MainLoop()
    created_results: list[OperationResult] = []
    timeout_id = GLib.timeout_add(3000, lambda: (loop.quit(), False)[1])
    controller.create_folder_async(
        "async_dir",
        on_done=lambda r: (created_results.append(r), loop.quit()),
    )
    loop.run()
    GLib.source_remove(timeout_id)

    assert len(created_results) == 1
    assert created_results[0].status == OperationStatus.COMPLETED
    assert (tmp_path / "async_dir").is_dir()

    # Select the created folder and rename it asynchronously.
    controller.model.active_tab.set_selection(list(created_results[0].affected_uris))  # type: ignore[union-attr]
    loop2 = GLib.MainLoop()
    renamed_results: list[OperationResult] = []
    timeout_id2 = GLib.timeout_add(3000, lambda: (loop2.quit(), False)[1])
    controller.rename_selected_async(
        "renamed_async_dir",
        on_done=lambda r: (renamed_results.append(r), loop2.quit()),
    )
    loop2.run()
    GLib.source_remove(timeout_id2)

    assert len(renamed_results) == 1
    assert renamed_results[0].status == OperationStatus.COMPLETED
    assert (tmp_path / "renamed_async_dir").is_dir()


def test_files_desktop_entry_present_and_non_invasive() -> None:
    desktop_file = Path(__file__).resolve().parents[2] / "packaging" / "kali-ux-files.desktop"
    assert desktop_file.is_file()
    content = desktop_file.read_text(encoding="utf-8")
    assert "Exec=kali-ux files %U" in content
    assert "StartupWMClass=kali-ux-files" in content
    # Must not claim inode/directory in mimeinfo.cache (alphabetically before thunar.desktop).
    assert "MimeType=inode/directory;" not in content


def test_startup_location_parsing_handles_uris_and_multiple_tabs(tmp_path: Path) -> None:
    from kali_ux.features.files.views import build_initial_window_model, parse_startup_location

    spaced = tmp_path / "My Folder"
    spaced.mkdir()
    spaced_uri = Location.from_path(spaced).uri

    assert parse_startup_location(spaced_uri) == Location.from_path(spaced)
    assert parse_startup_location("file://fileserver/share").uri == "file://fileserver/share"
    assert parse_startup_location("kali-ux://home") == Location.home()

    model = build_initial_window_model([spaced_uri, str(tmp_path), "file://fileserver/share"])
    assert len(model.tabs) == 3
    assert model.active_tab is model.tabs[0]
    assert model.tabs[0].location == Location.from_path(spaced)
    assert model.tabs[1].location == Location.from_path(tmp_path)
    assert model.tabs[2].location.uri == "file://fileserver/share"


def test_resolve_mime_gicon_returns_distinct_themed_icons() -> None:
    from kali_ux.features.files import resolve_mime_gicon

    folder_icon = resolve_mime_gicon("inode/directory", is_dir=True)
    pdf_icon = resolve_mime_gicon("application/pdf", is_dir=False)
    py_icon = resolve_mime_gicon("text/x-python", is_dir=False)
    img_icon = resolve_mime_gicon("image/png", is_dir=False)

    assert folder_icon.to_string() != pdf_icon.to_string()
    assert pdf_icon.to_string() != img_icon.to_string()
    assert py_icon.to_string() is not None
