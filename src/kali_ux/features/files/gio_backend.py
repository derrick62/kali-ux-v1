"""Asynchronous GIO/GVfs backend facade for Kali UX Files.

Re-exports directory enumeration/watching, desktop app launching, volume/home
discovery, and GIO file operations from focused submodules while preserving
existing import paths and test monkeypatch hooks.
"""

from __future__ import annotations

from collections.abc import Sequence

from kali_ux.features.files import gio_apps as _gio_apps
from kali_ux.features.files.gio_apps import (
    AppChoice,
    _load_desktop_app_info,
    get_app_gicon,
    get_default_app_for_mime,
    list_all_desktop_apps,
    list_apps_for_mime,
    open_file_uri,
    open_terminal_at,
    run_file_in_terminal,
    set_default_app_for_mime,
)
from kali_ux.features.files.gio_directory import (
    ENUMERATE_ATTRIBUTES,
    ENUMERATE_CHUNK_SIZE,
    DirectoryLoadResult,
    OpenFileResult,
    SearchCancelToken,
    _load_gio,
    classify_gio_error,
    describe_mime_type,
    enumerate_directory_async,
    resolve_mime_gicon,
    search_directory_recursive,
    search_directory_recursive_async,
    watch_directory,
)
from kali_ux.features.files.gio_operations import (
    GioFileOperationsBackend,
    _copy_recursive_gio,
    _delete_tree_gio,
    _is_same_or_descendant,
    _validate_entry_name,
    run_operation_async,
)
from kali_ux.features.files.gio_volumes import (
    GioHomeDataProvider,
    discover_gio_volumes,
    eject_volume_async,
    parse_recently_used_xbel,
)


def open_files_uris(items: Sequence[tuple[str, str]]) -> list[OpenFileResult]:
    """Open multiple ``(uri, mime_type)`` files, grouping URIs by their default application."""
    return _gio_apps.open_files_uris(items, load_gio=_load_gio)


def open_files_with_app(uris: Sequence[str], desktop_id: str) -> OpenFileResult:
    """Launch one or more file URIs together with a specific installed desktop application."""
    return _gio_apps.open_files_with_app(
        uris,
        desktop_id,
        load_desktop_app_info=_load_desktop_app_info,
    )


def open_file_with_app(uri: str, desktop_id: str) -> OpenFileResult:
    """Launch a file URI with a specific installed desktop application."""
    return open_files_with_app([uri], desktop_id)


__all__ = [
    "AppChoice",
    "DirectoryLoadResult",
    "ENUMERATE_ATTRIBUTES",
    "ENUMERATE_CHUNK_SIZE",
    "GioFileOperationsBackend",
    "GioHomeDataProvider",
    "OpenFileResult",
    "SearchCancelToken",
    "_copy_recursive_gio",
    "_delete_tree_gio",
    "_is_same_or_descendant",
    "_load_desktop_app_info",
    "_load_gio",
    "_validate_entry_name",
    "classify_gio_error",
    "describe_mime_type",
    "discover_gio_volumes",
    "eject_volume_async",
    "enumerate_directory_async",
    "get_app_gicon",
    "get_default_app_for_mime",
    "list_all_desktop_apps",
    "list_apps_for_mime",
    "open_file_uri",
    "open_file_with_app",
    "open_files_uris",
    "open_files_with_app",
    "open_terminal_at",
    "parse_recently_used_xbel",
    "resolve_mime_gicon",
    "run_file_in_terminal",
    "run_operation_async",
    "search_directory_recursive",
    "search_directory_recursive_async",
    "set_default_app_for_mime",
    "watch_directory",
]
