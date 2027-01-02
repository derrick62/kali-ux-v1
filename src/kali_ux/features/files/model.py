"""Pure domain models for Kali UX Files tabs, navigation, selection, and breadcrumbs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlparse

HOME_URI = "kali-ux://home"
TRASH_URI = "trash:///"


class ViewMode(str, Enum):
    """Supported directory presentation modes."""

    LIST = "list"
    ICONS = "icons"


class IconZoom(str, Enum):
    """Icon grid density presets (Ctrl+MouseWheel)."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


ICON_ZOOM_METRICS: dict[IconZoom, tuple[int, int, int, int]] = {
    # zoom: (pixel_size, tile_width, tile_height, max_chars)
    IconZoom.SMALL: (32, 78, 70, 10),
    IconZoom.MEDIUM: (48, 92, 86, 12),
    IconZoom.LARGE: (64, 116, 108, 15),
}


class SortKey(str, Enum):
    """Supported directory sort keys."""

    NAME = "name"
    MODIFIED = "modified"
    TYPE = "type"
    SIZE = "size"


class TabLoadState(str, Enum):
    """Lifecycle states for a tab's active location."""

    IDLE = "idle"
    LOADING = "loading"
    READY = "ready"
    EMPTY = "empty"
    INACCESSIBLE = "inaccessible"
    DISAPPEARED = "disappeared"
    ERROR = "error"


class AddressBarMode(str, Enum):
    """Presentation mode of the address bar."""

    BREADCRUMBS = "breadcrumbs"
    ENTRY = "entry"


@dataclass(frozen=True)
class BreadcrumbSegment:
    """Single clickable segment in the breadcrumb address bar."""

    label: str
    uri: str
    is_current: bool = False


@dataclass(frozen=True)
class Location:
    """GIO-compatible location descriptor (virtual or filesystem URI)."""

    uri: str
    label: str
    is_virtual: bool = False

    @classmethod
    def home(cls) -> Location:
        """Return the virtual Home landing view location."""
        return cls(uri=HOME_URI, label="Home", is_virtual=True)

    @classmethod
    def trash(cls) -> Location:
        """Return the freedesktop Trash virtual location."""
        return cls(uri=TRASH_URI, label="Trash", is_virtual=True)

    @classmethod
    def from_path(cls, path: str | PurePosixPath) -> Location:
        """Build a file:// Location from an absolute POSIX path."""
        posix = PurePosixPath(str(path))
        if not posix.is_absolute():
            raise ValueError(f"Expected absolute POSIX path, got: {path!r}")
        normalized = str(posix)
        uri = "file://" + quote(normalized, safe="/")
        label = "/" if normalized == "/" else posix.name
        return cls(uri=uri, label=label, is_virtual=False)

    @classmethod
    def from_uri(cls, uri: str) -> Location:
        """Parse a URI string into a Location."""
        cleaned = uri.strip()
        if not cleaned:
            raise ValueError("Location URI cannot be empty.")
        if cleaned == HOME_URI:
            return cls.home()
        if cleaned.startswith("/"):
            return cls.from_path(cleaned)
        parsed = urlparse(cleaned)
        if not parsed.scheme:
            raise ValueError(f"Unsupported location format: {uri!r}")
        if parsed.scheme == "file":
            host = (parsed.netloc or "").lower()
            if host in ("", "localhost"):
                path = unquote(parsed.path) or "/"
                return cls.from_path(path)
            # Remote file://host/path authority: preserve original URI without
            # silently discarding the host or treating it as a local POSIX path.
            path_part = unquote(parsed.path).rstrip("/")
            label = PurePosixPath(path_part).name if path_part else parsed.netloc
            return cls(uri=cleaned, label=label, is_virtual=True)
        if parsed.scheme == "trash":
            return cls(uri="trash:///", label="Trash", is_virtual=True)
        path_part = unquote(parsed.path).rstrip("/")
        label = PurePosixPath(path_part).name if path_part else (parsed.netloc or parsed.scheme)
        return cls(uri=cleaned, label=label, is_virtual=True)

    @property
    def posix_path(self) -> str | None:
        """Return the decoded local POSIX path for local file:// locations, else None."""
        parsed = urlparse(self.uri)
        if parsed.scheme != "file" or (parsed.netloc or "").lower() not in ("", "localhost"):
            return None
        return unquote(parsed.path) or "/"

    def parent(self) -> Location | None:
        """Return the parent Location, or None for root/virtual roots."""
        path = self.posix_path
        if path is None or path == "/":
            return None
        return Location.from_path(PurePosixPath(path).parent)

    def breadcrumbs(self) -> list[BreadcrumbSegment]:
        """Decompose this location into clickable breadcrumb segments."""
        if self.uri == HOME_URI:
            return [BreadcrumbSegment(label="Home", uri=HOME_URI, is_current=True)]

        path = self.posix_path
        if path is None:
            return [BreadcrumbSegment(label=self.label, uri=self.uri, is_current=True)]

        posix = PurePosixPath(path)
        parts = posix.parts
        segments: list[BreadcrumbSegment] = []
        current = PurePosixPath("/")
        for index, part in enumerate(parts):
            if index == 0:
                current = PurePosixPath("/")
                label = "/"
            else:
                current = current / part
                label = part
            loc = Location.from_path(current)
            segments.append(
                BreadcrumbSegment(
                    label=label,
                    uri=loc.uri,
                    is_current=(index == len(parts) - 1),
                )
            )
        return segments


