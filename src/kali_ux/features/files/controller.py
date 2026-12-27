"""Toolkit-free controller driving navigation, async loads, search, DnD, undo, and file actions."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from kali_ux.features.files.controller_desktop import FilesDesktopControllerMixin
from kali_ux.features.files.controller_navigation import FilesNavigationControllerMixin
from kali_ux.features.files.controller_ops import FilesOperationsControllerMixin
from kali_ux.features.files.controller_transfer import FilesTransferControllerMixin
from kali_ux.features.files.fallback import (
    FallbackTarget,
    discover_native_fallback,
    launch_native_fallback,
)
from kali_ux.features.files.gio_backend import (
    GioFileOperationsBackend,
    OpenFileResult,
    open_file_uri,
)
from kali_ux.features.files.home import HomeDataProvider, HomeSnapshot
from kali_ux.features.files.metadata import GioMetadataProvider, MetadataProvider
from kali_ux.features.files.model import FileItem, FilesWindowModel
from kali_ux.features.files.operations import (
    FileClipboard,
    FileOperationsBackend,
    OperationProgress,
    UndoRecord,
)
from kali_ux.features.files.session import (
    build_default_home_provider,
    load_local_directory_preview,
)


class FilesShellController(
    FilesNavigationControllerMixin,
    FilesOperationsControllerMixin,
    FilesTransferControllerMixin,
    FilesDesktopControllerMixin,
):
    """Toolkit-free controller driving navigation, async loads, search, DnD, undo, and file actions."""

    def __init__(
        self,
        model: FilesWindowModel | None = None,
        *,
        home_provider: HomeDataProvider | None = None,
        directory_loader: Callable[[str, bool], list[FileItem]] | None = None,
        async_loader: Callable[..., object] | None = None,
        file_opener: Callable[[str], OpenFileResult] | None = None,
        ops_backend: FileOperationsBackend | None = None,
        metadata_provider: MetadataProvider | None = None,
        fallback_target: FallbackTarget | None = None,
        fallback_launcher: Callable[[str, FallbackTarget | None], tuple[bool, str | None]]
        | None = None,
        clipboard_bridge=None,
        bookmarks_path: Path | None = None,
        defer_initial_load: bool = False,
        on_state_changed: Callable[[], None] | None = None,
    ) -> None:
        self.model = model or FilesWindowModel()
        self.home_provider = home_provider or build_default_home_provider()
        self._directory_loader = directory_loader or (
            lambda uri, show_hidden: load_local_directory_preview(uri, show_hidden=show_hidden)
        )
        self._async_loader = async_loader
        self._file_opener = file_opener or open_file_uri
        self._custom_file_opener = file_opener is not None
        self.ops_backend: FileOperationsBackend = ops_backend or GioFileOperationsBackend()
        self.metadata_provider: MetadataProvider = metadata_provider or GioMetadataProvider()
        self.fallback_target: FallbackTarget | None = (
            fallback_target if fallback_target is not None else discover_native_fallback()
        )
        self._fallback_launcher = fallback_launcher or launch_native_fallback
        self._clipboard_bridge = clipboard_bridge
        self._bookmarks_path = bookmarks_path
        self._on_state_changed = on_state_changed
        self._active_cancellable = None
        self._active_op_cancellable = None
        self._load_seq = 0
        self.clipboard = FileClipboard()
        self.undo_stack: list[UndoRecord] = []
        self.active_progress: OperationProgress | None = None
        self.transient_error: str | None = None
        self.status_notice: str | None = None
        self.home_snapshot: HomeSnapshot = self.home_provider.load_snapshot()
        if not defer_initial_load:
            self.refresh_active_tab()

    def set_status_notice(self, message: str | None) -> None:
        self.status_notice = message
        self._notify()

    def clear_transient_error(self) -> None:
        self.transient_error = None

    def _notify(self) -> None:
        if self._on_state_changed is not None:
            self._on_state_changed()
