"""Unit tests for Kali UX Files pure models, fake backends, and product contracts."""

from __future__ import annotations

import pytest

from kali_ux.features.files import (
    HOME_URI,
    AddressBarMode,
    ConflictPolicy,
    FakeFileOperationsBackend,
    FakeHomeDataProvider,
    FakeMetadataProvider,
    FallbackTarget,
    FileItem,
    FilesWindowModel,
    ItemDetails,
    Location,
    OperationStatus,
    PinnedLocation,
    RecentItem,
    TabLoadState,
    ViewMode,
    VolumeInfo,
    resolve_native_fallback,
    summarize_selection,
)


def test_window_defaults_match_resolved_product_decisions() -> None:
    window = FilesWindowModel()

    assert len(window.tabs) == 1
    assert window.active_tab is not None
    assert window.active_tab.location == Location.home()
    assert window.active_tab.view_mode == ViewMode.LIST
    assert window.preview_pane_visible is False
    assert window.should_close_window is False

    # Toggling preview pane flips state cleanly.
    assert window.toggle_preview_pane() is True
    assert window.preview_pane_visible is True


def test_new_tab_opens_home_and_closing_last_tab_closes_window() -> None:
    window = FilesWindowModel()
    first = window.active_tab
    assert first is not None
    first.navigate(Location.from_path("/etc"))

    second = window.new_tab()
    assert second.location == Location.home()
    assert second.view_mode == ViewMode.LIST
    assert window.active_tab is second

    # Closing one of two tabs keeps window open and activates remaining tab.
    assert window.close_tab(second.tab_id) is False
    assert window.should_close_window is False
    assert window.active_tab is first

    # Closing the last tab signals window close.
    assert window.close_tab(first.tab_id) is True
    assert window.should_close_window is True
    assert window.active_tab is None
    assert window.tabs == []


def test_tabs_maintain_independent_history_and_selection() -> None:
    window = FilesWindowModel()
    tab1 = window.active_tab
    assert tab1 is not None

    docs = Location.from_path("/home/derick/Documents")
    notes = Location.from_path("/home/derick/Documents/notes")
    tab1.navigate(docs)
    tab1.navigate(notes)
    tab1.set_items(
        [
            FileItem(uri="file:///home/derick/Documents/notes/a.txt", name="a.txt", is_dir=False),
            FileItem(uri="file:///home/derick/Documents/notes/b.txt", name="b.txt", is_dir=False),
        ]
    )
    tab1.set_selection(["file:///home/derick/Documents/notes/a.txt"])

    # Middle-click opens directory in a background tab without disturbing tab1.
    tab2 = window.open_directory_in_new_tab(Location.from_path("/tmp"), activate=False)
    assert window.active_tab is tab1
    assert tab2.location == Location.from_path("/tmp")
    assert tab2.selection == []

    # Switching to tab2 and navigating does not affect tab1.
    window.activate_tab(tab2.tab_id)
    tab2.navigate(Location.from_path("/var"))
    assert tab1.location == notes
    assert tab1.selection == ["file:///home/derick/Documents/notes/a.txt"]
    assert tab1.can_go_back is True
    assert tab2.location == Location.from_path("/var")


def test_tab_cycling_and_reordering() -> None:
    window = FilesWindowModel()
    t1 = window.active_tab
    assert t1 is not None
    t2 = window.new_tab(Location.from_path("/etc"), activate=False)
    t3 = window.new_tab(Location.from_path("/var"), activate=False)

    assert [t.tab_id for t in window.tabs] == [t1.tab_id, t2.tab_id, t3.tab_id]

    assert window.next_tab() is t2
    assert window.next_tab() is t3
    assert window.next_tab() is t1
    assert window.previous_tab() is t3

    # Reorder keeps active tab identity intact.
    window.reorder_tab(2, 0)
    assert [t.tab_id for t in window.tabs] == [t3.tab_id, t1.tab_id, t2.tab_id]
    assert window.active_tab is t3

    with pytest.raises(IndexError):
        window.reorder_tab(0, 9)


