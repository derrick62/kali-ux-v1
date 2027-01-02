"""Navigation, tab lifecycle, view/sort/search state, and directory loading mixin."""

from __future__ import annotations

from collections.abc import Sequence

from kali_ux.features.files.gio_backend import (
    DirectoryLoadResult,
    search_directory_recursive_async,
)
from kali_ux.features.files.model import (
    HOME_URI,
    FileItem,
    IconZoom,
    Location,
    SortKey,
    TabLoadState,
    ViewMode,
)


class FilesNavigationControllerMixin:
    """Manages tab switching, history navigation, async directory refresh, search, and view state."""

    def activate_tab_number(self, one_based: int) -> bool:
        if self.model.activate_tab_number(one_based) is None:
            return False
        self.transient_error = None
        self.refresh_active_tab()
        return True

    def zoom_icons(self, delta: int) -> IconZoom:
        zoom = self.model.zoom_icons(delta)
        self.status_notice = f"Icon size: {zoom.value.capitalize()}"
        self._notify()
        return zoom

    def cancel_pending_search(self) -> None:
        """Cancel any in-flight background recursive subfolder search."""
        self._search_seq += 1
        if self._active_search_token is not None:
            try:
                self._active_search_token.cancel()
            except Exception:
                pass
            self._active_search_token = None
        tab = self.model.active_tab
        if tab is not None and tab.search_in_progress:
            tab.search_in_progress = False

    def set_search_query(self, query: str) -> None:
        """Apply immediate folder filter and launch cancellable recursive subfolder search."""
        tab = self.model.active_tab
        if tab is None:
            return
        if tab.search_query == query:
            return
        self.cancel_pending_search()
        tab.set_search_query(query)
        cleaned = query.strip()
        if cleaned and tab.location.uri != HOME_URI and tab.location.posix_path is not None:
            search_fn = self._recursive_search_loader
            if search_fn is None and self._async_loader is not None:
                search_fn = search_directory_recursive_async
            if search_fn is not None:
                seq = self._search_seq
                tab_id = tab.tab_id
                target_uri = tab.location.uri
                tab.search_in_progress = True

                def _on_batch(matches: list[FileItem], done: bool) -> None:
                    if seq != self._search_seq:
                        return
                    current = self.model.active_tab
                    if (
                        current is None
                        or current.tab_id != tab_id
                        or current.location.uri != target_uri
                        or current.search_query != query
                    ):
                        return
                    if done:
                        self._active_search_token = None
                    # Merge current-folder matches with recursive subfolder matches cleanly.
                    by_uri: dict[str, FileItem] = {
                        item.uri: item for item in current.visible_items()
                    }
                    for item in matches:
                        by_uri[item.uri] = item
                    current.set_search_results(list(by_uri.values()), in_progress=not done)
                    self._notify()

                self._active_search_token = search_fn(
                    target_uri,
                    cleaned,
                    show_hidden=self.model.show_hidden,
                    on_batch=_on_batch,
                )
        self._notify()

    def clear_search(self) -> None:
        self.cancel_pending_search()
        self.set_search_query("")

    def reopen_closed_tab(self) -> bool:
        if self.model.reopen_closed_tab() is None:
            return False
        self.transient_error = None
        self.refresh_active_tab()
        return True

    def duplicate_tab(self, tab_id: str | None = None) -> bool:
        if self.model.duplicate_tab(tab_id) is None:
            return False
        self.transient_error = None
        self.refresh_active_tab()
        return True

    def close_other_tabs(self, keep_tab_id: str | None = None) -> int:
        closed = self.model.close_other_tabs(keep_tab_id)
        if closed > 0:
            self.refresh_active_tab()
        return closed

    def set_view_mode(self, mode: ViewMode) -> None:
        """Switch the active tab between Detailed List and Icons Grid."""
        tab = self.model.active_tab
        if tab is None or tab.view_mode == mode:
            return
        tab.view_mode = mode
        self._notify()

    def set_sort(self, sort_key: SortKey, *, descending: bool | None = None) -> None:
        """Change sort column/order for the active tab."""
        tab = self.model.active_tab
        if tab is None:
            return
        tab.set_sort(sort_key, descending=descending)
        self._notify()

    def toggle_preview_pane(self) -> bool:
        """Toggle the optional Details/Preview pane."""
        visible = self.model.toggle_preview_pane()
        self._notify()
        return visible

    def cancel_pending_load(self) -> None:
        """Cancel any in-flight async directory enumeration."""
        if self._active_cancellable is not None:
            try:
                self._active_cancellable.cancel()
            except Exception:
                pass
            self._active_cancellable = None

    def refresh_active_tab(
        self,
        *,
        select_uris: Sequence[str] | None = None,
        inline_rename_uri: str | None = None,
    ) -> None:
        """Populate the active tab's items (async via GIO when configured) or Home snapshot."""
        self.cancel_pending_load()
        self.cancel_pending_search()
        self._load_seq += 1
        seq = self._load_seq

        tab = self.model.active_tab
        if tab is None:
            return
        if select_uris is not None:
            uris = tuple(u for u in select_uris if u)
            tab.pending_select_uris = uris
            if uris:
                tab.pending_focus_uri = uris[0]
        if inline_rename_uri is not None:
            tab.pending_inline_rename_uri = inline_rename_uri
        if tab.location.uri == HOME_URI:
            self.home_snapshot = self.home_provider.load_snapshot()
            tab.items = []
            tab.error_message = None
            tab.load_state = TabLoadState.READY
            self._notify()
            return

        if self._async_loader is not None:
            tab_id = tab.tab_id
            target_uri = tab.location.uri
            tab.load_state = TabLoadState.LOADING
            tab.error_message = None
            self._notify()

            def _on_complete(result: DirectoryLoadResult) -> None:
                if seq != self._load_seq or result.cancelled:
                    return
                self._active_cancellable = None
                current = self.model.active_tab
                if current is None or current.tab_id != tab_id or current.location.uri != target_uri:
                    return
                if result.state in (TabLoadState.READY, TabLoadState.EMPTY):
                    current.set_items(list(result.items))
                else:
                    current.items = []
                    current.selection.clear()
                    current.load_state = result.state
                    current.error_message = result.error_message
                self._notify()

            self._active_cancellable = self._async_loader(
                target_uri,
                show_hidden=self.model.show_hidden,
                on_complete=_on_complete,
            )
            return

        try:
            items = self._directory_loader(tab.location.uri, self.model.show_hidden)
        except PermissionError as exc:
            tab.items = []
            tab.selection.clear()
            tab.load_state = TabLoadState.INACCESSIBLE
            tab.error_message = str(exc) or "Permission denied."
        except FileNotFoundError as exc:
            tab.items = []
            tab.selection.clear()
            tab.load_state = TabLoadState.DISAPPEARED
            tab.error_message = str(exc) or "Location does not exist."
        except OSError as exc:
            tab.items = []
            tab.selection.clear()
            tab.load_state = TabLoadState.ERROR
            tab.error_message = str(exc) or "Unable to read location."
        else:
            tab.set_items(items)
        self._notify()

    def mark_active_disappeared(self) -> None:
        """Transition active tab to DISAPPEARED when its directory is removed externally."""
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return
        tab.items = []
        tab.selection.clear()
        tab.load_state = TabLoadState.DISAPPEARED
        tab.error_message = "This folder no longer exists."
        self._notify()

    def navigate_to(self, location: Location) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        self.transient_error = None
        tab.navigate(location)
        self.model.cancel_address_edit()
        self.refresh_active_tab()

    def go_back(self) -> bool:
        tab = self.model.active_tab
        if tab is None or not tab.go_back():
            return False
        self.transient_error = None
        self.refresh_active_tab()
        return True

    def go_forward(self) -> bool:
        tab = self.model.active_tab
        if tab is None or not tab.go_forward():
            return False
        self.transient_error = None
        self.refresh_active_tab()
        return True

    def go_up(self) -> bool:
        tab = self.model.active_tab
        if tab is None or not tab.go_up():
            return False
        self.transient_error = None
        self.refresh_active_tab()
        return True

    def new_tab(self, location: Location | None = None, *, activate: bool = True) -> None:
        self.transient_error = None
        self.model.new_tab(location=location, activate=activate)
        if activate:
            self.refresh_active_tab()

    def close_tab(self, tab_id: str | None = None) -> bool:
        self.transient_error = None
        should_close = self.model.close_tab(tab_id)
        if should_close:
            self.cancel_pending_load()
            self.cancel_pending_search()
        else:
            self.refresh_active_tab()
        return should_close

    def activate_tab(self, tab_id: str) -> None:
        self.transient_error = None
        self.model.activate_tab(tab_id)
        self.refresh_active_tab()

    def next_tab(self) -> None:
        if self.model.next_tab() is not None:
            self.transient_error = None
            self.refresh_active_tab()

    def previous_tab(self) -> None:
        if self.model.previous_tab() is not None:
            self.transient_error = None
            self.refresh_active_tab()

    def reorder_tab(self, from_index: int, to_index: int) -> None:
        self.model.reorder_tab(from_index, to_index)

    def reorder_tab_by_id(self, source_tab_id: str, target_tab_id: str) -> bool:
        return self.model.reorder_tab_by_id(source_tab_id, target_tab_id)

    def commit_address(self, raw_text: str) -> bool:
        self.transient_error = None
        target = self.model.commit_address_edit(raw_text)
        if target is None:
            return False
        self.refresh_active_tab()
        return True

    def toggle_hidden(self) -> bool:
        self.model.show_hidden = not self.model.show_hidden
        self.refresh_active_tab()
        return self.model.show_hidden

    def set_show_recent_on_home(self, show: bool, *, persist_config: bool = True) -> bool:
        """Show or hide the Recent Files section on the Home landing view."""
        self.model.show_recent_on_home = bool(show)
        if persist_config:
            try:
                from kali_ux.core.config import load_config, save_config

                cfg = load_config()
                cfg.setdefault("features", {}).setdefault("files", {})[
                    "show_recent_on_home"
                ] = self.model.show_recent_on_home
                save_config(cfg)
            except Exception:
                pass
        self.status_notice = (
            "Showing recent files on Home"
            if self.model.show_recent_on_home
            else "Recent files hidden on Home"
        )
        self._notify()
        return self.model.show_recent_on_home

    def toggle_show_recent_on_home(self) -> bool:
        return self.set_show_recent_on_home(not self.model.show_recent_on_home)
