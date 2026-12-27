"""Unit tests for the Phase 4 Kali UX Files navigation shell controller and CLI."""

from __future__ import annotations

from pathlib import Path

from kali_ux.cli import build_parser
from kali_ux.features.files.model import AddressBarMode, FilesWindowModel, Location, TabLoadState
from kali_ux.features.files.views import (
    FilesShellController,
    build_default_home_provider,
    build_files_css,
    default_sidebar_places,
    format_size,
    load_local_directory_preview,
)


def test_local_directory_preview_lists_folders_first_and_respects_hidden(tmp_path: Path) -> None:
    (tmp_path / "zeta.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "alpha").mkdir()
    (tmp_path / ".secret").write_text("hidden", encoding="utf-8")

    uri = Location.from_path(tmp_path).uri
    visible = load_local_directory_preview(uri, show_hidden=False)
    assert [item.name for item in visible] == ["alpha", "zeta.txt"]
    assert visible[0].is_dir is True
    assert visible[1].is_dir is False
    assert visible[1].size == 5

    all_items = load_local_directory_preview(uri, show_hidden=True)
    assert [item.name for item in all_items] == ["alpha", ".secret", "zeta.txt"]
    assert all_items[1].is_hidden is True


def test_shell_controller_navigation_tabs_address_and_errors(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "readme.md").write_text("hi", encoding="utf-8")
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    controller = FilesShellController(
        model=FilesWindowModel(),
        home_provider=build_default_home_provider(home_dir=tmp_path),
    )

    # Starts on virtual Home.
    assert controller.model.active_tab is not None
    assert controller.model.active_tab.location == Location.home()
    assert controller.model.active_tab.load_state == TabLoadState.READY

    # Commit valid address navigates and loads items.
    assert controller.commit_address(str(sub)) is True
    assert controller.model.active_tab.location == Location.from_path(sub)
    assert [i.name for i in controller.model.active_tab.items] == ["readme.md"]
    assert controller.model.address_bar.mode == AddressBarMode.BREADCRUMBS

    # Invalid address stays in entry mode with error and does not redirect.
    controller.model.begin_address_edit()
    assert controller.commit_address("not-an-absolute-path") is False
    assert controller.model.address_bar.mode == AddressBarMode.ENTRY
    assert controller.model.address_bar.error_message is not None
    assert controller.model.active_tab.location == Location.from_path(sub)

    # Empty directory reports EMPTY state.
    controller.navigate_to(Location.from_path(empty_dir))
    assert controller.model.active_tab.load_state == TabLoadState.EMPTY

    # Missing directory reports DISAPPEARED state.
    controller.navigate_to(Location.from_path(tmp_path / "does-not-exist"))
    assert controller.model.active_tab.load_state == TabLoadState.DISAPPEARED
    assert controller.model.active_tab.error_message is not None

    # Back/up navigation restores valid directory.
    assert controller.go_back() is True
    assert controller.model.active_tab.location == Location.from_path(empty_dir)
    assert controller.go_up() is True
    assert controller.model.active_tab.location == Location.from_path(tmp_path)


def test_shell_controller_inaccessible_directory_state() -> None:
    def failing_loader(_uri: str, _show_hidden: bool):
        raise PermissionError("Access denied")

    controller = FilesShellController(directory_loader=failing_loader)
    controller.navigate_to(Location.from_path("/root"))
    assert controller.model.active_tab is not None
    assert controller.model.active_tab.load_state == TabLoadState.INACCESSIBLE
    assert controller.model.active_tab.error_message == "Access denied"


def test_sidebar_places_size_formatting_and_css(tmp_path: Path) -> None:
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Downloads").mkdir()
    places = default_sidebar_places(home_dir=tmp_path)
    labels = [p.label for p in places]
    assert labels == ["Home (~)", "Desktop", "Downloads"]

    assert format_size(0, is_dir=True) == "—"
    assert format_size(512) == "512 B"
    assert format_size(2048) == "2.0 KB"

    css = build_files_css()
    assert ".files-tab-strip" in css
    assert ".files-sidebar" in css
    assert "@theme_base_color" in css


def test_cli_parses_files_subcommand() -> None:
    parser = build_parser()
    args_default = parser.parse_args(["files"])
    assert args_default.command == "files"
    assert args_default.locations == []

    args_with_path = parser.parse_args(["files", "/tmp"])
    assert args_with_path.command == "files"
    assert args_with_path.locations == ["/tmp"]

    args_multi = parser.parse_args(["files", "file:///tmp", "/var/log"])
    assert args_multi.command == "files"
    assert args_multi.locations == ["file:///tmp", "/var/log"]