def test_navigation_back_forward_and_up() -> None:
    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None

    assert tab.can_go_back is False
    assert tab.can_go_forward is False
    assert tab.can_go_up is False  # Virtual Home has no parent.

    usr_bin = Location.from_path("/usr/local/bin")
    assert tab.navigate(usr_bin) is True
    assert tab.navigate(usr_bin) is False  # No-op for identical URI.
    assert tab.can_go_back is True
    assert tab.can_go_up is True

    assert tab.go_up() is True
    assert tab.location == Location.from_path("/usr/local")

    assert tab.go_back() is True
    assert tab.location == usr_bin
    assert tab.can_go_forward is True

    assert tab.go_forward() is True
    assert tab.location == Location.from_path("/usr/local")

    # Navigating to a new location clears forward history.
    assert tab.go_back() is True
    assert tab.can_go_forward is True
    assert tab.navigate(Location.from_path("/opt")) is True
    assert tab.can_go_forward is False


def test_breadcrumbs_and_address_bar_transitions() -> None:
    home_crumbs = Location.home().breadcrumbs()
    assert [(c.label, c.uri, c.is_current) for c in home_crumbs] == [
        ("Home", HOME_URI, True),
    ]

    nested = Location.from_path("/home/derick/My Projects/kali-ux")
    crumbs = nested.breadcrumbs()
    assert [(c.label, c.is_current) for c in crumbs] == [
        ("/", False),
        ("home", False),
        ("derick", False),
        ("My Projects", False),
        ("kali-ux", True),
    ]
    assert crumbs[3].uri == "file:///home/derick/My%20Projects"
    assert Location.from_uri(crumbs[3].uri).posix_path == "/home/derick/My Projects"

    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None
    tab.navigate(Location.from_path("/etc"))

    # Ctrl+L enters edit mode seeded with current path.
    window.begin_address_edit()
    assert window.address_bar.mode == AddressBarMode.ENTRY
    assert window.address_bar.edit_text == "/etc"

    # Invalid path keeps entry mode open with an explainable error (no silent redirect).
    assert window.commit_address_edit("relative/path") is None
    assert window.address_bar.mode == AddressBarMode.ENTRY
    assert window.address_bar.error_message is not None
    assert tab.location == Location.from_path("/etc")

    # Escape restores breadcrumbs.
    window.cancel_address_edit()
    assert window.address_bar.mode == AddressBarMode.BREADCRUMBS
    assert window.address_bar.error_message is None

    # Valid commit navigates and returns to breadcrumbs.
    window.begin_address_edit()
    committed = window.commit_address_edit("/var/log")
    assert committed == Location.from_path("/var/log")
    assert tab.location == Location.from_path("/var/log")
    assert window.address_bar.mode == AddressBarMode.BREADCRUMBS


def test_selection_operations_and_metadata_summary() -> None:
    window = FilesWindowModel()
    tab = window.active_tab
    assert tab is not None

    items = [
        FileItem(uri="file:///tmp/dir", name="dir", is_dir=True, size=4096),
        FileItem(uri="file:///tmp/a.bin", name="a.bin", is_dir=False, size=100),
        FileItem(uri="file:///tmp/b.bin", name="b.bin", is_dir=False, size=250),
    ]
    tab.set_items(items)
    assert tab.load_state == TabLoadState.READY

    tab.set_selection(["file:///tmp/a.bin", "file:///tmp/a.bin", "file:///tmp/dir"])
    assert tab.selection == ["file:///tmp/a.bin", "file:///tmp/dir"]

    tab.toggle_selection("file:///tmp/b.bin")
    assert len(tab.selection) == 3

    summary = summarize_selection(tab.selected_items())
    assert summary.item_count == 3
    assert summary.folder_count == 1
    assert summary.file_count == 2
    assert summary.total_size_bytes == 350
    assert summary.single_item is None

    # Refreshing items prunes URIs that disappeared.
    tab.set_items([items[1]])
    assert tab.selection == ["file:///tmp/a.bin"]
    single_summary = summarize_selection(tab.selected_items())
    assert single_summary.single_item == items[1]

    meta = FakeMetadataProvider(
        records={
            "file:///tmp/a.bin": ItemDetails(
                uri="file:///tmp/a.bin",
                name="a.bin",
                mime_type="application/octet-stream",
                size=100,
                permissions="-rw-r--r--",
            )
        }
    )
    assert meta.get_details("file:///tmp/a.bin") is not None