@dataclass(frozen=True)
class FileItem:
    """Minimal directory-entry representation used by models and views."""

    uri: str
    name: str
    is_dir: bool
    size: int = 0
    modified_ts: float | None = None
    mime_type: str = "application/octet-stream"
    is_hidden: bool = False
    is_symlink: bool = False
    is_broken_symlink: bool = False
    is_writable: bool = True
    is_executable: bool = False
    symlink_target: str | None = None


def rename_stem_selection_end(name: str, *, is_dir: bool = False) -> int:
    """Return the end index of the filename stem to pre-select in Rename dialogs."""
    if is_dir or not name or name.startswith(".") and name.count(".") == 1:
        return len(name)
    dot = name.rfind(".")
    if dot <= 0:
        return len(name)
    return dot


def find_type_ahead_index(
    items: list[FileItem],
    prefix: str,
    *,
    start_index: int | None = None,
    cycle: bool = False,
) -> int | None:
    """Return the index of the matching item whose name starts with prefix (case-insensitive).

    Preserves spaces inside ``prefix`` so multi-word filenames can be typed.
    When ``cycle=True`` and ``start_index`` is given, searches after ``start_index``
    wrapping around so repeated single-letter presses cycle through all matches.
    """
    if not prefix or not prefix.strip() or not items:
        return None
    needle = prefix.lower()
    count = len(items)
    if cycle and start_index is not None and 0 <= start_index < count:
        for offset in range(1, count + 1):
            idx = (start_index + offset) % count
            if items[idx].name.lower().startswith(needle):
                return idx
        return None
    for idx, item in enumerate(items):
        if item.name.lower().startswith(needle):
            return idx
    return None


def sort_file_items(
    items: list[FileItem],
    *,
    sort_key: SortKey = SortKey.NAME,
    descending: bool = False,
) -> list[FileItem]:
    """Sort items keeping directories grouped before files."""
    dirs = [item for item in items if item.is_dir]
    files = [item for item in items if not item.is_dir]

    def _key(item: FileItem):
        if sort_key == SortKey.MODIFIED:
            return (item.modified_ts or 0.0, item.name.lower())
        if sort_key == SortKey.TYPE:
            return (item.mime_type.lower(), item.name.lower())
        if sort_key == SortKey.SIZE:
            return (item.size, item.name.lower())
        return item.name.lower()

    dirs.sort(key=_key, reverse=descending)
    files.sort(key=_key, reverse=descending)
    return dirs + files


