"""Tests for edge-case UX polish: zoom, Trash availability, same-folder copy, stem selection, type-ahead, permanent delete, and symlink metadata."""

from __future__ import annotations

from pathlib import Path

from kali_ux.features.files import (
    TRASH_URI,
    ClipboardMode,
    FileClipboard,
    FileItem,
    FilesWindowModel,
    GioFileOperationsBackend,
    GioMetadataProvider,
    IconZoom,
    Location,
    OperationStatus,
    compute_action_availability,
    find_type_ahead_index,
    is_same_folder_copy,
    open_terminal_at,
    rename_stem_selection_end,
)
from kali_ux.features.files.views import (
    FilesShellController,
    load_files_session,
    load_files_session_raw,
    save_files_session,
)


def test_rename_stem_selection_and_type_ahead() -> None:
    assert rename_stem_selection_end("report.final.pdf", is_dir=False) == 12
    assert rename_stem_selection_end("README", is_dir=False) == 6
    assert rename_stem_selection_end(".bashrc", is_dir=False) == 7
    assert rename_stem_selection_end("release.v1", is_dir=True) == 10

    items = [
        FileItem(uri="file:///tmp/alpha", name="alpha", is_dir=True),
        FileItem(uri="file:///tmp/Docs", name="Docs", is_dir=True),
        FileItem(uri="file:///tmp/Downloads", name="Downloads", is_dir=True),
    ]
    assert find_type_ahead_index(items, "do") == 1
    assert find_type_ahead_index(items, "dow") == 2
    assert find_type_ahead_index(items, "zzz") is None
    assert find_type_ahead_index(items, "") is None


def test_tab_number_jump_icon_zoom_and_session_geometry(tmp_path: Path) -> None:
    window = FilesWindowModel()
    t1 = window.active_tab
    assert t1 is not None
    t2 = window.new_tab(Location.from_path("/etc"), activate=False)
    t3 = window.new_tab(Location.from_path("/var"), activate=False)

    assert window.activate_tab_number(2) is t2
    assert window.activate_tab_number(9) is t3  # Ctrl+9 jumps to last tab
    assert window.activate_tab_number(1) is t1
    assert window.activate_tab_number(5) is None

    assert window.icon_zoom == IconZoom.MEDIUM
    assert window.zoom_icons(1) == IconZoom.LARGE
    assert window.zoom_icons(1) == IconZoom.LARGE  # Clamps at LARGE
    assert window.zoom_icons(-1) == IconZoom.MEDIUM
    assert window.zoom_icons(-1) == IconZoom.SMALL

    session_file = tmp_path / "files-session.json"
    geom = {"x": 100, "y": 80, "width": 1100, "height": 700, "maximized": False}
    save_files_session(window, session_file, window_geometry=geom)

    restored = load_files_session(session_file)
    assert restored.icon_zoom == IconZoom.SMALL
    raw = load_files_session_raw(session_file)
    assert raw.get("window") == geom


def test_same_folder_copy_paste_duplicates_without_conflict(tmp_path: Path) -> None:
    f = tmp_path / "notes.txt"
    f.write_text("hello", encoding="utf-8")
    folder_uri = Location.from_path(tmp_path).uri
    file_uri = Location.from_path(f).uri

    assert is_same_folder_copy(ClipboardMode.COPY, [file_uri], folder_uri) is True
    assert is_same_folder_copy(ClipboardMode.CUT, [file_uri], folder_uri) is False

    controller = FilesShellController(
        model=FilesWindowModel(),
        ops_backend=GioFileOperationsBackend(),
    )
    controller.navigate_to(Location.from_path(tmp_path))
    controller.model.active_tab.set_selection([file_uri])  # type: ignore[union-attr]
    assert controller.copy_selected() is True
    assert controller.status_notice == "Copied 1 item"

    # Pasting into the exact same folder automatically duplicates as 'notes (copy).txt'.
    res = controller.paste()
    assert res.status == OperationStatus.COMPLETED
    assert (tmp_path / "notes (copy).txt").read_text(encoding="utf-8") == "hello"


def test_trash_availability_permanent_delete_symlink_and_terminal_guard(tmp_path: Path) -> None:
    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None
    tab.navigate(Location.trash())
    tab.set_items([FileItem(uri="trash:///old.txt", name="old.txt", is_dir=False)])

    empty_sel_avail = compute_action_availability(tab, FileClipboard())
    assert empty_sel_avail.can_empty_trash is True
    assert empty_sel_avail.can_restore_from_trash is False
    assert empty_sel_avail.can_create_folder is False

    tab.set_selection(["trash:///old.txt"])
    sel_avail = compute_action_availability(tab, FileClipboard())
    assert sel_avail.can_restore_from_trash is True
    assert sel_avail.can_permanent_delete is True

    # Symlink target reported by GioMetadataProvider.
    real_file = tmp_path / "target.txt"
    real_file.write_text("data", encoding="utf-8")
    link_file = tmp_path / "link.txt"
    link_file.symlink_to(real_file)
    details = GioMetadataProvider(thumbnail_cache_dir=tmp_path).get_details(
        Location.from_path(link_file).uri
    )
    assert details is not None
    assert details.symlink_target == str(real_file)

    # Permanent delete removes files and directories recursively.
    doomed = tmp_path / "doomed_dir"
    doomed.mkdir()
    (doomed / "inner.txt").write_text("bye", encoding="utf-8")
    backend = GioFileOperationsBackend()
    del_res = backend.delete_permanently([Location.from_path(doomed).uri])
    assert del_res.status == OperationStatus.COMPLETED
    assert not doomed.exists()

    # Open terminal rejects virtual URIs cleanly.
    ok, err = open_terminal_at(TRASH_URI)
    assert ok is False
    assert err is not None