def test_home_provider_degrades_gracefully_without_recent_files() -> None:
    provider = FakeHomeDataProvider(
        pinned=[PinnedLocation(label="Desktop", uri="file:///home/derick/Desktop")],
        recent_files=[RecentItem(name="notes.md", uri="file:///home/derick/notes.md")],
        volumes=[VolumeInfo(name="USB Drive", uri="file:///media/derick/USB", can_eject=True)],
        recent_available=False,
    )
    snapshot = provider.load_snapshot()
    assert len(snapshot.pinned) == 1
    assert len(snapshot.volumes) == 1
    assert snapshot.recent_available is False
    assert snapshot.recent_files == ()


def test_native_fallback_resolution_policy() -> None:
    thunar = FallbackTarget(
        desktop_id="thunar.desktop",
        display_name="Thunar",
        executable="thunar",
    )
    nemo = FallbackTarget(
        desktop_id="nemo.desktop",
        display_name="Nemo",
        executable="nemo",
    )
    self_app = FallbackTarget(
        desktop_id="kali-ux-files.desktop",
        display_name="Kali UX Files",
        executable="kali-ux",
    )

    # Configured non-self default is respected.
    resolved = resolve_native_fallback(nemo, available_handlers=[thunar, nemo])
    assert resolved is not None
    assert resolved.desktop_id == "nemo.desktop"
    assert resolved.is_configured_default is True

    # Self default is skipped, falling back to Thunar.
    resolved_self = resolve_native_fallback(self_app, available_handlers=[self_app, thunar])
    assert resolved_self is not None
    assert resolved_self.desktop_id == "thunar.desktop"
    assert resolved_self.is_configured_default is False

    # Missing default falls back to Thunar binary when available.
    resolved_missing = resolve_native_fallback(None, thunar_available=True)
    assert resolved_missing is not None
    assert resolved_missing.executable == "thunar"


def test_fake_operations_backend_crud_conflicts_and_trash() -> None:
    src_dir = Location.from_path("/tmp/src").uri
    dst_dir = Location.from_path("/tmp/dst").uri
    file_a = FileItem(uri="file:///tmp/src/a.txt", name="a.txt", is_dir=False, size=42)

    backend = FakeFileOperationsBackend(
        directories={
            src_dir: [file_a],
            dst_dir: [],
        },
        inaccessible_uris={"file:///root"},
    )

    with pytest.raises(PermissionError):
        backend.list_directory("file:///root")
    with pytest.raises(FileNotFoundError):
        backend.list_directory("file:///does/not/exist")

    created = backend.create_folder(src_dir, "sub")
    assert created.status == OperationStatus.COMPLETED
    assert backend.create_folder(src_dir, "sub").status == OperationStatus.CONFLICT

    copied = backend.copy([file_a.uri], dst_dir)
    assert copied.status == OperationStatus.COMPLETED
    assert len(backend.list_directory(dst_dir)) == 1

    # Duplicate copy with ASK reports conflict; KEEP_BOTH creates a copy.
    conflict = backend.copy([file_a.uri], dst_dir, conflict=ConflictPolicy.ASK)
    assert conflict.status == OperationStatus.CONFLICT
    kept = backend.copy([file_a.uri], dst_dir, conflict=ConflictPolicy.KEEP_BOTH)
    assert kept.status == OperationStatus.COMPLETED
    assert len(backend.list_directory(dst_dir)) == 2

    renamed = backend.rename(file_a.uri, "renamed.txt")
    assert renamed.status == OperationStatus.COMPLETED
    trashed = backend.move_to_trash(list(renamed.affected_uris))
    assert trashed.status == OperationStatus.COMPLETED
    assert renamed.affected_uris[0] in backend.trashed_uris