def filter_file_items(items: list[FileItem], query: str) -> list[FileItem]:
    """Filter items by case-insensitive substring match against name or MIME type."""
    cleaned = query.strip().lower()
    if not cleaned:
        return list(items)
    return [
        item
        for item in items
        if cleaned in item.name.lower() or cleaned in item.mime_type.lower()
    ]


@dataclass
class AddressBarState:
    """Tracks breadcrumb vs. editable path entry mode (Ctrl+L)."""

    mode: AddressBarMode = AddressBarMode.BREADCRUMBS
    edit_text: str = ""
    error_message: str | None = None

    def begin_edit(self, location: Location) -> None:
        """Switch to editable entry seeded with the active location."""
        self.mode = AddressBarMode.ENTRY
        self.edit_text = location.posix_path or location.uri
        self.error_message = None

    def cancel_edit(self) -> None:
        """Restore breadcrumb presentation and clear transient edit error."""
        self.mode = AddressBarMode.BREADCRUMBS
        self.edit_text = ""
        self.error_message = None

    def fail_edit(self, message: str) -> None:
        """Keep entry mode active and explain why navigation failed."""
        self.mode = AddressBarMode.ENTRY
        self.error_message = message


@dataclass
class TabState:
    """Independent navigation, history, selection, and view state for one tab."""

    tab_id: str
    location: Location = field(default_factory=Location.home)
    back_stack: list[Location] = field(default_factory=list)
    forward_stack: list[Location] = field(default_factory=list)
    selection: list[str] = field(default_factory=list)
    view_mode: ViewMode = ViewMode.LIST
    sort_key: SortKey = SortKey.NAME
    sort_descending: bool = False
    search_query: str = ""
    search_results: list[FileItem] | None = None
    search_in_progress: bool = False
    scroll_offset: float = 0.0
    scroll_positions: dict[str, float] = field(default_factory=dict)
    pending_focus_uri: str | None = None
    pending_select_uris: tuple[str, ...] = ()
    pending_inline_rename_uri: str | None = None
    load_state: TabLoadState = TabLoadState.IDLE
    error_message: str | None = None
    items: list[FileItem] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.location.label

    @property
    def can_go_back(self) -> bool:
        return bool(self.back_stack)

    @property
    def can_go_forward(self) -> bool:
        return bool(self.forward_stack)

    @property
    def can_go_up(self) -> bool:
        return self.location.parent() is not None

    @staticmethod
    def _direct_child_toward(ancestor: Location, descendant: Location) -> str | None:
        """If descendant is inside ancestor, return the URI of ancestor's direct child along that path."""
        anc_path = ancestor.posix_path
        desc_path = descendant.posix_path
        if anc_path is None or desc_path is None or anc_path == desc_path:
            return None
        anc = PurePosixPath(anc_path)
        desc = PurePosixPath(desc_path)
        try:
            rel = desc.relative_to(anc)
        except ValueError:
            return None
        if not rel.parts:
            return None
        return Location.from_path(anc / rel.parts[0]).uri

    def navigate(self, target: Location) -> bool:
        """Navigate to target, pushing current location to back_stack."""
        if target.uri == self.location.uri:
            return False
        previous = self.location
        self.scroll_positions[previous.uri] = self.scroll_offset
        self.back_stack.append(previous)
        self.forward_stack.clear()
        self.location = target
        self.selection.clear()
        self.search_query = ""
        self.search_results = None
        self.search_in_progress = False
        self.pending_focus_uri = self._direct_child_toward(target, previous)
        self.pending_select_uris = ()
        self.pending_inline_rename_uri = None
        self.scroll_offset = self.scroll_positions.get(target.uri, 0.0)
        self.error_message = None
        self.load_state = TabLoadState.LOADING if not target.is_virtual else TabLoadState.READY
        return True

    def go_back(self) -> bool:
        """Move one step back in this tab's history."""
        if not self.back_stack:
            return False
        previous = self.location
        self.scroll_positions[previous.uri] = self.scroll_offset
        self.forward_stack.append(previous)
        self.location = self.back_stack.pop()
        self.selection.clear()
        self.search_query = ""
        self.search_results = None
        self.search_in_progress = False
        self.pending_focus_uri = self._direct_child_toward(self.location, previous)
        self.pending_select_uris = ()
        self.pending_inline_rename_uri = None
        self.scroll_offset = self.scroll_positions.get(self.location.uri, 0.0)
        self.error_message = None
        return True

    def go_forward(self) -> bool:
        """Move one step forward in this tab's history."""
        if not self.forward_stack:
            return False
        self.scroll_positions[self.location.uri] = self.scroll_offset
        self.back_stack.append(self.location)
        self.location = self.forward_stack.pop()
        self.selection.clear()
        self.search_query = ""
        self.search_results = None
        self.search_in_progress = False
        self.pending_focus_uri = None
        self.pending_select_uris = ()
        self.pending_inline_rename_uri = None
        self.scroll_offset = self.scroll_positions.get(self.location.uri, 0.0)
        self.error_message = None
        return True

    def go_up(self) -> bool:
        """Navigate to the parent directory when one exists."""
        parent = self.location.parent()
        if parent is None:
            return False
        return self.navigate(parent)

    def set_items(self, items: list[FileItem]) -> None:
        """Replace loaded items (sorted by this tab's sort settings) and prune selection."""
        self.items = sort_file_items(
            list(items),
            sort_key=self.sort_key,
            descending=self.sort_descending,
        )
        valid_uris = {item.uri for item in self.items}
        if self.pending_select_uris:
            matched = [uri for uri in self.pending_select_uris if uri in valid_uris]
            self.pending_select_uris = ()
            if matched:
                self.selection = matched
                self.pending_focus_uri = matched[0]
            elif self.pending_focus_uri and self.pending_focus_uri in valid_uris:
                self.selection = [self.pending_focus_uri]
            else:
                self.selection = [uri for uri in self.selection if uri in valid_uris]
        elif self.pending_focus_uri and self.pending_focus_uri in valid_uris:
            self.selection = [self.pending_focus_uri]
        else:
            self.selection = [uri for uri in self.selection if uri in valid_uris]
        self.error_message = None
        self.load_state = TabLoadState.EMPTY if not self.items else TabLoadState.READY

    def neighbor_after_removal(self, removed_uris: list[str] | tuple[str, ...]) -> str | None:
        """Return the URI of the best neighboring item to select after removing items."""
        visible = self.visible_items()
        if not visible or not removed_uris:
            return None
        removed = set(removed_uris)
        first_idx: int | None = None
        for idx, item in enumerate(visible):
            if item.uri in removed:
                first_idx = idx
                break
        if first_idx is None:
            return None
        for idx in range(first_idx + 1, len(visible)):
            if visible[idx].uri not in removed:
                return visible[idx].uri
        for idx in range(first_idx - 1, -1, -1):
            if visible[idx].uri not in removed:
                return visible[idx].uri
        return None

    def set_sort(self, sort_key: SortKey, *, descending: bool | None = None) -> None:
        """Update sort key/order for this tab and re-sort loaded items."""
        if descending is None:
            if sort_key == self.sort_key:
                self.sort_descending = not self.sort_descending
            else:
                self.sort_key = sort_key
                self.sort_descending = False
        else:
            self.sort_key = sort_key
            self.sort_descending = descending
        if self.items:
            self.items = sort_file_items(
                self.items,
                sort_key=self.sort_key,
                descending=self.sort_descending,
            )

    def set_selection(self, uris: list[str]) -> None:
        """Replace selection with deduplicated URIs in caller order."""
        seen: set[str] = set()
        ordered: list[str] = []
        for uri in uris:
            if uri not in seen:
                seen.add(uri)
                ordered.append(uri)
        self.selection = ordered

    def toggle_selection(self, uri: str) -> None:
        """Toggle a single URI in the current selection."""
        if uri in self.selection:
            self.selection.remove(uri)
        else:
            self.selection.append(uri)

    def clear_selection(self) -> None:
        """Clear all selected URIs."""
        self.selection.clear()

    def set_search_query(self, query: str) -> list[FileItem]:
        """Set live search filter and prune selection to visible matches."""
        self.search_query = query
        if not query.strip():
            self.search_results = None
            self.search_in_progress = False
        else:
            # Start with immediate current-folder matches until recursive results arrive.
            self.search_results = None
        visible = self.visible_items()
        visible_uris = {item.uri for item in visible}
        self.selection = [uri for uri in self.selection if uri in visible_uris]
        return visible

    def set_search_results(self, items: list[FileItem], *, in_progress: bool = False) -> None:
        """Replace recursive search results (sorted by tab sort settings)."""
        self.search_results = sort_file_items(
            list(items),
            sort_key=self.sort_key,
            descending=self.sort_descending,
        )
        self.search_in_progress = in_progress
        visible_uris = {item.uri for item in self.search_results}
        self.selection = [uri for uri in self.selection if uri in visible_uris]

    def visible_items(self) -> list[FileItem]:
        """Return currently loaded items filtered by this tab's live search query."""
        if self.search_query.strip() and self.search_results is not None:
            return list(self.search_results)
        return filter_file_items(self.items, self.search_query)

    def select_all(self) -> None:
        """Select all currently visible items in this tab."""
        self.selection = [item.uri for item in self.visible_items()]

    def selected_items(self) -> list[FileItem]:
        """Return FileItem objects matching the current selection order."""
        by_uri = {item.uri: item for item in self.items}
        if self.search_results:
            for item in self.search_results:
                by_uri.setdefault(item.uri, item)
        return [by_uri[uri] for uri in self.selection if uri in by_uri]

    def breadcrumbs(self) -> list[BreadcrumbSegment]:
        """Return breadcrumb segments for this tab's current location."""
        return self.location.breadcrumbs()