def test_show_recent_on_home_toggle_and_session_persistence(tmp_path: Path) -> None:
    controller = FilesShellController(model=FilesWindowModel())
    assert controller.model.show_recent_on_home is True

    assert controller.set_show_recent_on_home(False, persist_config=False) is False
    assert controller.model.show_recent_on_home is False
    assert controller.status_notice == "Recent files hidden on Home"

    session_file = tmp_path / "files-session.json"
    save_files_session(controller.model, session_file)
    restored = load_files_session(session_file)
    assert restored.show_recent_on_home is False

    assert controller.set_show_recent_on_home(True, persist_config=False) is True
    assert controller.model.show_recent_on_home is True


def test_transfer_progress_formatting_and_aligned_theme_css() -> None:
    from kali_ux.features.files import (
        OperationProgress,
        format_eta,
        format_transfer_rate,
        format_transfer_summary,
    )
    from kali_ux.features.files.views import build_files_css

    assert format_eta(None) == ""
    assert format_eta(0.4) == "<1s left"
    assert format_eta(12) == "~12s left"
    assert format_eta(130) == "~2m 10s left"
    assert format_transfer_rate(50 * 1024 * 1024) == "50.0 MB/s"

    prog = OperationProgress(
        operation="copy",
        current_index=1,
        total_items=2,
        current_name="kali.iso",
        bytes_done=50 * 1024 * 1024,
        bytes_total=100 * 1024 * 1024,
        bytes_per_second=25 * 1024 * 1024,
        eta_seconds=2.0,
    )
    summary = format_transfer_summary(prog)
    assert "50%" in summary
    assert "50.0 MB / 100.0 MB" in summary
    assert "25.0 MB/s" in summary
    assert "~2s left" in summary

    css = build_files_css()
    assert ".files-transfer-card" in css
    assert ".files-transfer-bar" in css
    assert ".files-listbox row:selected" in css
    assert ".files-flowbox flowboxchild:selected" in css
    assert "shade(@theme_bg_color, 0.94)" in css


def test_create_file_duplicate_and_open_with_helpers(tmp_path: Path) -> None:
    from kali_ux.features.files import list_apps_for_mime, open_file_with_app

    backend = GioFileOperationsBackend()
    dir_uri = Location.from_path(tmp_path).uri

    created = backend.create_file(dir_uri, "hello.txt")
    assert created.status == OperationStatus.COMPLETED
    assert (tmp_path / "hello.txt").is_file()
    assert backend.create_file(dir_uri, "hello.txt").status == OperationStatus.CONFLICT
    assert backend.create_file(dir_uri, "bad/name.txt").status == OperationStatus.FAILED

    controller = FilesShellController(model=FilesWindowModel(), ops_backend=backend)
    controller.navigate_to(Location.from_path(tmp_path))
    controller.model.active_tab.set_selection(list(created.affected_uris))  # type: ignore[union-attr]
    dup = controller.duplicate_selected()
    assert dup.status == OperationStatus.COMPLETED
    assert (tmp_path / "hello (copy).txt").is_file()

    # Open-with helper degrades cleanly for missing app IDs and returns AppChoice objects with icons.
    from kali_ux.features.files import (
        AppChoice,
        get_app_gicon,
        get_default_app_for_mime,
        list_all_desktop_apps,
        set_default_app_for_mime,
    )

    apps = list_apps_for_mime("text/plain")
    assert isinstance(apps, list)
    assert all(isinstance(a, AppChoice) for a in apps)
    all_apps = list_all_desktop_apps()
    assert isinstance(all_apps, list)
    assert all(isinstance(a, AppChoice) for a in all_apps)
    assert get_app_gicon("nonexistent-app-xyz.desktop") is None
    assert get_default_app_for_mime("") is None
    ok, msg = set_default_app_for_mime("video/mp4", "nonexistent-app-xyz.desktop")
    assert ok is False
    assert "not installed" in msg.lower()
    missing = open_file_with_app(created.affected_uris[0], "nonexistent-app-xyz.desktop")
    assert missing.ok is False
    assert missing.error_message is not None


def test_back_and_up_restore_scroll_and_auto_select_exited_folder() -> None:
    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None

    parent = Location.from_path("/tmp/projects")
    child = Location.from_path("/tmp/projects/kali-ux")
    grandchild = Location.from_path("/tmp/projects/kali-ux/src")

    tab.navigate(parent)
    tab.scroll_offset = 420.0
    tab.navigate(child)
    assert tab.scroll_positions[parent.uri] == 420.0

    # Going Back restores parent's scroll offset AND sets pending_focus_uri to child.
    assert tab.go_back() is True
    assert tab.location == parent
    assert tab.scroll_offset == 420.0
    assert tab.pending_focus_uri == child.uri

    # When parent's items load, child is automatically selected.
    tab.set_items(
        [
            FileItem(uri="file:///tmp/projects/alpha", name="alpha", is_dir=True),
            FileItem(uri=child.uri, name="kali-ux", is_dir=True),
        ]
    )
    assert tab.selection == [child.uri]

    # Navigating from grandchild straight to parent (e.g. breadcrumb click) also highlights child!
    tab.navigate(grandchild)
    tab.navigate(parent)
    assert tab.pending_focus_uri == child.uri
