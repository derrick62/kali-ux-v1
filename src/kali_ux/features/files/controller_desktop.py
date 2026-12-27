"""Desktop integration mixin: app launching, terminal, bookmarks/pinning, volumes, metadata."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from kali_ux.features.files.gio_backend import (
    OpenFileResult,
    eject_volume_async,
    open_files_uris,
    open_files_with_app,
    open_terminal_at,
    run_file_in_terminal,
    set_default_app_for_mime,
)
from kali_ux.features.files.home import (
    load_gtk_bookmarks,
    pin_location,
    save_gtk_bookmarks,
    unpin_location,
)
from kali_ux.features.files.metadata import (
    ItemDetails,
    SelectionSummary,
    summarize_selection,
)
from kali_ux.features.files.model import HOME_URI, FileItem, Location


class FilesDesktopControllerMixin:
    """Handles file opening, default apps, terminals, bookmarks, volume ejection, and selection metadata."""

    def open_file(self, uri: str) -> OpenFileResult:
        """Open a file URI with the desktop default application and surface any error."""
        result = self._file_opener(uri)
        self.transient_error = None if result.ok else (
            result.error_message or "Could not open file with default application."
        )
        self._notify()
        return result

    def open_files(self, items: Sequence[FileItem]) -> list[OpenFileResult]:
        """Open one or more files, batching URIs by default app (e.g. playlists in media players)."""
        item_list = list(items)
        if not item_list:
            return []
        if len(item_list) == 1:
            return [self.open_file(item_list[0].uri)]
        if self._custom_file_opener:
            results = [self._file_opener(it.uri) for it in item_list]
        else:
            results = open_files_uris([(it.uri, it.mime_type) for it in item_list])
        failed = [r for r in results if not r.ok]
        if failed:
            self.transient_error = (
                failed[0].error_message or f"Could not open {len(failed)} item(s)."
            )
        else:
            self.transient_error = None
        self._notify()
        return results

    def open_file_with(self, uri: str, desktop_id: str) -> OpenFileResult:
        """Open a file URI using a specific installed desktop application."""
        return self.open_files_with([uri], desktop_id)

    def open_files_with(self, uris: Sequence[str], desktop_id: str) -> OpenFileResult:
        """Open one or more file URIs together using a specific desktop application."""
        result = open_files_with_app(uris, desktop_id)
        self.transient_error = None if result.ok else (
            result.error_message or "Could not launch selected application."
        )
        self._notify()
        return result

    def set_default_app(self, mime_type: str, desktop_id: str) -> tuple[bool, str]:
        """Set the user's default XDG application for a MIME type (e.g. video/mp4)."""
        ok, msg = set_default_app_for_mime(mime_type, desktop_id)
        if ok:
            self.status_notice = msg
            self.transient_error = None
        else:
            self.transient_error = msg
        self._notify()
        return ok, msg

    def run_in_terminal(self, uri: str) -> tuple[bool, str | None]:
        """Run an executable script or binary inside a terminal emulator."""
        ok, err = run_file_in_terminal(uri)
        if ok:
            self.status_notice = f"Running {Location.from_uri(uri).label} in terminal"
            self.transient_error = None
        else:
            self.transient_error = err or "Could not execute file in terminal."
        self._notify()
        return ok, err

    def open_terminal_here(self, uri: str | None = None) -> tuple[bool, str | None]:
        target_uri = uri
        if target_uri is None:
            tab = self.model.active_tab
            if tab is None or tab.location.posix_path is None:
                return False, "Open Terminal requires a local directory."
            target_uri = tab.location.uri
        ok, err = open_terminal_at(target_uri)
        if ok:
            self.status_notice = "Opened terminal"
            self.transient_error = None
        else:
            self.transient_error = err or "Could not launch terminal."
        self._notify()
        return ok, err

    def open_in_native_fallback(self, uri: str | None = None) -> tuple[bool, str | None]:
        """Explicitly delegate a location to the resolved native fallback file manager."""
        target_uri = uri
        if target_uri is None:
            tab = self.model.active_tab
            if tab is None or tab.location.uri == HOME_URI:
                target_uri = Location.from_path(Path.home()).uri
            else:
                target_uri = tab.location.uri
        ok, err = self._fallback_launcher(target_uri, self.fallback_target)
        if not ok:
            self.transient_error = err or "Could not open native file manager."
            self._notify()
        return ok, err

    def is_user_pinned(self, uri: str) -> bool:
        return any(b.uri == uri for b in load_gtk_bookmarks(self._bookmarks_path))

    def pin_folder(self, location: Location, *, label: str | None = None) -> bool:
        """Pin a folder to Quick Access (persisted in ~/.config/gtk-3.0/bookmarks)."""
        if location.is_virtual:
            return False
        current = load_gtk_bookmarks(self._bookmarks_path)
        updated = pin_location(current, location, label=label)
        if len(updated) == len(current):
            return False
        save_gtk_bookmarks(updated, self._bookmarks_path)
        self.home_snapshot = self.home_provider.load_snapshot()
        self.status_notice = f"Pinned '{label or location.label}' to Quick Access"
        self._notify()
        return True

    def unpin_folder(self, uri: str) -> bool:
        """Remove a user-pinned folder from Quick Access."""
        current = load_gtk_bookmarks(self._bookmarks_path)
        updated = unpin_location(current, uri)
        if len(updated) == len(current):
            return False
        save_gtk_bookmarks(updated, self._bookmarks_path)
        self.home_snapshot = self.home_provider.load_snapshot()
        self.status_notice = "Removed from Quick Access"
        self._notify()
        return True

    def eject_volume(self, uri: str) -> None:
        """Safely eject/unmount a removable volume and refresh sidebar/Home."""
        def _done(ok: bool, err: str | None) -> None:
            if not ok:
                self.transient_error = err or "Could not eject volume."
            else:
                self.transient_error = None
                tab = self.model.active_tab
                if tab is not None and tab.location.uri.startswith(uri):
                    tab.navigate(Location.home())
            self.home_snapshot = self.home_provider.load_snapshot()
            self._notify()

        eject_volume_async(uri, on_complete=_done)

    def active_selection_summary(self) -> SelectionSummary:
        """Return aggregate selection summary for the active tab."""
        tab = self.model.active_tab
        if tab is None:
            return summarize_selection([])
        return summarize_selection(tab.selected_items())

    def active_single_details(self) -> ItemDetails | None:
        """Fetch detailed metadata for the single selected item, if exactly one is selected."""
        summary = self.active_selection_summary()
        if summary.single_item is None:
            return None
        return self.metadata_provider.get_details(summary.single_item.uri)