@dataclass
class FilesWindowModel:
    """Top-level pure state for one Kali UX Files window."""

    tabs: list[TabState] = field(default_factory=list)
    active_tab_id: str | None = None
    preview_pane_visible: bool = False
    show_hidden: bool = False
    show_recent_on_home: bool = True
    icon_zoom: IconZoom = IconZoom.MEDIUM
    address_bar: AddressBarState = field(default_factory=AddressBarState)
    closed_tabs: list[Location] = field(default_factory=list)
    should_close_window: bool = False
    _next_tab_seq: int = field(default=1, repr=False)

    def __post_init__(self) -> None:
        if not self.tabs:
            self.new_tab(Location.home(), activate=True)
        elif self.active_tab_id is None:
            self.active_tab_id = self.tabs[0].tab_id

    @property
    def active_tab(self) -> TabState | None:
        if self.active_tab_id is None:
            return None
        for tab in self.tabs:
            if tab.tab_id == self.active_tab_id:
                return tab
        return None

    def new_tab(self, location: Location | None = None, *, activate: bool = True) -> TabState:
        """Create a new tab (defaults to Home and Detailed List view)."""
        tab_id = f"tab-{self._next_tab_seq}"
        self._next_tab_seq += 1
        target = location or Location.home()
        tab = TabState(tab_id=tab_id, location=target, view_mode=ViewMode.LIST)
        self.tabs.append(tab)
        if activate or self.active_tab_id is None:
            self.active_tab_id = tab.tab_id
            self.address_bar.cancel_edit()
        return tab

    def open_directory_in_new_tab(
        self,
        location: Location,
        *,
        activate: bool = False,
    ) -> TabState:
        """Open a directory in a new tab (e.g. middle-click behavior)."""
        return self.new_tab(location=location, activate=activate)

    def close_tab(self, tab_id: str | None = None) -> bool:
        """Close a tab; returns True and marks should_close_window if it was the last tab."""
        target_id = tab_id or self.active_tab_id
        if target_id is None:
            return False
        idx = self._index_of(target_id)
        if idx is None:
            return False

        self.tabs.pop(idx)
        self.address_bar.cancel_edit()
        if not self.tabs:
            self.active_tab_id = None
            self.should_close_window = True
            return True

        if target_id == self.active_tab_id:
            next_idx = min(idx, len(self.tabs) - 1)
            self.active_tab_id = self.tabs[next_idx].tab_id
        return False

    def reopen_closed_tab(self) -> TabState | None:
        """Reopen the most recently closed tab (Ctrl+Shift+T)."""
        if not self.closed_tabs:
            return None
        loc = self.closed_tabs.pop()
        return self.new_tab(location=loc, activate=True)

    def duplicate_tab(self, tab_id: str | None = None) -> TabState | None:
        """Duplicate a tab at its current location and view mode."""
        target_id = tab_id or self.active_tab_id
        if target_id is None:
            return None
        idx = self._index_of(target_id)
        if idx is None:
            return None
        source = self.tabs[idx]
        dup = self.new_tab(location=source.location, activate=True)
        dup.view_mode = source.view_mode
        dup.sort_key = source.sort_key
        dup.sort_descending = source.sort_descending
        return dup

    def close_other_tabs(self, keep_tab_id: str | None = None) -> int:
        """Close all tabs except keep_tab_id; returns count closed."""
        target_id = keep_tab_id or self.active_tab_id
        if target_id is None or self._index_of(target_id) is None:
            return 0
        closed_count = 0
        for tab in list(self.tabs):
            if tab.tab_id != target_id:
                self.close_tab(tab.tab_id)
                closed_count += 1
        self.active_tab_id = target_id
        return closed_count

    def to_session_dict(self) -> dict[str, object]:
        """Serialize open tabs and UI preferences for session restore."""
        active_idx = self._index_of(self.active_tab_id) if self.active_tab_id else 0
        return {
            "tabs": [
                {
                    "uri": tab.location.uri,
                    "view_mode": tab.view_mode.value,
                    "sort_key": tab.sort_key.value,
                    "sort_descending": tab.sort_descending,
                }
                for tab in self.tabs
            ],
            "active_index": active_idx or 0,
            "preview_pane_visible": self.preview_pane_visible,
            "show_hidden": self.show_hidden,
            "show_recent_on_home": self.show_recent_on_home,
            "icon_zoom": self.icon_zoom.value,
        }

    @classmethod
    def from_session_dict(cls, data: dict[str, object]) -> FilesWindowModel:
        """Restore a FilesWindowModel from serialized session data, falling back cleanly."""
        raw_tabs = data.get("tabs")
        if not isinstance(raw_tabs, list) or not raw_tabs:
            return cls()
        tabs: list[TabState] = []
        seq = 1
        for entry in raw_tabs:
            if not isinstance(entry, dict):
                continue
            uri = entry.get("uri")
            if not isinstance(uri, str) or not uri.strip():
                continue
            try:
                loc = Location.from_uri(uri)
            except ValueError:
                continue
            try:
                view_mode = ViewMode(str(entry.get("view_mode", ViewMode.LIST.value)))
            except ValueError:
                view_mode = ViewMode.LIST
            try:
                sort_key = SortKey(str(entry.get("sort_key", SortKey.NAME.value)))
            except ValueError:
                sort_key = SortKey.NAME
            tabs.append(
                TabState(
                    tab_id=f"tab-{seq}",
                    location=loc,
                    view_mode=view_mode,
                    sort_key=sort_key,
                    sort_descending=bool(entry.get("sort_descending", False)),
                )
            )
            seq += 1
        if not tabs:
            return cls()
        raw_active = data.get("active_index", 0)
        active_idx = raw_active if isinstance(raw_active, int) and 0 <= raw_active < len(tabs) else 0
        try:
            zoom = IconZoom(str(data.get("icon_zoom", IconZoom.MEDIUM.value)))
        except ValueError:
            zoom = IconZoom.MEDIUM
        return cls(
            tabs=tabs,
            active_tab_id=tabs[active_idx].tab_id,
            preview_pane_visible=bool(data.get("preview_pane_visible", False)),
            show_hidden=bool(data.get("show_hidden", False)),
            show_recent_on_home=bool(data.get("show_recent_on_home", True)),
            icon_zoom=zoom,
            _next_tab_seq=seq,
        )

    def activate_tab(self, tab_id: str) -> TabState:
        """Switch active tab without mutating other tabs' state."""
        idx = self._index_of(tab_id)
        if idx is None:
            raise KeyError(f"Unknown tab_id: {tab_id!r}")
        self.active_tab_id = tab_id
        self.address_bar.cancel_edit()
        return self.tabs[idx]

    def next_tab(self) -> TabState | None:
        """Activate the next tab with wrap-around (Ctrl+Tab)."""
        if not self.tabs or self.active_tab_id is None:
            return None
        idx = self._index_of(self.active_tab_id)
        if idx is None:
            return None
        next_idx = (idx + 1) % len(self.tabs)
        return self.activate_tab(self.tabs[next_idx].tab_id)

    def previous_tab(self) -> TabState | None:
        """Activate the previous tab with wrap-around (Ctrl+Shift+Tab)."""
        if not self.tabs or self.active_tab_id is None:
            return None
        idx = self._index_of(self.active_tab_id)
        if idx is None:
            return None
        prev_idx = (idx - 1) % len(self.tabs)
        return self.activate_tab(self.tabs[prev_idx].tab_id)

    def activate_tab_number(self, one_based: int) -> TabState | None:
        """Jump directly to tab 1..8, or to the last tab for 9 (Ctrl+1..9)."""
        if not self.tabs or one_based < 1:
            return None
        idx = len(self.tabs) - 1 if one_based >= 9 else one_based - 1
        if idx >= len(self.tabs):
            return None
        return self.activate_tab(self.tabs[idx].tab_id)

    def zoom_icons(self, delta: int) -> IconZoom:
        """Step icon zoom preset up (+1) or down (-1)."""
        order = (IconZoom.SMALL, IconZoom.MEDIUM, IconZoom.LARGE)
        idx = order.index(self.icon_zoom)
        next_idx = max(0, min(len(order) - 1, idx + (1 if delta > 0 else -1)))
        self.icon_zoom = order[next_idx]
        return self.icon_zoom

    def reorder_tab(self, from_index: int, to_index: int) -> None:
        """Move a tab from from_index to to_index while preserving active tab identity."""
        count = len(self.tabs)
        if not (0 <= from_index < count) or not (0 <= to_index < count):
            raise IndexError(f"Tab indices out of range: {from_index} -> {to_index} (len={count})")
        if from_index == to_index:
            return
        tab = self.tabs.pop(from_index)
        self.tabs.insert(to_index, tab)

    def reorder_tab_by_id(self, source_tab_id: str, target_tab_id: str) -> bool:
        """Move source_tab_id to target_tab_id's position safely using stable tab IDs."""
        src_idx = self._index_of(source_tab_id)
        dst_idx = self._index_of(target_tab_id)
        if src_idx is None or dst_idx is None:
            return False
        self.reorder_tab(src_idx, dst_idx)
        return True

    def toggle_preview_pane(self) -> bool:
        """Toggle the optional Details/Preview pane and return the new visibility."""
        self.preview_pane_visible = not self.preview_pane_visible
        return self.preview_pane_visible

    def begin_address_edit(self) -> None:
        """Enter editable path mode for the active tab (Ctrl+L)."""
        tab = self.active_tab
        if tab is not None:
            self.address_bar.begin_edit(tab.location)

    def commit_address_edit(self, raw_text: str) -> Location | None:
        """Parse user-entered path/URI and navigate the active tab, or record an error."""
        tab = self.active_tab
        if tab is None:
            return None
        try:
            target = Location.from_uri(raw_text)
        except ValueError as exc:
            self.address_bar.fail_edit(str(exc))
            return None
        tab.navigate(target)
        self.address_bar.cancel_edit()
        return target

    def cancel_address_edit(self) -> None:
        """Escape editable path mode and return to breadcrumbs."""
        self.address_bar.cancel_edit()

    def _index_of(self, tab_id: str) -> int | None:
        for idx, tab in enumerate(self.tabs):
            if tab.tab_id == tab_id:
                return idx
        return None
