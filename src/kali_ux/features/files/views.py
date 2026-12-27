"""GTK3 standalone navigation shell for Kali UX Files (Phases 4–5).

Implements the standalone window, tab strip (new/close/switch/reorder),
breadcrumb address bar, Ctrl+L editable path entry, Home landing view,
basic sidebar, asynchronous GIO directory enumeration, live directory
watching, and desktop default-app file opening.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.features.files.archives import (
    COMPRESS_FORMATS,
    compress_items,
    extract_archive,
    is_archive_name,
    strip_archive_suffix,
)
from kali_ux.features.files.fallback import (
    FallbackTarget,
    discover_native_fallback,
    launch_native_fallback,
)
from kali_ux.features.files.gio_backend import (
    DirectoryLoadResult,
    GioFileOperationsBackend,
    GioHomeDataProvider,
    OpenFileResult,
    describe_mime_type,
    eject_volume_async,
    enumerate_directory_async,
    get_app_gicon,
    get_default_app_for_mime,
    list_all_desktop_apps,
    list_apps_for_mime,
    open_file_uri,
    open_file_with_app,
    open_files_uris,
    open_files_with_app,
    open_terminal_at,
    resolve_mime_gicon,
    run_file_in_terminal,
    run_operation_async,
    set_default_app_for_mime,
    watch_directory,
)
from kali_ux.features.files.home import (
    HomeDataProvider,
    HomeSnapshot,
    PinnedLocation,
    load_gtk_bookmarks,
    pin_location,
    save_gtk_bookmarks,
    unpin_location,
)
from kali_ux.features.files.metadata import (
    MAX_DIRECT_IMAGE_PREVIEW_BYTES,
    PREVIEWABLE_IMAGE_MIMES,
    GioMetadataProvider,
    ItemDetails,
    MetadataProvider,
    SelectionSummary,
    freedesktop_thumbnail_path,
    summarize_selection,
)
from kali_ux.features.files.model import (
    HOME_URI,
    ICON_ZOOM_METRICS,
    TRASH_URI,
    AddressBarMode,
    FileItem,
    FilesWindowModel,
    IconZoom,
    Location,
    SortKey,
    TabLoadState,
    ViewMode,
    find_type_ahead_index,
    rename_stem_selection_end,
)
from kali_ux.features.files.operations import (
    ActionAvailability,
    ClipboardMode,
    ConflictPolicy,
    FileClipboard,
    FileOperationsBackend,
    OperationProgress,
    OperationResult,
    OperationStatus,
    UndoRecord,
    compute_action_availability,
    decode_gnome_copied_files,
    decode_uri_list,
    encode_gnome_copied_files,
    encode_uri_list,
    format_transfer_summary,
    is_same_folder_copy,
    resolve_drop_transfer,
)
from kali_ux.ui.window_state import (
    clamp_geometry_to_workareas,
    parse_window_geometry,
    update_window_geometry_config,
)

DEFAULT_FILES_WIDTH = 1020
DEFAULT_FILES_HEIGHT = 660
MIN_FILES_WIDTH = 720
MIN_FILES_HEIGHT = 460
TAB_DRAG_MIME = "application/x-kali-ux-files-tab"
URI_LIST_MIME = "text/uri-list"
GNOME_COPIED_FILES_MIME = "x-special/gnome-copied-files"


def files_session_path() -> Path:
    """Return XDG state path for persisting open tabs between sessions."""
    state_home = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state")))
    return state_home / "kali-ux" / "files-session.json"


def save_files_session(
    model: FilesWindowModel,
    path: Path | None = None,
    *,
    window_geometry: dict[str, object] | None = None,
) -> None:
    """Persist UI preferences and window geometry to XDG state (tabs are not resurrected)."""
    target = path or files_session_path()
    payload: dict[str, object] = {
        "preview_pane_visible": model.preview_pane_visible,
        "show_hidden": model.show_hidden,
        "show_recent_on_home": model.show_recent_on_home,
        "icon_zoom": model.icon_zoom.value,
    }
    if window_geometry is not None:
        payload["window"] = window_geometry
    elif target.is_file():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and "window" in existing:
                payload["window"] = existing["window"]
        except (OSError, ValueError):
            pass
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass


def load_files_session_raw(path: Path | None = None) -> dict[str, object]:
    """Load the raw session JSON dict (window geometry + UI preferences)."""
    target = path or files_session_path()
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def load_files_session(path: Path | None = None) -> FilesWindowModel:
    """Create a fresh window landing on Home while restoring saved UI preferences."""
    raw = load_files_session_raw(path)
    model = FilesWindowModel()
    if not raw:
        return model
    model.preview_pane_visible = bool(raw.get("preview_pane_visible", False))
    model.show_hidden = bool(raw.get("show_hidden", False))
    model.show_recent_on_home = bool(raw.get("show_recent_on_home", True))
    try:
        model.icon_zoom = IconZoom(str(raw.get("icon_zoom", IconZoom.MEDIUM.value)))
    except ValueError:
        model.icon_zoom = IconZoom.MEDIUM
    return model


def _load_files_gtk3():
    """Load GTK 3 / GDK 3 / GLib / Pango explicitly without requiring Wnck."""
    try:
        import gi
    except ImportError as exc:
        raise RuntimeError(
            "Kali UX Files needs PyGObject and GTK3. "
            "Install python3-gi and gir1.2-gtk-3.0 from apt."
        ) from exc

    try:
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("Pango", "1.0")
        from gi.repository import Gdk, GLib, Gtk, Pango
    except (ValueError, gi.RepositoryError) as exc:
        raise RuntimeError(
            "Kali UX Files needs a consistent GTK3 stack. "
            "Install python3-gi and gir1.2-gtk-3.0 from apt."
        ) from exc

    return Gdk, GLib, Gtk, Pango


def default_sidebar_places(home_dir: Path | None = None) -> list[PinnedLocation]:
    """Build the default XDG / local places list for the sidebar and Home view."""
    base = home_dir or Path.home()
    candidates = [
        ("Home (~)", base, "user-home"),
        ("Desktop", base / "Desktop", "user-desktop"),
        ("Documents", base / "Documents", "folder-documents"),
        ("Downloads", base / "Downloads", "folder-download"),
        ("Pictures", base / "Pictures", "folder-pictures"),
        ("Music", base / "Music", "folder-music"),
        ("Videos", base / "Videos", "folder-videos"),
    ]
    places: list[PinnedLocation] = []
    for label, path, icon in candidates:
        if path.exists() and path.is_dir():
            places.append(
                PinnedLocation(
                    label=label,
                    uri=Location.from_path(path).uri,
                    icon_name=icon,
                    is_xdg_default=True,
                )
            )
    if not places:
        places.append(
            PinnedLocation(
                label="Root (/)",
                uri=Location.from_path("/").uri,
                icon_name="drive-harddisk",
                is_xdg_default=True,
            )
        )
    return places


def build_default_home_provider(home_dir: Path | None = None) -> HomeDataProvider:
    """Create a HomeDataProvider combining XDG places, GTK/GIO recent files, and GIO volumes."""
    places = default_sidebar_places(home_dir=home_dir)
    return GioHomeDataProvider(pinned=places)


def load_local_directory_preview(uri: str, *, show_hidden: bool = False) -> list[FileItem]:
    """Synchronous local-directory helper retained for unit tests and fallbacks."""
    loc = Location.from_uri(uri)
    path_str = loc.posix_path
    if path_str is None:
        return []
    path = Path(path_str)
    if not path.exists():
        raise FileNotFoundError(f"Location no longer exists: {path_str}")
    if not path.is_dir():
        raise NotADirectoryError(f"Not a directory: {path_str}")

    items: list[FileItem] = []
    with os.scandir(path) as entries:
        for entry in entries:
            name = entry.name
            is_hidden = name.startswith(".")
            if is_hidden and not show_hidden:
                continue
            try:
                is_symlink = entry.is_symlink()
                is_dir = entry.is_dir(follow_symlinks=True)
                stat = entry.stat(follow_symlinks=True)
                size = 0 if is_dir else stat.st_size
                mtime = stat.st_mtime
            except OSError:
                is_symlink = entry.is_symlink()
                is_dir = False
                size = 0
                mtime = None
            entry_loc = Location.from_path(entry.path)
            items.append(
                FileItem(
                    uri=entry_loc.uri,
                    name=name,
                    is_dir=is_dir,
                    size=size,
                    modified_ts=mtime,
                    mime_type="inode/directory" if is_dir else "application/octet-stream",
                    is_hidden=is_hidden,
                    is_symlink=is_symlink,
                )
            )

    items.sort(key=lambda item: (not item.is_dir, item.name.lower()))
    return items


def format_size(size_bytes: int, *, is_dir: bool = False) -> str:
    """Format file byte size cleanly for the list view."""
    if is_dir:
        return "—"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    value = float(size_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0:
            return f"{value:.1f} {unit}"
    return f"{value:.1f} PB"


def format_modified_ts(ts: float | None) -> str:
    """Format a POSIX modification timestamp concisely for the list view."""
    if ts is None:
        return "—"
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "—"


def build_files_css(tokens: DesignTokens | None = None) -> str:
    """Return theme-respecting GTK3 CSS for the Kali UX Files shell."""
    t = tokens or DesignTokens()
    transition_rule = (
        f"transition: background-color {t.effective_transition_ms}ms ease;"
        if t.effective_transition_ms > 0
        else "transition: none;"
    )
    return (
        build_css(t)
        + f"""
.files-window {{
    background-color: @theme_base_color;
    color: @theme_fg_color;
}}
.files-tab-strip {{
    padding: 6px {t.space_sm}px 0 {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: shade(@theme_bg_color, 0.94);
}}
.files-tab-pill {{
    border-radius: 8px 8px 0 0;
    padding: 4px {t.space_sm}px;
    border: 1px solid transparent;
    border-bottom: none;
    background-color: transparent;
    {transition_rule}
}}
.files-tab-pill:hover {{
    background-color: alpha(@theme_fg_color, 0.06);
}}
.files-tab-pill-active {{
    background-color: @theme_base_color;
    border-color: alpha(@theme_fg_color, 0.13);
    font-weight: 600;
}}
.files-nav-bar {{
    padding: 6px {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.08);
    background-color: @theme_base_color;
}}
.files-command-bar {{
    padding: 4px {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: alpha(@theme_base_color, 0.96);
}}
.files-transfer-card {{
    margin: 6px {t.space_md}px;
    padding: 10px 14px;
    border-radius: {t.radius_md}px;
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_selected_bg_color, 0.35);
}}
.files-transfer-bar trough {{
    min-height: 6px;
    border-radius: 999px;
    background-color: alpha(@theme_fg_color, 0.12);
}}
.files-transfer-bar progress {{
    min-height: 6px;
    border-radius: 999px;
    background-color: @theme_selected_bg_color;
}}
.files-listbox {{
    background-color: @theme_base_color;
    padding: 4px 0;
}}
.files-listbox row {{
    border-radius: 8px;
    margin: 1px 8px;
    {transition_rule}
}}
.files-listbox row:hover {{
    background-color: alpha(@theme_fg_color, 0.05);
}}
.files-listbox row:selected {{
    background-image: none;
    background-color: alpha(@theme_selected_bg_color, 0.30);
    border: 1px solid @theme_selected_bg_color;
    color: @theme_fg_color;
}}
.files-flowbox {{
    background-color: @theme_base_color;
}}
.files-flowbox flowboxchild {{
    border-radius: 8px;
    padding: 2px;
    border: 1px solid transparent;
    {transition_rule}
}}
.files-flowbox flowboxchild:selected {{
    background-image: none;
    background-color: alpha(@theme_selected_bg_color, 0.30);
    border: 1px solid @theme_selected_bg_color;
    color: @theme_fg_color;
}}
.files-flowbox flowboxchild:selected .files-icon-tile {{
    background-color: alpha(@theme_selected_bg_color, 0.16);
}}
.files-cmd-btn {{
    padding: 5px {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    border: 1px solid transparent;
    background: transparent;
    {transition_rule}
}}
.files-cmd-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
}}
.files-cmd-btn:focus,
.files-crumb-btn:focus,
.files-sidebar-btn:focus {{
    outline: 2px solid @theme_selected_bg_color;
    outline-offset: -2px;
}}
.files-cmd-btn-active {{
    background-color: alpha(@theme_selected_bg_color, 0.22);
    border-color: alpha(@theme_selected_bg_color, 0.40);
}}
.files-address-box {{
    border-radius: {t.radius_sm}px;
    border: 1px solid alpha(@theme_fg_color, 0.16);
    background-color: alpha(@theme_bg_color, 0.55);
    padding: 2px {t.space_xs}px;
}}
.files-crumb-btn {{
    padding: 2px {t.space_xs}px;
    border-radius: {t.radius_sm}px;
    border: none;
    background: transparent;
    {transition_rule}
}}
.files-crumb-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
}}
.files-sidebar {{
    padding: {t.space_sm}px;
    border-right: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: shade(@theme_bg_color, 0.94);
}}
.files-sidebar-btn {{
    padding: 6px {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    border: none;
    background: transparent;
    {transition_rule}
}}
.files-sidebar-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
}}
.files-sidebar-btn-active {{
    background-color: alpha(@theme_selected_bg_color, 0.22);
    font-weight: 600;
}}
.files-row {{
    padding: 7px {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    margin: 1px {t.space_xs}px;
}}
.files-text-preview {{
    font-family: monospace;
    font-size: {t.font_caption_pt}pt;
    padding: {t.space_sm}px;
    border-radius: {t.radius_sm}px;
    background-color: alpha(@theme_base_color, 0.78);
    border: 1px solid alpha(@theme_fg_color, 0.12);
}}
.files-search-entry {{
    border-radius: {t.radius_sm}px;
}}
.files-col-header {{
    padding: 4px {t.space_sm}px;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.12);
    background-color: alpha(@theme_bg_color, 0.90);
    font-size: {t.font_caption_pt}pt;
    font-weight: 600;
}}
.files-broken-symlink {{
    opacity: 0.55;
    font-style: italic;
}}
.files-menu-heading {{
    font-size: {t.font_caption_pt}pt;
    font-weight: 700;
    opacity: 0.65;
    padding: 4px 8px 2px 8px;
}}
.files-menu-check {{
    padding: 5px 8px;
    border-radius: 6px;
}}
.files-menu-check:hover {{
    background-color: alpha(@theme_fg_color, 0.06);
}}
.files-menu-accel {{
    font-size: {t.font_caption_pt}pt;
    opacity: 0.55;
}}
.files-icon-tile {{
    padding: 6px 4px;
    border-radius: {t.radius_sm}px;
    border: 1px solid transparent;
    {transition_rule}
}}
.files-icon-tile:hover {{
    background-color: alpha(@theme_fg_color, 0.06);
}}
.files-details-pane {{
    padding: {t.space_md}px;
    border-left: 1px solid alpha(@theme_fg_color, 0.10);
    background-color: alpha(@theme_bg_color, 0.94);
}}
.files-context-quick-row {{
    padding: {t.space_xs}px;
}}
.files-status-bar {{
    padding: {t.space_xs}px {t.space_md}px;
    border-top: 1px solid alpha(@theme_fg_color, 0.10);
    font-size: {t.font_caption_pt}pt;
    opacity: 0.82;
}}
.files-error-banner {{
    padding: {t.space_xs}px {t.space_md}px;
    background-color: alpha(@error_color, 0.16);
    border-bottom: 1px solid alpha(@error_color, 0.35);
}}
"""
    )


class GtkDesktopClipboardBridge:
    """Bridges Kali UX Files clipboard with GTK/X11 (x-special/gnome-copied-files + text/uri-list)."""

    def __init__(self, Gdk, Gtk) -> None:
        self._Gdk = Gdk
        self._Gtk = Gtk
        self._gnome_atom = Gdk.Atom.intern(GNOME_COPIED_FILES_MIME, False)
        self._uri_atom = Gdk.Atom.intern(URI_LIST_MIME, False)
        self._text_atom = Gdk.Atom.intern("UTF8_STRING", False)
        self._payload_gnome = ""
        self._payload_uris = ""
        self._payload_text = ""

    def publish(self, mode: ClipboardMode, uris: Sequence[str]) -> None:
        Gtk, Gdk = self._Gtk, self._Gdk
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self._payload_gnome = encode_gnome_copied_files(mode, uris)
        self._payload_uris = encode_uri_list(uris)
        self._payload_text = "\n".join(Location.from_uri(u).posix_path or u for u in uris)

        targets = [
            Gtk.TargetEntry.new(GNOME_COPIED_FILES_MIME, 0, 1),
            Gtk.TargetEntry.new(URI_LIST_MIME, 0, 2),
            Gtk.TargetEntry.new("UTF8_STRING", 0, 3),
        ]

        def _get_func(_cb, sel, info, _data=None) -> None:
            if info == 1:
                sel.set(self._gnome_atom, 8, self._payload_gnome.encode("utf-8"))
            elif info == 2:
                sel.set(self._uri_atom, 8, self._payload_uris.encode("utf-8"))
            else:
                sel.set_text(self._payload_text, -1)

        def _clear_func(_cb, _data=None) -> None:
            pass

        cb.set_with_data(targets, _get_func, _clear_func)
        cb.store()

    def read(self) -> tuple[ClipboardMode, tuple[str, ...]] | None:
        Gtk, Gdk = self._Gtk, self._Gdk
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        try:
            raw_gnome = cb.wait_for_contents(self._gnome_atom)
            if raw_gnome is not None:
                data = raw_gnome.get_data()
                if data:
                    parsed = decode_gnome_copied_files(bytes(data).decode("utf-8", errors="replace"))
                    if parsed is not None:
                        return parsed
            raw_uris = cb.wait_for_contents(self._uri_atom)
            if raw_uris is not None:
                data = raw_uris.get_data()
                if data:
                    uris = decode_uri_list(bytes(data).decode("utf-8", errors="replace"))
                    if uris:
                        return ClipboardMode.COPY, uris
        except Exception:
            return None
        return None


class FilesShellController:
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

    def create_file_async(
        self,
        name: str,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Create a new empty file off the GTK main thread."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_create_folder:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Cannot create a file in this location.",
            )
            if on_done is not None:
                on_done(res)
            return
        parent_uri = tab.location.uri
        self.active_progress = OperationProgress(
            operation="create file",
            current_index=1,
            total_items=1,
            current_name=name.strip(),
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.create_file(parent_uri, name, cancellable=cancellable)
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Creating empty files requires the GIO backend.",
            )

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Created '{name.strip()}'"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(_worker, on_complete=_on_complete)

    def duplicate_selected(self) -> OperationResult:
        """Synchronous duplicate helper (creates a KEEP_BOTH copy in the active folder)."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_copy:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select one or more items to duplicate.",
            )
        result = self.ops_backend.copy(
            list(tab.selection), tab.location.uri, conflict=ConflictPolicy.KEEP_BOTH
        )
        self._handle_operation_result(result)
        return result

    def duplicate_selected_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Duplicate selected items in the active folder asynchronously."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_copy:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select one or more items to duplicate.",
            )
            if on_done is not None:
                on_done(res)
            return
        self._transfer_uris_async(
            list(tab.selection),
            tab.location.uri,
            is_move=False,
            conflict=ConflictPolicy.KEEP_BOTH,
            clear_clipboard_on_move=False,
            on_done=on_done,
        )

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

    def make_link_async(
        self,
        target_uri: str,
        dest_dir_uri: str | None = None,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Create a symbolic link in dest_dir_uri (or the active folder) off the UI thread."""
        tab = self.model.active_tab
        target_dir = dest_dir_uri or (tab.location.uri if tab is not None else None)
        if not target_dir or target_dir == HOME_URI:
            return
        self.active_progress = OperationProgress(
            operation="create link",
            current_index=1,
            total_items=1,
            current_name=Location.from_uri(target_uri).label,
        )
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.create_symlink(target_uri, target_dir, cancellable=cancellable)
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Creating symlinks requires the GIO backend.",
            )

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = "Created symbolic link"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(_worker, on_complete=_on_complete)

    def compress_selected_async(
        self,
        archive_name: str,
        *,
        fmt: str = "zip",
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Compress selected items into an archive in the active folder asynchronously."""
        tab = self.model.active_tab
        if tab is None or not tab.selection or tab.location.posix_path is None:
            return
        uris = list(tab.selection)
        dest_path = Path(tab.location.posix_path) / archive_name
        self.active_progress = OperationProgress(
            operation="compress",
            current_index=0,
            total_items=len(uris),
            current_name=archive_name,
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, progress_cb):
            return compress_items(
                uris,
                dest_path,
                fmt=fmt,
                cancellable=cancellable,
                on_progress=progress_cb,
            )

        def _on_progress(prog: OperationProgress) -> None:
            self.active_progress = prog
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Created {archive_name}"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker, on_progress=_on_progress, on_complete=_on_complete
        )

    def extract_archive_async(
        self,
        archive_uri: str,
        dest_dir_uri: str | None = None,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Extract an archive asynchronously using our built-in Transfer Card."""
        self.active_progress = OperationProgress(
            operation="extract",
            current_index=0,
            total_items=1,
            current_name=Location.from_uri(archive_uri).label,
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, progress_cb):
            return extract_archive(
                archive_uri,
                dest_dir_uri=dest_dir_uri,
                cancellable=cancellable,
                on_progress=progress_cb,
            )

        def _on_progress(prog: OperationProgress) -> None:
            self.active_progress = prog
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Extracted {Location.from_uri(archive_uri).label}"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker, on_progress=_on_progress, on_complete=_on_complete
        )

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

    def delete_permanently_selected_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_permanent_delete:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select one or more items to delete permanently.",
            )
            if on_done is not None:
                on_done(res)
            return
        uris = list(tab.selection)
        self.active_progress = OperationProgress(
            operation="delete",
            current_index=0,
            total_items=len(uris),
            current_name="",
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.delete_permanently(
                    uris, cancellable=cancellable, on_progress=progress_cb
                )
            return backend.move_to_trash(uris)

        def _on_progress(prog: OperationProgress) -> None:
            self.active_progress = prog
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Permanently deleted {len(result.affected_uris)} item(s)"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker, on_progress=_on_progress, on_complete=_on_complete
        )

    def restore_selected_from_trash_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_restore_from_trash:
            return
        uris = list(tab.selection)
        self.active_progress = OperationProgress(
            operation="restore",
            current_index=0,
            total_items=len(uris),
            current_name="",
        )
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.restore_from_trash(uris, cancellable=cancellable)
            return OperationResult(status=OperationStatus.FAILED, error_message="Trash unavailable.")

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Restored {len(result.affected_uris)} item(s) from Trash"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(_worker, on_complete=_on_complete)

    def empty_trash_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        if not self.action_availability().can_empty_trash:
            return
        self.active_progress = OperationProgress(
            operation="empty trash",
            current_index=1,
            total_items=1,
            current_name="Trash",
        )
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.empty_trash(cancellable=cancellable)
            return OperationResult(status=OperationStatus.FAILED, error_message="Trash unavailable.")

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = "Trash emptied"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(_worker, on_complete=_on_complete)

    @property
    def can_undo(self) -> bool:
        return bool(self.undo_stack) and self.active_progress is None

    def set_search_query(self, query: str) -> None:
        """Apply folder-scoped live search filter to the active tab."""
        tab = self.model.active_tab
        if tab is None:
            return
        if tab.search_query == query:
            return
        tab.set_search_query(query)
        self._notify()

    def clear_search(self) -> None:
        self.set_search_query("")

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

    def _effective_clipboard(self) -> FileClipboard:
        """Return clipboard populated from desktop bridge (if available) or window-local clipboard."""
        if self._clipboard_bridge is not None:
            external = self._clipboard_bridge.read()
            if external is not None:
                mode, uris = external
                merged = FileClipboard(mode=mode, uris=uris)
                return merged
        return self.clipboard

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

    def action_availability(self) -> ActionAvailability:
        """Compute which file actions are currently enabled."""
        return compute_action_availability(
            self.model.active_tab,
            self._effective_clipboard(),
            busy=(self.active_progress is not None),
        )

    def cancel_active_operation(self) -> None:
        """Cancel any in-flight file copy/move/trash operation."""
        if self._active_op_cancellable is not None:
            try:
                self._active_op_cancellable.cancel()
            except Exception:
                pass

    def create_folder(self, name: str) -> OperationResult:
        """Synchronous create-folder helper (used in headless tests; GTK UI uses create_folder_async)."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_create_folder:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Cannot create a folder in this location.",
            )
        result = self.ops_backend.create_folder(tab.location.uri, name)
        self._handle_operation_result(result)
        return result

    def create_folder_async(
        self,
        name: str,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Create a folder off the GTK main thread via run_operation_async."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_create_folder:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Cannot create a folder in this location.",
            )
            if on_done is not None:
                on_done(res)
            return
        parent_uri = tab.location.uri
        self.active_progress = OperationProgress(
            operation="create folder",
            current_index=1,
            total_items=1,
            current_name=name.strip(),
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.create_folder(parent_uri, name, cancellable=cancellable)
            return backend.create_folder(parent_uri, name)

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker,
            on_complete=_on_complete,
        )

    def rename_selected(self, new_name: str) -> OperationResult:
        """Synchronous rename helper (used in headless tests; GTK UI uses rename_selected_async)."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_rename:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select a single item to rename.",
            )
        old_uri = tab.selection[0]
        old_name = Location.from_uri(old_uri).label
        result = self.ops_backend.rename(old_uri, new_name)
        if result.status == OperationStatus.COMPLETED and result.affected_uris:
            self.undo_stack.append(
                UndoRecord(
                    kind="rename",
                    description=f"Rename '{old_name}'",
                    source_uri=result.affected_uris[0],
                    target_value=old_name,
                )
            )
        self._handle_operation_result(result)
        return result

    def rename_selected_async(
        self,
        new_name: str,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Rename the selected item off the GTK main thread via run_operation_async."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_rename:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select a single item to rename.",
            )
            if on_done is not None:
                on_done(res)
            return
        target_uri = tab.selection[0]
        old_name = Location.from_uri(target_uri).label
        self.active_progress = OperationProgress(
            operation="rename",
            current_index=1,
            total_items=1,
            current_name=new_name.strip(),
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.rename(target_uri, new_name, cancellable=cancellable)
            return backend.rename(target_uri, new_name)

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if result.status == OperationStatus.COMPLETED and result.affected_uris:
                self.undo_stack.append(
                    UndoRecord(
                        kind="rename",
                        description=f"Rename '{old_name}'",
                        source_uri=result.affected_uris[0],
                        target_value=old_name,
                    )
                )
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker,
            on_complete=_on_complete,
        )

    def copy_selected(self) -> bool:
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_copy:
            return False
        self.clipboard.set_copy(tab.selection)
        if self._clipboard_bridge is not None:
            self._clipboard_bridge.publish(ClipboardMode.COPY, self.clipboard.uris)
        self.transient_error = None
        n = len(self.clipboard.uris)
        self.status_notice = f"Copied {n} {'item' if n == 1 else 'items'}"
        self._notify()
        return True

    def cut_selected(self) -> bool:
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_cut:
            return False
        self.clipboard.set_cut(tab.selection)
        if self._clipboard_bridge is not None:
            self._clipboard_bridge.publish(ClipboardMode.CUT, self.clipboard.uris)
        self.transient_error = None
        n = len(self.clipboard.uris)
        self.status_notice = f"Cut {n} {'item' if n == 1 else 'items'}"
        self._notify()
        return True

    def paste(self, *, conflict: ConflictPolicy = ConflictPolicy.ASK) -> OperationResult:
        """Synchronous paste helper (used in headless tests; GTK UI uses paste_async)."""
        tab = self.model.active_tab
        effective = self._effective_clipboard()
        if tab is None or not compute_action_availability(tab, effective, busy=(self.active_progress is not None)).can_paste:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Nothing to paste into this location.",
            )
        uris = list(effective.uris)
        is_cut = effective.mode == ClipboardMode.CUT
        effective_conflict = conflict
        if effective_conflict == ConflictPolicy.ASK and is_same_folder_copy(
            effective.mode, uris, tab.location.uri
        ):
            effective_conflict = ConflictPolicy.KEEP_BOTH
        if is_cut:
            orig_parents = [Location.from_uri(u).parent() for u in uris]
            result = self.ops_backend.move(uris, tab.location.uri, conflict=effective_conflict)
            if result.status == OperationStatus.COMPLETED:
                self.clipboard.clear()
                pairs = tuple(
                    (new_u, p.uri)
                    for new_u, p in zip(result.affected_uris, orig_parents)
                    if p is not None
                )
                if pairs:
                    self.undo_stack.append(
                        UndoRecord(kind="move", description="Move items", moved_pairs=pairs)
                    )
        else:
            result = self.ops_backend.copy(uris, tab.location.uri, conflict=effective_conflict)
        self._handle_operation_result(result)
        return result

    def paste_async(
        self,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        tab = self.model.active_tab
        effective = self._effective_clipboard()
        if tab is None or not compute_action_availability(tab, effective, busy=(self.active_progress is not None)).can_paste:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Nothing to paste into this location.",
            )
            if on_done is not None:
                on_done(res)
            return
        effective_conflict = conflict
        if effective_conflict == ConflictPolicy.ASK and is_same_folder_copy(
            effective.mode, effective.uris, tab.location.uri
        ):
            effective_conflict = ConflictPolicy.KEEP_BOTH
        self._transfer_uris_async(
            list(effective.uris),
            tab.location.uri,
            is_move=(effective.mode == ClipboardMode.CUT),
            conflict=effective_conflict,
            clear_clipboard_on_move=True,
            on_done=on_done,
        )

    def drop_uris_into_sync(
        self,
        drag_uris: Sequence[str],
        dest_dir_uri: str,
        *,
        copy_requested: bool = False,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> OperationResult:
        """Synchronous drag-and-drop transfer helper for headless tests."""
        resolved = resolve_drop_transfer(drag_uris, dest_dir_uri, copy_requested=copy_requested)
        if resolved is None:
            return OperationResult(status=OperationStatus.COMPLETED)
        mode, uris = resolved
        if mode == ClipboardMode.CUT:
            orig_parents = [Location.from_uri(u).parent() for u in uris]
            result = self.ops_backend.move(list(uris), dest_dir_uri, conflict=conflict)
            if result.status == OperationStatus.COMPLETED:
                pairs = tuple(
                    (new_u, p.uri)
                    for new_u, p in zip(result.affected_uris, orig_parents)
                    if p is not None
                )
                if pairs:
                    self.undo_stack.append(
                        UndoRecord(kind="move", description="Move items", moved_pairs=pairs)
                    )
        else:
            result = self.ops_backend.copy(list(uris), dest_dir_uri, conflict=conflict)
        self._handle_operation_result(result)
        return result

    def drop_uris_into_async(
        self,
        drag_uris: Sequence[str],
        dest_dir_uri: str,
        *,
        copy_requested: bool = False,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Execute a file drag-and-drop transfer asynchronously."""
        resolved = resolve_drop_transfer(drag_uris, dest_dir_uri, copy_requested=copy_requested)
        if resolved is None:
            if on_done is not None:
                on_done(OperationResult(status=OperationStatus.COMPLETED))
            return
        mode, uris = resolved
        self._transfer_uris_async(
            list(uris),
            dest_dir_uri,
            is_move=(mode == ClipboardMode.CUT),
            conflict=conflict,
            clear_clipboard_on_move=False,
            on_done=on_done,
        )

    def _transfer_uris_async(
        self,
        uris: list[str],
        dest_uri: str,
        *,
        is_move: bool,
        conflict: ConflictPolicy,
        clear_clipboard_on_move: bool,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        op_name = "move" if is_move else "copy"
        orig_parents = [Location.from_uri(u).parent() for u in uris] if is_move else []
        self.active_progress = OperationProgress(
            operation=op_name,
            current_index=0,
            total_items=len(uris),
            current_name="",
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                if is_move:
                    return backend.move(
                        uris,
                        dest_uri,
                        conflict=conflict,
                        cancellable=cancellable,
                        on_progress=progress_cb,
                    )
                return backend.copy(
                    uris,
                    dest_uri,
                    conflict=conflict,
                    cancellable=cancellable,
                    on_progress=progress_cb,
                )
            return (
                backend.move(uris, dest_uri, conflict=conflict)
                if is_move
                else backend.copy(uris, dest_uri, conflict=conflict)
            )

        def _on_progress(prog: OperationProgress) -> None:
            self.active_progress = prog
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            if is_move and result.status == OperationStatus.COMPLETED:
                if clear_clipboard_on_move:
                    self.clipboard.clear()
                pairs = tuple(
                    (new_u, p.uri)
                    for new_u, p in zip(result.affected_uris, orig_parents)
                    if p is not None
                )
                if pairs:
                    self.undo_stack.append(
                        UndoRecord(kind="move", description="Move items", moved_pairs=pairs)
                    )
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker,
            on_progress=_on_progress,
            on_complete=_on_complete,
        )

    def undo_last(self) -> OperationResult:
        """Synchronous undo helper for the most recent reversible rename/move."""
        if not self.undo_stack:
            return OperationResult(status=OperationStatus.FAILED, error_message="Nothing to undo.")
        record = self.undo_stack.pop()
        result = self._execute_undo_record(record)
        self._handle_operation_result(result)
        return result

    def undo_last_async(self, *, on_done: Callable[[OperationResult], None] | None = None) -> None:
        """Undo the most recent rename or move asynchronously."""
        if not self.undo_stack or self.active_progress is not None:
            res = OperationResult(status=OperationStatus.FAILED, error_message="Nothing to undo.")
            if on_done is not None:
                on_done(res)
            return
        record = self.undo_stack.pop()
        self.active_progress = OperationProgress(
            operation="undo",
            current_index=1,
            total_items=1,
            current_name=record.description,
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, _progress_cb):
            return self._execute_undo_record(record, cancellable=cancellable)

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(_worker, on_complete=_on_complete)

    def _execute_undo_record(self, record: UndoRecord, *, cancellable=None) -> OperationResult:
        backend = self.ops_backend
        if record.kind == "rename" and record.source_uri and record.target_value:
            if isinstance(backend, GioFileOperationsBackend):
                return backend.rename(record.source_uri, record.target_value, cancellable=cancellable)
            return backend.rename(record.source_uri, record.target_value)
        if record.kind == "move" and record.moved_pairs:
            affected: list[str] = []
            errors: list[str] = []
            for current_uri, orig_parent_uri in record.moved_pairs:
                res = (
                    backend.move(
                        [current_uri],
                        orig_parent_uri,
                        conflict=ConflictPolicy.KEEP_BOTH,
                        cancellable=cancellable,
                    )
                    if isinstance(backend, GioFileOperationsBackend)
                    else backend.move([current_uri], orig_parent_uri, conflict=ConflictPolicy.KEEP_BOTH)
                )
                affected.extend(res.affected_uris)
                if res.status != OperationStatus.COMPLETED and res.error_message:
                    errors.append(res.error_message)
            if errors and affected:
                return OperationResult(
                    status=OperationStatus.PARTIAL,
                    affected_uris=tuple(affected),
                    error_message="; ".join(errors),
                )
            if errors:
                return OperationResult(status=OperationStatus.FAILED, error_message="; ".join(errors))
            return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))
        return OperationResult(status=OperationStatus.FAILED, error_message="Unsupported undo record.")

    def trash_selected(self) -> OperationResult:
        """Synchronous trash helper (used in headless tests; GTK UI uses trash_selected_async)."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_trash:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select one or more items to move to Trash.",
            )
        result = self.ops_backend.move_to_trash(list(tab.selection))
        self._handle_operation_result(result)
        return result

    def trash_selected_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_trash:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select one or more items to move to Trash.",
            )
            if on_done is not None:
                on_done(res)
            return
        uris = list(tab.selection)
        self.active_progress = OperationProgress(
            operation="trash",
            current_index=0,
            total_items=len(uris),
            current_name="",
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.move_to_trash(
                    uris,
                    cancellable=cancellable,
                    on_progress=progress_cb,
                )
            return backend.move_to_trash(uris)

        def _on_progress(prog: OperationProgress) -> None:
            self.active_progress = prog
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self.active_progress = None
            self._active_op_cancellable = None
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        self._active_op_cancellable = run_operation_async(
            _worker,
            on_progress=_on_progress,
            on_complete=_on_complete,
        )

    def _handle_operation_result(self, result: OperationResult) -> None:
        if result.status in (OperationStatus.COMPLETED, OperationStatus.PARTIAL):
            self.transient_error = result.error_message if result.status == OperationStatus.PARTIAL else None
            self.refresh_active_tab()
        elif result.status == OperationStatus.CANCELLED:
            self.transient_error = "Operation cancelled."
            self.refresh_active_tab()
        elif result.status == OperationStatus.FAILED:
            self.transient_error = result.error_message or "File operation failed."
            self._notify()
        else:
            # CONFLICT is surfaced directly to the caller/UI for resolution.
            self._notify()

    def cancel_pending_load(self) -> None:
        """Cancel any in-flight async directory enumeration."""
        if self._active_cancellable is not None:
            try:
                self._active_cancellable.cancel()
            except Exception:
                pass
            self._active_cancellable = None

    def refresh_active_tab(self) -> None:
        """Populate the active tab's items (async via GIO when configured) or Home snapshot."""
        self.cancel_pending_load()
        self._load_seq += 1
        seq = self._load_seq

        tab = self.model.active_tab
        if tab is None:
            return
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

    def clear_transient_error(self) -> None:
        self.transient_error = None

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

    def _notify(self) -> None:
        if self._on_state_changed is not None:
            self._on_state_changed()


class FilesWindowShell:
    """Standalone GTK3 navigation shell wired to async GIO browsing."""

    def __init__(
        self,
        model: FilesWindowModel | None = None,
        *,
        controller: FilesShellController | None = None,
        tokens: DesignTokens | None = None,
        gtk_stack=None,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self._gtk_stack = gtk_stack
        self.window = None
        self._dir_monitor = None
        self._watched_uri: str | None = None
        self._monitor_debounce_id: int | None = None
        self._preview_seq = 0
        self._icons_thumb_seq = 0
        self._render_seq = 0
        self._last_content_render_key = None
        self._notice_timer_id: int | None = None
        self._type_ahead_buf = ""
        self._type_ahead_timer_id: int | None = None
        self._window_geometry_cfg: dict[str, object] = {}
        self._window_maximized = False
        self._last_normal_geometry: tuple[int | None, int | None, int, int] | None = None
        self._geometry_save_timer_id: int | None = None
        self._restoring_geometry = True
        self._rubber_band_start: tuple[float, float] | None = None
        self._rubber_band_current: tuple[float, float] | None = None
        self._list_rubber_start: tuple[float, float] | None = None
        self._list_rubber_current: tuple[float, float] | None = None
        self._selection_anchor_index: int | None = None
        self._pending_single_select: tuple[object, bool] | None = None
        self._context_popover = None
        self.controller = controller or FilesShellController(
            model=model,
            async_loader=enumerate_directory_async,
            defer_initial_load=True,
            on_state_changed=self._on_controller_state_changed,
        )
        self.model = self.controller.model

    def build_window(self):
        """Construct and wire the GTK3 window without starting the main loop."""
        Gdk, GLib, Gtk, Pango = self._gtk_stack or _load_files_gtk3()
        self._Gdk, self._GLib, self._Gtk, self._Pango = Gdk, GLib, Gtk, Pango
        if self.controller._clipboard_bridge is None:
            self.controller._clipboard_bridge = GtkDesktopClipboardBridge(Gdk, Gtk)
        self._syncing_search = False

        win = Gtk.Window(title="Kali UX Files")
        win.get_style_context().add_class("files-window")
        win.set_default_size(DEFAULT_FILES_WIDTH, DEFAULT_FILES_HEIGHT)
        win.set_size_request(MIN_FILES_WIDTH, MIN_FILES_HEIGHT)
        win.set_icon_name("system-file-manager")
        if hasattr(win, "set_wmclass"):
            win.set_wmclass("kali-ux-files", "Kali UX Files")
        win.connect("key-press-event", self._on_key_press)
        win.connect("button-press-event", self._on_window_button_press)
        win.connect("configure-event", self._on_window_configure)
        win.connect("window-state-event", self._on_window_state)
        win.connect("delete-event", self._on_window_delete)
        win.connect("destroy", self._on_window_destroy)
        self.window = win
        self._restore_window_geometry()

        self._install_css()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        win.add(root)

        # 1. Scrollable tab strip (handles 10+ open tabs cleanly without widening window)
        tab_scroll = Gtk.ScrolledWindow()
        tab_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        tab_scroll.set_shadow_type(Gtk.ShadowType.NONE)
        self._tab_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._tab_strip.get_style_context().add_class("files-tab-strip")
        tab_scroll.add(self._tab_strip)
        root.pack_start(tab_scroll, False, False, 0)

        # 2. Navigation + Breadcrumb / Ctrl+L address bar
        nav_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        nav_bar.get_style_context().add_class("files-nav-bar")
        root.pack_start(nav_bar, False, False, 0)

        self._back_btn = Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON)
        self._back_btn.set_tooltip_text("Back (Alt+Left)")
        self._back_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._back_btn.connect("clicked", lambda *_: self._go_back())
        nav_bar.pack_start(self._back_btn, False, False, 0)

        self._fwd_btn = Gtk.Button.new_from_icon_name("go-next-symbolic", Gtk.IconSize.BUTTON)
        self._fwd_btn.set_tooltip_text("Forward (Alt+Right)")
        self._fwd_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._fwd_btn.connect("clicked", lambda *_: self._go_forward())
        nav_bar.pack_start(self._fwd_btn, False, False, 0)

        self._up_btn = Gtk.Button.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON)
        self._up_btn.set_tooltip_text("Up to Parent (Alt+Up)")
        self._up_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._up_btn.connect("clicked", lambda *_: self._go_up())
        nav_bar.pack_start(self._up_btn, False, False, 0)

        self._refresh_btn = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic", Gtk.IconSize.BUTTON
        )
        self._refresh_btn.set_tooltip_text("Refresh (F5)")
        self._refresh_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._refresh_btn.connect("clicked", lambda *_: self.controller.refresh_active_tab())
        nav_bar.pack_start(self._refresh_btn, False, False, 0)

        address_frame = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        address_frame.get_style_context().add_class("files-address-box")
        nav_bar.pack_start(address_frame, True, True, 0)

        self._address_stack = Gtk.Stack()
        self._address_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        address_frame.pack_start(self._address_stack, True, True, 0)

        crumb_event_box = Gtk.EventBox()
        crumb_event_box.connect("button-press-event", self._on_address_area_click)
        self._crumbs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        crumb_event_box.add(self._crumbs_box)
        self._address_stack.add_named(crumb_event_box, "breadcrumbs")

        self._address_entry = Gtk.Entry()
        self._address_entry.set_placeholder_text(
            "Enter path or URI (e.g. /home/user or kali-ux://home)"
        )
        self._address_entry.connect("activate", self._on_address_activate)
        self._address_entry.connect("key-press-event", self._on_address_entry_key)
        self._address_stack.add_named(self._address_entry, "entry")

        edit_path_btn = Gtk.Button.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON)
        edit_path_btn.set_tooltip_text("Edit path (Ctrl+L)")
        edit_path_btn.set_relief(Gtk.ReliefStyle.NONE)
        edit_path_btn.connect("clicked", lambda *_: self._begin_address_edit())
        address_frame.pack_end(edit_path_btn, False, False, 0)

        # Folder-scoped live search box (Ctrl+F)
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.get_style_context().add_class("files-search-entry")
        self._search_entry.set_placeholder_text("Search folder (Ctrl+F)")
        self._search_entry.set_width_chars(20)
        self._search_entry.connect("search-changed", self._on_search_changed)
        self._search_entry.connect("key-press-event", self._on_search_key_press)
        nav_bar.pack_end(self._search_entry, False, False, 0)

        # Inline error banner (address errors or file-open/operation errors)
        self._error_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._error_banner.get_style_context().add_class("files-error-banner")
        self._error_label = Gtk.Label(xalign=0.0)
        self._error_banner.pack_start(self._error_label, True, True, 0)
        dismiss_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        dismiss_btn.set_relief(Gtk.ReliefStyle.NONE)
        dismiss_btn.connect("clicked", lambda *_: self._dismiss_error())
        self._error_banner.pack_end(dismiss_btn, False, False, 0)
        root.pack_start(self._error_banner, False, False, 0)

        # 2b. Command bar (New Folder, New Tab, Cut/Copy/Paste/Rename/Trash, Sort, View, Details, Overflow)
        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        action_bar.get_style_context().add_class("files-command-bar")
        root.pack_start(action_bar, False, False, 0)

        self._new_folder_btn = self._make_cmd_button(
            "folder-new-symbolic", "New Folder", "Create folder (Ctrl+Shift+N)"
        )
        self._new_folder_btn.connect("clicked", lambda *_: self._prompt_new_folder())
        action_bar.pack_start(self._new_folder_btn, False, False, 0)

        new_tab_cmd_btn = self._make_cmd_button(
            "tab-new-symbolic", None, "New tab (Ctrl+T)"
        )
        new_tab_cmd_btn.connect("clicked", lambda *_: self._new_tab())
        action_bar.pack_start(new_tab_cmd_btn, False, False, 0)

        action_bar.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4
        )

        self._cut_btn = self._make_cmd_button("edit-cut-symbolic", None, "Cut (Ctrl+X)")
        self._cut_btn.connect("clicked", lambda *_: self.controller.cut_selected())
        action_bar.pack_start(self._cut_btn, False, False, 0)

        self._copy_btn = self._make_cmd_button("edit-copy-symbolic", None, "Copy (Ctrl+C)")
        self._copy_btn.connect("clicked", lambda *_: self.controller.copy_selected())
        action_bar.pack_start(self._copy_btn, False, False, 0)

        self._paste_btn = self._make_cmd_button("edit-paste-symbolic", None, "Paste (Ctrl+V)")
        self._paste_btn.connect("clicked", lambda *_: self._start_paste())
        action_bar.pack_start(self._paste_btn, False, False, 0)

        self._rename_btn = self._make_cmd_button("document-edit-symbolic", None, "Rename (F2)")
        self._rename_btn.connect("clicked", lambda *_: self._prompt_rename())
        action_bar.pack_start(self._rename_btn, False, False, 0)

        self._trash_btn = self._make_cmd_button("user-trash-symbolic", None, "Move to Trash (Delete)")
        self._trash_btn.connect("clicked", lambda *_: self.controller.trash_selected_async())
        action_bar.pack_start(self._trash_btn, False, False, 0)

        self._restore_trash_btn = self._make_cmd_button(
            "edit-undo-symbolic", "Restore", "Restore selected items from Trash"
        )
        self._restore_trash_btn.connect(
            "clicked", lambda *_: self.controller.restore_selected_from_trash_async()
        )
        action_bar.pack_start(self._restore_trash_btn, False, False, 0)

        self._empty_trash_btn = self._make_cmd_button(
            "edit-clear-all-symbolic", "Empty Trash", "Permanently empty Trash"
        )
        self._empty_trash_btn.connect("clicked", lambda *_: self._confirm_empty_trash())
        action_bar.pack_start(self._empty_trash_btn, False, False, 0)

        # Right-aligned controls: Overflow, Details toggle, View mode, Sort
        overflow_btn = Gtk.MenuButton()
        overflow_btn.set_relief(Gtk.ReliefStyle.NONE)
        overflow_btn.get_style_context().add_class("files-cmd-btn")
        overflow_btn.set_tooltip_text("More options")
        overflow_btn.add(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.BUTTON))
        overflow_btn.set_popover(self._build_overflow_popover(overflow_btn))
        action_bar.pack_end(overflow_btn, False, False, 0)

        self._details_btn = self._make_cmd_button(
            "sidebar-show-right-symbolic", "Details", "Toggle Details pane (Alt+P)"
        )
        self._details_btn.connect("clicked", lambda *_: self.controller.toggle_preview_pane())
        action_bar.pack_end(self._details_btn, False, False, 0)

        self._view_icons_btn = self._make_cmd_button(
            "view-grid-symbolic", None, "Icons view"
        )
        self._view_icons_btn.connect(
            "clicked", lambda *_: self.controller.set_view_mode(ViewMode.ICONS)
        )
        action_bar.pack_end(self._view_icons_btn, False, False, 0)

        self._view_list_btn = self._make_cmd_button(
            "view-list-symbolic", None, "Detailed list view"
        )
        self._view_list_btn.connect(
            "clicked", lambda *_: self.controller.set_view_mode(ViewMode.LIST)
        )
        action_bar.pack_end(self._view_list_btn, False, False, 0)

        sort_btn = Gtk.MenuButton()
        sort_btn.set_relief(Gtk.ReliefStyle.NONE)
        sort_btn.get_style_context().add_class("files-cmd-btn")
        sort_btn.set_tooltip_text("Sort items")
        sort_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        sort_box.pack_start(
            Gtk.Image.new_from_icon_name("view-sort-ascending-symbolic", Gtk.IconSize.MENU),
            False,
            False,
            0,
        )
        sort_box.pack_start(Gtk.Label(label="Sort"), False, False, 0)
        sort_btn.add(sort_box)
        sort_btn.set_popover(self._build_sort_popover(sort_btn))
        action_bar.pack_end(sort_btn, False, False, 0)

        # Modern Transfer Card (percentage, bytes, speed, ETA, rounded progress bar, Cancel)
        self._progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._progress_box.get_style_context().add_class("files-transfer-card")
        prog_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prog_top.pack_start(
            Gtk.Image.new_from_icon_name("document-send-symbolic", Gtk.IconSize.MENU),
            False,
            False,
            0,
        )
        self._progress_label = Gtk.Label(xalign=0.0)
        self._progress_stats_label = Gtk.Label(xalign=1.0)
        self._progress_stats_label.get_style_context().add_class("kali-ux-muted")
        cancel_op_btn = Gtk.Button(label="Cancel")
        cancel_op_btn.set_relief(Gtk.ReliefStyle.NONE)
        cancel_op_btn.get_style_context().add_class("files-cmd-btn")
        cancel_op_btn.connect("clicked", lambda *_: self.controller.cancel_active_operation())
        prog_top.pack_start(self._progress_label, True, True, 0)
        prog_top.pack_end(cancel_op_btn, False, False, 0)
        prog_top.pack_end(self._progress_stats_label, False, False, 6)

        self._progress_bar = Gtk.ProgressBar()
        self._progress_bar.get_style_context().add_class("files-transfer-bar")
        self._progress_bar.set_valign(Gtk.Align.CENTER)
        self._progress_box.pack_start(prog_top, False, False, 0)
        self._progress_box.pack_start(self._progress_bar, False, False, 0)
        root.pack_start(self._progress_box, False, False, 0)

        # 3. Body: Sidebar + Resizable Content / Details Pane
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        root.pack_start(body, True, True, 0)

        sidebar_scroll = Gtk.ScrolledWindow()
        sidebar_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sidebar_scroll.set_size_request(210, -1)
        body.pack_start(sidebar_scroll, False, False, 0)

        self._sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._sidebar_box.get_style_context().add_class("files-sidebar")
        sidebar_scroll.add(self._sidebar_box)

        self._content_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        body.pack_start(self._content_paned, True, True, 0)

        self._content_stack = Gtk.Stack()
        self._content_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._content_paned.pack1(self._content_stack, True, False)

        # Optional resizable Details / Preview pane (off by default)
        self._details_scroll = Gtk.ScrolledWindow()
        self._details_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._details_scroll.set_size_request(250, -1)
        self._details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._details_box.get_style_context().add_class("files-details-pane")
        self._details_scroll.add(self._details_box)
        self._content_paned.pack2(self._details_scroll, False, False)

        # Home page
        home_scroll = Gtk.ScrolledWindow()
        home_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._home_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self._home_box.set_border_width(20)
        home_scroll.add(self._home_box)
        self._content_stack.add_named(home_scroll, "home")

        # Directory page (Detailed List view) with clickable sort column headers
        dir_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._col_header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._col_header_box.get_style_context().add_class("files-col-header")
        self._col_header_buttons: dict[SortKey, object] = {}
        for key, title, expand, width_chars in (
            (SortKey.NAME, "Name", True, 0),
            (SortKey.MODIFIED, "Date Modified", False, 16),
            (SortKey.TYPE, "Type", False, 16),
            (SortKey.SIZE, "Size", False, 10),
        ):
            col_btn = Gtk.Button(label=title)
            col_btn.set_relief(Gtk.ReliefStyle.NONE)
            col_btn.get_style_context().add_class("files-crumb-btn")
            if width_chars:
                col_btn.set_size_request(width_chars * 8, -1)
            col_btn.connect("clicked", lambda _w, k=key: self.controller.set_sort(k))
            self._col_header_buttons[key] = col_btn
            self._col_header_box.pack_start(col_btn, expand, expand, 0)
        dir_container.pack_start(self._col_header_box, False, False, 0)

        self._dir_scroll = Gtk.ScrolledWindow()
        self._dir_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self._dir_listbox = Gtk.ListBox()
        self._dir_listbox.get_style_context().add_class("files-listbox")
        self._dir_listbox.set_vexpand(True)
        self._dir_listbox.set_activate_on_single_click(False)
        self._dir_listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._dir_listbox.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self._dir_listbox.connect("row-activated", self._on_dir_row_activated)
        self._dir_listbox.connect("selected-rows-changed", self._on_dir_selection_changed)
        self._dir_listbox.connect("button-press-event", self._on_list_bg_button_press)
        self._dir_listbox.connect("motion-notify-event", self._on_list_motion)
        self._dir_listbox.connect("button-release-event", self._on_list_release)
        self._dir_listbox.connect_after("draw", self._on_list_rubber_draw)
        self._install_file_drop_target(self._dir_listbox, lambda: self._active_dir_uri())
        self._dir_scroll.add(self._dir_listbox)
        dir_container.pack_start(self._dir_scroll, True, True, 0)
        self._content_stack.add_named(dir_container, "directory")

        # Directory page (Icons / Grid view) wrapped in a full-canvas EventBox
        # Drawing the rubber-band in connect_after("draw") avoids any overlay GdkWindow blocking clicks.
        self._icons_scroll = Gtk.ScrolledWindow()
        self._icons_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._icons_canvas = Gtk.EventBox()
        self._icons_canvas.get_style_context().add_class("files-flowbox")
        self._icons_canvas.set_hexpand(True)
        self._icons_canvas.set_vexpand(True)
        self._icons_canvas.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self._icons_canvas.connect("button-press-event", self._on_icons_canvas_button_press)
        self._icons_canvas.connect("motion-notify-event", self._on_icons_motion)
        self._icons_canvas.connect("button-release-event", self._on_icons_release)
        self._icons_canvas.connect_after("draw", self._on_rubber_band_draw)
        self._install_file_drop_target(self._icons_canvas, lambda: self._active_dir_uri())

        self._icons_flowbox = Gtk.FlowBox()
        self._icons_flowbox.get_style_context().add_class("files-flowbox")
        self._icons_flowbox.set_activate_on_single_click(False)
        self._icons_flowbox.set_valign(Gtk.Align.START)
        self._icons_flowbox.set_halign(Gtk.Align.START)
        self._icons_flowbox.set_homogeneous(True)
        self._icons_flowbox.set_min_children_per_line(1)
        self._icons_flowbox.set_max_children_per_line(24)
        self._icons_flowbox.set_border_width(10)
        self._icons_flowbox.set_column_spacing(6)
        self._icons_flowbox.set_row_spacing(6)
        self._icons_flowbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._icons_flowbox.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self._icons_flowbox.connect("child-activated", self._on_icon_child_activated)
        self._icons_flowbox.connect("selected-children-changed", self._on_icon_selection_changed)
        self._icons_flowbox.connect("button-press-event", self._on_icons_bg_button_press)
        self._icons_flowbox.connect("motion-notify-event", self._on_icons_motion)
        self._icons_flowbox.connect("button-release-event", self._on_icons_release)
        self._icons_scroll.connect("scroll-event", self._on_icons_scroll_event)
        self._install_file_drop_target(self._icons_flowbox, lambda: self._active_dir_uri())
        self._icons_canvas.add(self._icons_flowbox)
        self._icons_scroll.add(self._icons_canvas)
        self._content_stack.add_named(self._icons_scroll, "icons")

        # Loading / Empty / No-Search-Match / Error state page
        self._state_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._state_box.set_valign(Gtk.Align.CENTER)
        self._state_box.set_halign(Gtk.Align.CENTER)
        self._state_title = Gtk.Label()
        self._state_title.get_style_context().add_class("kali-ux-title")
        self._state_detail = Gtk.Label()
        self._state_detail.get_style_context().add_class("kali-ux-muted")
        self._state_clear_search_btn = Gtk.Button(label="Clear Search")
        self._state_clear_search_btn.connect("clicked", lambda *_: self._clear_search_and_focus())
        self._state_box.pack_start(self._state_title, False, False, 0)
        self._state_box.pack_start(self._state_detail, False, False, 0)
        self._state_box.pack_start(self._state_clear_search_btn, False, False, 4)
        self._content_stack.add_named(self._state_box, "state")

        # 4. Status bar
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_bar.get_style_context().add_class("files-status-bar")
        self._status_label = Gtk.Label(xalign=0.0)
        status_bar.pack_start(self._status_label, True, True, 0)
        root.pack_end(status_bar, False, False, 0)

        self._render_all()
        self._sync_directory_monitor()
        return win

    def _on_controller_state_changed(self) -> None:
        if self.window is None:
            return
        self._render_all()
        self._sync_directory_monitor()

    def _sync_directory_monitor(self) -> None:
        tab = self.model.active_tab
        target_uri = None
        if tab is not None and tab.location.uri != HOME_URI and tab.load_state in (
            TabLoadState.READY,
            TabLoadState.EMPTY,
        ):
            target_uri = tab.location.uri

        if target_uri == self._watched_uri:
            return

        self._stop_directory_monitor()
        if target_uri is None:
            return

        def _schedule_refresh() -> None:
            if self._monitor_debounce_id is not None:
                return
            self._monitor_debounce_id = self._GLib.timeout_add(120, _fire_refresh)

        def _fire_refresh() -> bool:
            self._monitor_debounce_id = None
            if self.model.active_tab and self.model.active_tab.location.uri == target_uri:
                self.controller.refresh_active_tab()
            return False

        def _on_deleted() -> None:
            if self.model.active_tab and self.model.active_tab.location.uri == target_uri:
                self.controller.mark_active_disappeared()

        self._dir_monitor = watch_directory(
            target_uri,
            on_changed=_schedule_refresh,
            on_deleted=_on_deleted,
        )
        self._watched_uri = target_uri

    def _stop_directory_monitor(self) -> None:
        if self._monitor_debounce_id is not None:
            try:
                self._GLib.source_remove(self._monitor_debounce_id)
            except Exception:
                pass
            self._monitor_debounce_id = None
        if self._dir_monitor is not None:
            try:
                self._dir_monitor.cancel()
            except Exception:
                pass
            self._dir_monitor = None
        self._watched_uri = None

    def _restore_window_geometry(self) -> None:
        if self.window is None:
            return
        self._restoring_geometry = True
        raw = load_files_session_raw()
        geom = parse_window_geometry(raw)
        if geom is None:
            self.window.set_default_size(DEFAULT_FILES_WIDTH, DEFAULT_FILES_HEIGHT)
            self.window.set_position(self._Gtk.WindowPosition.CENTER)
            self._last_normal_geometry = None
            return
        self._window_geometry_cfg = dict(raw)
        workareas: list[tuple[int, int, int, int]] = []
        try:
            display = self._Gdk.Display.get_default()
            if display is not None:
                for idx in range(display.get_n_monitors()):
                    mon = display.get_monitor(idx)
                    if mon is not None:
                        wa = mon.get_workarea()
                        workareas.append((int(wa.x), int(wa.y), int(wa.width), int(wa.height)))
        except Exception:
            pass
        clamped = clamp_geometry_to_workareas(geom, workareas)
        self._window_maximized = bool(clamped["maximized"])
        self._last_normal_geometry = (
            clamped["x"],
            clamped["y"],
            clamped["width"],
            clamped["height"],
        )
        self.window.set_position(self._Gtk.WindowPosition.NONE)
        self.window.set_default_size(clamped["width"], clamped["height"])
        self.window.resize(clamped["width"], clamped["height"])
        if clamped["x"] is not None and clamped["y"] is not None:
            self.window.move(clamped["x"], clamped["y"])
        else:
            self.window.set_position(self._Gtk.WindowPosition.CENTER)
        if clamped["maximized"]:
            self.window.maximize()

    def finish_geometry_restore(self) -> bool:
        """Re-apply saved X11 coordinates once mapped (for xfwm4) and enable live tracking."""
        if (
            self.window is not None
            and not self._window_maximized
            and self._last_normal_geometry is not None
        ):
            x, y, _w, _h = self._last_normal_geometry
            if x is not None and y is not None:
                try:
                    self.window.move(x, y)
                except Exception:
                    pass
        self._restoring_geometry = False
        return False

    def _on_window_configure(self, win, _event) -> bool:
        if self._restoring_geometry or self._window_maximized:
            return False
        try:
            x, y = win.get_position()
            w, h = win.get_size()
        except Exception:
            return False
        if w >= MIN_FILES_WIDTH and h >= MIN_FILES_HEIGHT:
            self._last_normal_geometry = (int(x), int(y), int(w), int(h))
            self._schedule_geometry_save()
        return False

    def _on_window_state(self, _win, event) -> bool:
        self._window_maximized = bool(
            event.new_window_state & self._Gdk.WindowState.MAXIMIZED
        )
        if not self._restoring_geometry:
            self._schedule_geometry_save()
        return False

    def _schedule_geometry_save(self) -> None:
        if self._geometry_save_timer_id is not None:
            try:
                self._GLib.source_remove(self._geometry_save_timer_id)
            except Exception:
                pass
        self._geometry_save_timer_id = self._GLib.timeout_add(
            400, self._flush_debounced_geometry_save
        )

    def _flush_debounced_geometry_save(self) -> bool:
        self._geometry_save_timer_id = None
        self._save_session_and_geometry()
        return False

    def _save_session_and_geometry(self, *, capture_live: bool = True) -> None:
        if self._geometry_save_timer_id is not None:
            try:
                self._GLib.source_remove(self._geometry_save_timer_id)
            except Exception:
                pass
            self._geometry_save_timer_id = None
        if capture_live and self.window is not None and not self._window_maximized:
            try:
                x, y = self.window.get_position()
                w, h = self.window.get_size()
                if w >= MIN_FILES_WIDTH and h >= MIN_FILES_HEIGHT:
                    self._last_normal_geometry = (int(x), int(y), int(w), int(h))
            except Exception:
                pass
        geom: dict[str, object] | None = None
        if self._last_normal_geometry is not None:
            x, y, w, h = self._last_normal_geometry
            geom = update_window_geometry_config(
                self._window_geometry_cfg,
                x=x,
                y=y,
                width=w,
                height=h,
                maximized=self._window_maximized,
            )
        save_files_session(self.model, window_geometry=geom)

    def _on_window_delete(self, _win, _event) -> bool:
        if self.controller.active_progress is not None:
            Gtk = self._Gtk
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.NONE,
                text="File operation in progress",
            )
            dialog.format_secondary_text(
                "A file transfer is still running. Do you want to cancel it and close Kali UX Files?"
            )
            dialog.add_button("Keep Open", Gtk.ResponseType.CANCEL)
            dialog.add_button("Cancel Operation & Close", Gtk.ResponseType.OK)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            resp = dialog.run()
            dialog.destroy()
            if resp != Gtk.ResponseType.OK:
                return True
        self._restoring_geometry = False
        self._save_session_and_geometry(capture_live=True)
        return False

    def _on_window_button_press(self, _win, event) -> bool:
        if event.button == 8:
            self._go_back()
            return True
        if event.button == 9:
            self._go_forward()
            return True
        return False

    def _on_window_destroy(self, *_args) -> None:
        self.controller.cancel_pending_load()
        self.controller.cancel_active_operation()
        self._stop_directory_monitor()
        if self._notice_timer_id is not None:
            try:
                self._GLib.source_remove(self._notice_timer_id)
            except Exception:
                pass
            self._notice_timer_id = None
        # Save without querying get_position() on an already-unmapped window.
        self._save_session_and_geometry(capture_live=False)

    def _install_css(self) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        provider = Gtk.CssProvider()
        provider.load_from_data(build_files_css(self.tokens).encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _render_all(self) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        if self.window is not None:
            self.window.set_title(f"{tab.title} — Kali UX Files")
        self._render_tabs()
        self._render_navigation_and_address()
        self._render_action_bar()
        self._render_progress()
        self._render_sidebar()
        self._render_content()
        self._render_details_pane()
        self._render_status()

    def _make_cmd_button(self, icon_name: str, label: str | None, tooltip: str):
        Gtk = self._Gtk
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.get_style_context().add_class("files-cmd-btn")
        btn.set_tooltip_text(tooltip)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
        if label:
            box.pack_start(Gtk.Label(label=label), False, False, 0)
        btn.add(box)
        return btn

    def _build_sort_popover(self, relative_to):
        Gtk = self._Gtk
        pop = Gtk.Popover.new(relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(190, -1)
        pop.add(box)

        def _populate(*_args) -> None:
            for child in box.get_children():
                box.remove(child)
            tab = self.model.active_tab
            active_key = tab.sort_key if tab is not None else SortKey.NAME
            descending = tab.sort_descending if tab is not None else False

            hdr = Gtk.Label(label="SORT BY", xalign=0.0)
            hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(hdr, False, False, 0)

            for key, title in (
                (SortKey.NAME, "Name"),
                (SortKey.MODIFIED, "Date Modified"),
                (SortKey.TYPE, "Type"),
                (SortKey.SIZE, "Size"),
            ):
                btn = self._make_menu_row(
                    title,
                    icon_name="object-select-symbolic" if key == active_key else None,
                    on_click=lambda k=key: (pop.popdown(), self.controller.set_sort(k)),
                )
                box.pack_start(btn, False, False, 0)

            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

            for is_desc, title in ((False, "Ascending"), (True, "Descending")):
                btn = self._make_menu_row(
                    title,
                    icon_name="object-select-symbolic" if descending == is_desc else None,
                    on_click=lambda d=is_desc, k=active_key: (
                        pop.popdown(),
                        self.controller.set_sort(k, descending=d),
                    ),
                )
                box.pack_start(btn, False, False, 0)

            box.show_all()

        pop.connect("show", _populate)
        _populate()
        return pop

    def _make_menu_row(
        self,
        label: str,
        *,
        icon_name: str | None = None,
        gicon=None,
        accel: str | None = None,
        submenu_arrow: bool = False,
        sensitive: bool = True,
        on_click=None,
    ):
        Gtk = self._Gtk
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.get_style_context().add_class("files-sidebar-btn")
        btn.set_sensitive(sensitive)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if gicon is not None:
            img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.MENU)
            img.set_pixel_size(18)
            row.pack_start(img, False, False, 0)
        elif icon_name:
            img = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
            img.set_pixel_size(16)
            row.pack_start(img, False, False, 0)
        else:
            spacer = Gtk.Box()
            spacer.set_size_request(18, -1)
            row.pack_start(spacer, False, False, 0)
        row.pack_start(Gtk.Label(label=label, xalign=0.0), True, True, 0)
        if submenu_arrow:
            arrow = Gtk.Image.new_from_icon_name("pan-end-symbolic", Gtk.IconSize.MENU)
            arrow.set_pixel_size(14)
            row.pack_end(arrow, False, False, 0)
        elif accel:
            acc_lbl = Gtk.Label(label=accel, xalign=1.0)
            acc_lbl.get_style_context().add_class("files-menu-accel")
            row.pack_end(acc_lbl, False, False, 0)
        btn.add(row)
        if on_click is not None:
            btn.connect("clicked", lambda *_: on_click())
        return btn

    def _make_side_submenu_row(
        self,
        parent_pop,
        active_sub_holder: dict[str, object],
        label: str,
        *,
        icon_name: str | None = None,
        sensitive: bool = True,
        build_items: Callable[[object], None],
    ):
        """Create a menu row that pops a side submenu to the right (like Thunar) on hover or click."""
        Gtk = self._Gtk
        trigger = self._make_menu_row(
            label,
            icon_name=icon_name,
            submenu_arrow=True,
            sensitive=sensitive,
        )
        sub_pop = Gtk.Popover.new(trigger)
        sub_pop.set_position(Gtk.PositionType.RIGHT)
        sub_pop.set_modal(False)
        sub_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sub_box.set_border_width(8)
        sub_box.set_size_request(230, -1)
        build_items(sub_box)
        sub_box.show_all()
        sub_pop.add(sub_box)

        def _open_sub(*_args) -> bool:
            if not sensitive:
                return False
            prev = active_sub_holder.get("sub")
            if prev is not None and prev is not sub_pop:
                prev.popdown()
            active_sub_holder["sub"] = sub_pop
            sub_pop.popup()
            return False

        trigger.connect("enter-notify-event", _open_sub)
        trigger.connect("clicked", _open_sub)
        parent_pop.connect("closed", lambda *_: sub_pop.popdown())
        return trigger

    def _make_menu_check_row(
        self,
        label: str,
        *,
        active: bool,
        accel: str | None = None,
        sensitive: bool = True,
        on_toggle=None,
    ):
        Gtk = self._Gtk
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.get_style_context().add_class("files-menu-check")
        chk = Gtk.CheckButton(label=label)
        chk.set_active(active)
        chk.set_sensitive(sensitive)
        if on_toggle is not None:
            chk.connect("toggled", lambda w: on_toggle(bool(w.get_active())))
        row.pack_start(chk, True, True, 0)
        if accel:
            acc_lbl = Gtk.Label(label=accel, xalign=1.0)
            acc_lbl.get_style_context().add_class("files-menu-accel")
            row.pack_end(acc_lbl, False, False, 0)
        return row

    def _build_overflow_popover(self, relative_to):
        Gtk = self._Gtk
        pop = Gtk.Popover.new(relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(275, -1)
        pop.add(box)

        def _populate(*_args) -> None:
            for child in box.get_children():
                box.remove(child)

            tab = self.model.active_tab
            can_pin = tab is not None and not tab.location.is_virtual
            is_pinned = can_pin and self.controller.is_user_pinned(tab.location.uri)
            avail = self.controller.action_availability()

            # Section 1: View & Home Options (real checkboxes)
            view_hdr = Gtk.Label(label="VIEW OPTIONS", xalign=0.0)
            view_hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(view_hdr, False, False, 0)

            box.pack_start(
                self._make_menu_check_row(
                    "Show hidden files",
                    active=self.model.show_hidden,
                    accel="Ctrl+H",
                    on_toggle=lambda val: (
                        self.controller.toggle_hidden() if val != self.model.show_hidden else None
                    ),
                ),
                False,
                False,
                0,
            )
            box.pack_start(
                self._make_menu_check_row(
                    "Show recent files on Home",
                    active=self.model.show_recent_on_home,
                    on_toggle=lambda val: self.controller.set_show_recent_on_home(val),
                ),
                False,
                False,
                0,
            )
            box.pack_start(
                self._make_menu_check_row(
                    "Pin current folder",
                    active=is_pinned,
                    sensitive=can_pin,
                    on_toggle=lambda val: self._set_active_folder_pinned(val),
                ),
                False,
                False,
                0,
            )

            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

            # Section 2: Quick Actions
            act_hdr = Gtk.Label(label="ACTIONS", xalign=0.0)
            act_hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(act_hdr, False, False, 0)

            box.pack_start(
                self._make_menu_row(
                    "Undo last action",
                    icon_name="edit-undo-symbolic",
                    accel="Ctrl+Z",
                    sensitive=self.controller.can_undo,
                    on_click=lambda: (pop.popdown(), self.controller.undo_last_async()),
                ),
                False,
                False,
                0,
            )

            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

            # Section 3: Open In
            ext_hdr = Gtk.Label(label="OPEN IN", xalign=0.0)
            ext_hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(ext_hdr, False, False, 0)

            box.pack_start(
                self._make_menu_row(
                    "Open terminal here",
                    icon_name="utilities-terminal-symbolic",
                    accel="F4",
                    sensitive=avail.can_open_terminal,
                    on_click=lambda: (pop.popdown(), self.controller.open_terminal_here()),
                ),
                False,
                False,
                0,
            )

            box.show_all()

        pop.connect("show", _populate)
        _populate()
        return pop

    def _set_active_folder_pinned(self, pinned: bool) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.is_virtual:
            return
        if pinned:
            self.controller.pin_folder(tab.location)
        else:
            self.controller.unpin_folder(tab.location.uri)

    def _render_action_bar(self) -> None:
        avail = self.controller.action_availability()
        self._new_folder_btn.set_sensitive(avail.can_create_folder)
        self._cut_btn.set_sensitive(avail.can_cut)
        self._copy_btn.set_sensitive(avail.can_copy)
        self._paste_btn.set_sensitive(avail.can_paste)
        self._rename_btn.set_sensitive(avail.can_rename)
        self._trash_btn.set_sensitive(avail.can_trash)

        in_trash = self.model.active_tab is not None and self.model.active_tab.location.uri == TRASH_URI
        if in_trash:
            self._restore_trash_btn.set_sensitive(avail.can_restore_from_trash)
            self._empty_trash_btn.set_sensitive(avail.can_empty_trash)
            self._restore_trash_btn.show()
            self._empty_trash_btn.show()
        else:
            self._restore_trash_btn.hide()
            self._empty_trash_btn.hide()

        tab = self.model.active_tab
        is_list = tab is None or tab.view_mode == ViewMode.LIST
        self._toggle_active_class(self._view_list_btn, is_list)
        self._toggle_active_class(self._view_icons_btn, not is_list)
        self._toggle_active_class(self._details_btn, self.model.preview_pane_visible)

    @staticmethod
    def _toggle_active_class(widget, active: bool) -> None:
        ctx = widget.get_style_context()
        if active:
            ctx.add_class("files-cmd-btn-active")
        else:
            ctx.remove_class("files-cmd-btn-active")

    def _render_progress(self) -> None:
        prog = self.controller.active_progress
        if prog is None:
            self._progress_box.hide()
            return
        verb_map = {
            "copy": "Copying",
            "move": "Moving",
            "trash": "Moving to Trash",
            "delete": "Deleting",
            "restore": "Restoring",
            "rename": "Renaming",
            "create folder": "Creating folder",
            "create file": "Creating file",
            "create link": "Creating link",
            "compress": "Compressing",
            "extract": "Extracting",
            "empty trash": "Emptying Trash",
            "undo": "Undoing",
        }
        verb = verb_map.get(prog.operation.lower(), prog.operation.capitalize())
        name_part = f" — {prog.current_name}" if prog.current_name else ""
        self._progress_label.set_text(
            f"{verb} ({prog.current_index}/{prog.total_items}){name_part}"
        )
        self._progress_stats_label.set_text(format_transfer_summary(prog))
        self._progress_bar.set_fraction(prog.fraction)
        self._progress_box.show_all()

    def _render_tabs(self) -> None:
        Gtk, Gdk, Pango = self._Gtk, self._Gdk, self._Pango
        for child in self._tab_strip.get_children():
            self._tab_strip.remove(child)

        target_entry = Gtk.TargetEntry.new(TAB_DRAG_MIME, Gtk.TargetFlags.SAME_APP, 0)
        uri_target = Gtk.TargetEntry.new(URI_LIST_MIME, 0, 1)

        for index, tab in enumerate(self.model.tabs):
            pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            pill.get_style_context().add_class("files-tab-pill")
            if tab.tab_id == self.model.active_tab_id:
                pill.get_style_context().add_class("files-tab-pill-active")

            tab_btn = Gtk.Button()
            tab_btn.set_relief(Gtk.ReliefStyle.NONE)
            tab_btn.set_focus_on_click(False)
            btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            icon_name = "user-home-symbolic" if tab.location.uri == HOME_URI else "folder-symbolic"
            btn_box.pack_start(
                Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0
            )
            lbl = Gtk.Label(label=tab.title)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_max_width_chars(20)
            btn_box.pack_start(lbl, True, True, 0)
            tab_btn.add(btn_box)
            tab_btn.connect("clicked", lambda _w, tid=tab.tab_id: self._activate_tab(tid))
            tab_btn.connect(
                "button-press-event",
                lambda w, ev, tid=tab.tab_id: self._on_tab_button_press(ev, tid, w),
            )

            tab_btn.drag_source_set(
                Gdk.ModifierType.BUTTON1_MASK, [target_entry], Gdk.DragAction.MOVE
            )
            tab_btn.connect(
                "drag-data-get",
                lambda _w, _ctx, sel, _info, _time, tid=tab.tab_id: sel.set_text(tid, -1),
            )
            pill.drag_dest_set(
                Gtk.DestDefaults.ALL,
                [target_entry, uri_target],
                Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
            )
            pill.connect(
                "drag-data-received",
                lambda _w, ctx, _x, _y, sel, info, _time, dst_id=tab.tab_id, dst_uri=tab.location.uri: self._on_tab_pill_drop(
                    ctx, sel, info, dst_id, dst_uri
                ),
            )

            close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
            close_btn.set_relief(Gtk.ReliefStyle.NONE)
            close_btn.set_tooltip_text("Close tab (Ctrl+W)")
            close_btn.connect("clicked", lambda _w, tid=tab.tab_id: self._close_tab(tid))

            pill.pack_start(tab_btn, True, True, 0)
            pill.pack_end(close_btn, False, False, 0)
            self._tab_strip.pack_start(pill, False, False, 0)

        new_tab_btn = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON)
        new_tab_btn.set_relief(Gtk.ReliefStyle.NONE)
        new_tab_btn.set_tooltip_text("New tab (Ctrl+T)")
        new_tab_btn.connect("clicked", lambda *_: self._new_tab())
        self._tab_strip.pack_start(new_tab_btn, False, False, 4)
        self._tab_strip.show_all()

    def _render_navigation_and_address(self) -> None:
        Gtk = self._Gtk
        tab = self.model.active_tab
        if tab is None:
            return
        self._back_btn.set_sensitive(tab.can_go_back)
        self._fwd_btn.set_sensitive(tab.can_go_forward)
        self._up_btn.set_sensitive(tab.can_go_up)

        for child in self._crumbs_box.get_children():
            self._crumbs_box.remove(child)

        segments = tab.breadcrumbs()
        for idx, seg in enumerate(segments):
            if idx > 0:
                sep = Gtk.Label(label="›")
                sep.get_style_context().add_class("kali-ux-muted")
                self._crumbs_box.pack_start(sep, False, False, 2)
            btn = Gtk.Button(label=seg.label)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("files-crumb-btn")
            btn.connect(
                "clicked",
                lambda _w, uri=seg.uri: self._navigate_to(Location.from_uri(uri)),
            )
            if seg.uri != HOME_URI:
                self._install_file_drop_target(btn, lambda u=seg.uri: u)
            self._crumbs_box.pack_start(btn, False, False, 0)
        self._crumbs_box.show_all()

        # Keep folder search entry synced with active tab
        self._syncing_search = True
        try:
            is_dir = tab.location.uri != HOME_URI
            self._search_entry.set_sensitive(is_dir)
            self._search_entry.set_placeholder_text(
                f"Search {tab.title} (Ctrl+F)" if is_dir else "Search folder (Ctrl+F)"
            )
            if self._search_entry.get_text() != tab.search_query:
                self._search_entry.set_text(tab.search_query)
        finally:
            self._syncing_search = False

        if self.model.address_bar.mode == AddressBarMode.ENTRY:
            self._address_stack.set_visible_child_name("entry")
            if self._address_entry.get_text() != self.model.address_bar.edit_text:
                self._address_entry.set_text(self.model.address_bar.edit_text)
        else:
            self._address_stack.set_visible_child_name("breadcrumbs")

        err = self.model.address_bar.error_message or self.controller.transient_error
        if err:
            self._error_label.set_text(err)
            self._error_banner.show_all()
        else:
            self._error_banner.hide()

    def _render_sidebar(self) -> None:
        Gtk = self._Gtk
        tab = self.model.active_tab
        active_uri = tab.location.uri if tab is not None else ""

        for child in self._sidebar_box.get_children():
            self._sidebar_box.remove(child)

        self._sidebar_box.pack_start(
            self._make_sidebar_button("Home", HOME_URI, "user-home-symbolic", active_uri),
            False,
            False,
            0,
        )
        self._sidebar_box.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
        )

        for place in self.controller.home_snapshot.pinned:
            self._sidebar_box.pack_start(
                self._make_sidebar_button(place.label, place.uri, place.icon_name, active_uri),
                False,
                False,
                0,
            )

        if self.controller.home_snapshot.volumes:
            self._sidebar_box.pack_start(
                Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
            )
            for vol in self.controller.home_snapshot.volumes:
                if vol.uri:
                    vol_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
                    vol_btn = self._make_sidebar_button(
                        vol.name, vol.uri, vol.icon_name, active_uri
                    )
                    vol_row.pack_start(vol_btn, True, True, 0)
                    if vol.can_eject:
                        eject_btn = Gtk.Button.new_from_icon_name(
                            "media-eject-symbolic", Gtk.IconSize.MENU
                        )
                        eject_btn.set_relief(Gtk.ReliefStyle.NONE)
                        eject_btn.set_tooltip_text(f"Eject {vol.name}")
                        eject_btn.connect(
                            "clicked",
                            lambda _w, u=vol.uri: self.controller.eject_volume(u),
                        )
                        vol_row.pack_end(eject_btn, False, False, 0)
                    self._sidebar_box.pack_start(vol_row, False, False, 0)

        self._sidebar_box.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
        )
        self._sidebar_box.pack_start(
            self._make_sidebar_button("Trash", TRASH_URI, "user-trash-symbolic", active_uri),
            False,
            False,
            0,
        )

        self._sidebar_box.show_all()

    def _make_sidebar_button(self, label: str, uri: str, icon_name: str, active_uri: str):
        Gtk = self._Gtk
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.get_style_context().add_class("files-sidebar-btn")
        if uri == active_uri:
            btn.get_style_context().add_class("files-sidebar-btn-active")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
        lbl = Gtk.Label(label=label, xalign=0.0)
        row.pack_start(lbl, True, True, 0)
        btn.add(row)
        btn.connect("clicked", lambda _w, u=uri: self._navigate_to(Location.from_uri(u)))
        btn.connect(
            "button-press-event",
            lambda _w, ev, u=uri: self._on_place_middle_click(ev, u),
        )
        if uri != HOME_URI:
            self._install_file_drop_target(btn, lambda u=uri: u)
        return btn

    def _render_content(self) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        render_key = (
            tab.tab_id,
            tab.location.uri,
            tab.load_state,
            tab.view_mode,
            tab.sort_key,
            tab.sort_descending,
            tab.search_query,
            id(tab.items),
            len(tab.items),
            self.model.icon_zoom,
            self.model.show_recent_on_home,
            len(self.controller.home_snapshot.pinned),
        )
        if render_key == self._last_content_render_key:
            return
        self._last_content_render_key = render_key

        if tab.location.uri == HOME_URI:
            self._render_home()
            self._content_stack.set_visible_child_name("home")
            return
        if tab.load_state == TabLoadState.LOADING:
            self._state_title.set_text("Loading…")
            self._state_detail.set_text(tab.location.posix_path or tab.location.uri)
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.INACCESSIBLE:
            self._state_title.set_text("Permission denied")
            self._state_detail.set_text(tab.error_message or "You do not have access to this folder.")
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.DISAPPEARED:
            self._state_title.set_text("Location no longer exists")
            self._state_detail.set_text(tab.error_message or (tab.location.posix_path or tab.location.uri))
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.ERROR:
            self._state_title.set_text("Cannot open this location")
            self._state_detail.set_text(tab.error_message or "Unknown error.")
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.EMPTY or not tab.items:
            self._state_title.set_text("This folder is empty")
            self._state_detail.set_text(tab.location.posix_path or tab.location.uri)
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return

        visible = tab.visible_items()
        if not visible and tab.search_query.strip():
            self._state_title.set_text(f'No items match "{tab.search_query.strip()}"')
            self._state_detail.set_text(tab.location.posix_path or tab.location.uri)
            self._state_clear_search_btn.show()
            self._content_stack.set_visible_child_name("state")
            return

        if tab.view_mode == ViewMode.ICONS:
            self._render_directory_icons(visible)
            self._content_stack.set_visible_child_name("icons")
        else:
            self._render_directory_list(visible)
            self._content_stack.set_visible_child_name("directory")

    def _make_item_icon_widget(self, item: FileItem, *, pixel_size: int):
        Gtk = self._Gtk
        try:
            gicon = resolve_mime_gicon(item.mime_type, is_dir=item.is_dir)
            img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DIALOG)
        except Exception:
            fallback = "folder" if item.is_dir else "text-x-generic"
            img = Gtk.Image.new_from_icon_name(fallback, Gtk.IconSize.DIALOG)
        img.set_pixel_size(pixel_size)
        return img

    def _render_directory_icons(self, items: list[FileItem]) -> None:
        Gtk, Pango, GLib = self._Gtk, self._Pango, self._GLib
        self._icons_thumb_seq += 1
        thumb_seq = self._icons_thumb_seq
        self._render_seq += 1
        render_seq = self._render_seq

        vadj = self._icons_scroll.get_vadjustment()
        tab = self.model.active_tab
        saved_scroll = (
            tab.scroll_positions.get(tab.location.uri, tab.scroll_offset)
            if tab is not None
            else 0.0
        )
        focus_uri = tab.pending_focus_uri if tab is not None else None
        selected_set = set(tab.selection) if tab is not None else set()
        focus_widget_holder: list[object] = []

        for child in self._icons_flowbox.get_children():
            self._icons_flowbox.remove(child)

        pixel_size, tile_w, tile_h, max_chars = ICON_ZOOM_METRICS[self.model.icon_zoom]
        chunk_size = 160

        def _append_chunk(start: int) -> bool:
            if render_seq != self._render_seq:
                return False
            end = min(start + chunk_size, len(items))
            thumb_jobs: list[tuple[FileItem, object]] = []
            for item in items[start:end]:
                tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                tile.set_size_request(tile_w, tile_h)
                tip = (
                    f"{item.name} → {item.symlink_target}"
                    if item.symlink_target
                    else item.name
                )
                tile.set_tooltip_text(tip)
                tile.get_style_context().add_class("files-icon-tile")
                if item.is_broken_symlink:
                    tile.get_style_context().add_class("files-broken-symlink")

                icon_img = self._make_item_icon_widget(item, pixel_size=pixel_size)
                icon_img.set_halign(Gtk.Align.CENTER)
                tile.pack_start(icon_img, False, False, 2)

                display_name = f"🔒 {item.name}" if (item.is_dir and not item.is_writable) else item.name
                lbl = Gtk.Label(label=display_name)
                lbl.set_justify(Gtk.Justification.CENTER)
                lbl.set_line_wrap(True)
                lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                lbl.set_lines(2)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                lbl.set_max_width_chars(max_chars)
                lbl.set_halign(Gtk.Align.CENTER)
                tile.pack_start(lbl, False, False, 0)

                child = Gtk.FlowBoxChild()
                child._kali_item = item
                ev = Gtk.EventBox()
                ev.set_visible_window(False)
                ev.set_above_child(False)
                ev.add(tile)
                ev.connect(
                    "button-press-event",
                    lambda w, event, fi=item, c=child: self._on_item_button_press(event, fi, w, c),
                )
                self._install_file_drag_source(ev, item)
                if item.is_dir:
                    self._install_file_drop_target(ev, lambda u=item.uri: u)
                child.add(ev)
                self._icons_flowbox.add(child)
                if item.uri in selected_set:
                    self._icons_flowbox.select_child(child)
                if focus_uri and item.uri == focus_uri:
                    focus_widget_holder.append(child)
                if not item.is_dir:
                    thumb_jobs.append((item, icon_img))

            self._icons_flowbox.show_all()
            if thumb_jobs:
                self._load_icon_thumbnails_async(thumb_jobs, thumb_seq)
            if end < len(items):
                GLib.idle_add(_append_chunk, end)
            else:
                if focus_widget_holder:
                    target_w = focus_widget_holder[0]
                    if tab is not None:
                        tab.pending_focus_uri = None
                    GLib.idle_add(
                        lambda w=target_w: (
                            self._scroll_widget_into_view(self._icons_scroll, w),
                            w.grab_focus(),
                            False,
                        )[2]
                    )
                elif vadj is not None and saved_scroll > 0:
                    GLib.idle_add(
                        lambda: (vadj.set_value(min(saved_scroll, vadj.get_upper())), False)[1]
                    )
            return False

        _append_chunk(0)

    def _load_icon_thumbnails_async(self, jobs: list[tuple[FileItem, object]], seq: int) -> None:
        GLib = self._GLib

        def _worker() -> None:
            try:
                from gi.repository import GdkPixbuf
            except Exception:
                return
            for item, image_widget in jobs:
                if seq != self._icons_thumb_seq:
                    return
                thumb_path = freedesktop_thumbnail_path(item.uri)
                path_str = str(thumb_path) if thumb_path is not None else None
                if (
                    path_str is None
                    and item.mime_type in PREVIEWABLE_IMAGE_MIMES
                    and 0 < item.size <= MAX_DIRECT_IMAGE_PREVIEW_BYTES
                ):
                    loc = Location.from_uri(item.uri)
                    if loc.posix_path and os.path.isfile(loc.posix_path):
                        path_str = loc.posix_path
                if path_str is None:
                    continue
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path_str, 56, 48, True)
                except Exception:
                    continue

                def _apply(w=image_widget, pb=pixbuf) -> bool:
                    if seq == self._icons_thumb_seq:
                        w.set_from_pixbuf(pb)
                    return False

                GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_details_pane(self) -> None:
        Gtk, Pango = self._Gtk, self._Pango
        if not self.model.preview_pane_visible:
            self._details_scroll.hide()
            return

        self._details_scroll.show_all()
        for child in self._details_box.get_children():
            self._details_box.remove(child)

        hdr = Gtk.Label(label="Details", xalign=0.0)
        hdr.get_style_context().add_class("kali-ux-title")
        self._details_box.pack_start(hdr, False, False, 0)

        tab = self.model.active_tab
        if tab is None:
            return

        summary = self.controller.active_selection_summary()
        if summary.item_count == 0:
            lbl = Gtk.Label(label=tab.title, xalign=0.0)
            sub = Gtk.Label(
                label=(
                    "Virtual Home view"
                    if tab.location.uri == HOME_URI
                    else f"{len(tab.items)} items in folder"
                ),
                xalign=0.0,
            )
            sub.get_style_context().add_class("kali-ux-muted")
            self._details_box.pack_start(lbl, False, False, 0)
            self._details_box.pack_start(sub, False, False, 0)
            self._details_box.show_all()
            return

        if summary.item_count > 1:
            count_lbl = Gtk.Label(label=f"{summary.item_count} items selected", xalign=0.0)
            breakdown = Gtk.Label(
                label=f"{summary.folder_count} folders · {summary.file_count} files",
                xalign=0.0,
            )
            breakdown.get_style_context().add_class("kali-ux-muted")
            size_lbl = Gtk.Label(
                label=f"Total file size: {format_size(summary.total_size_bytes)}",
                xalign=0.0,
            )
            self._details_box.pack_start(count_lbl, False, False, 0)
            self._details_box.pack_start(breakdown, False, False, 0)
            self._details_box.pack_start(size_lbl, False, False, 0)
            self._details_box.show_all()
            return

        item = summary.single_item
        assert item is not None

        preview_img = Gtk.Image.new_from_icon_name(
            "folder" if item.is_dir else "text-x-generic", Gtk.IconSize.DIALOG
        )
        self._details_box.pack_start(preview_img, False, False, 4)

        name_lbl = Gtk.Label(label=item.name, xalign=0.0)
        name_lbl.set_line_wrap(True)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._details_box.pack_start(name_lbl, False, False, 0)

        for key, value in (
            ("Type", describe_mime_type(item.mime_type, is_dir=item.is_dir)),
            ("Size", format_size(item.size, is_dir=item.is_dir)),
            ("Modified", format_modified_ts(item.modified_ts)),
        ):
            k_lbl = Gtk.Label(label=key, xalign=0.0)
            k_lbl.get_style_context().add_class("kali-ux-muted")
            v_lbl = Gtk.Label(label=value, xalign=0.0)
            v_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            self._details_box.pack_start(k_lbl, False, False, 0)
            self._details_box.pack_start(v_lbl, False, False, 0)

        extra_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._details_box.pack_start(extra_box, False, False, 0)
        self._details_box.show_all()

        # Load GIO metadata, thumbnail pixbuf, and bounded text snippet off the UI thread.
        self._load_details_async(item.uri, preview_img, extra_box)

    def _load_details_async(self, uri: str, image_widget, extra_box) -> None:
        self._preview_seq += 1
        seq = self._preview_seq
        GLib, Gtk, Pango = self._GLib, self._Gtk, self._Pango

        def _worker() -> None:
            details = self.controller.metadata_provider.get_details(uri)
            pixbuf = None
            if details is not None and details.thumbnail_path:
                try:
                    from gi.repository import GdkPixbuf

                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        details.thumbnail_path, 192, 144, True
                    )
                except Exception:
                    pixbuf = None

            def _apply() -> bool:
                if seq != self._preview_seq or not self.model.preview_pane_visible:
                    return False
                if pixbuf is not None:
                    image_widget.set_from_pixbuf(pixbuf)
                if details is not None:
                    for key, value in (
                        ("Permissions", details.permissions),
                        ("Owner", details.owner),
                        ("Symlink Target", details.symlink_target),
                    ):
                        if value:
                            k_lbl = Gtk.Label(label=key, xalign=0.0)
                            k_lbl.get_style_context().add_class("kali-ux-muted")
                            v_lbl = Gtk.Label(label=value, xalign=0.0)
                            v_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                            extra_box.pack_start(k_lbl, False, False, 0)
                            extra_box.pack_start(v_lbl, False, False, 0)
                    if details.text_preview:
                        snippet_lbl = Gtk.Label(label=details.text_preview, xalign=0.0)
                        snippet_lbl.set_line_wrap(True)
                        snippet_lbl.get_style_context().add_class("files-text-preview")
                        extra_box.pack_start(snippet_lbl, False, False, 6)
                    extra_box.show_all()
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _anchor_popover_at_pointer(self, pop, pointer_pos: tuple[float, float] | None) -> None:
        if pointer_pos is None:
            return
        rect = self._Gdk.Rectangle()
        rect.x = int(pointer_pos[0])
        rect.y = int(pointer_pos[1])
        rect.width = 1
        rect.height = 1
        pop.set_pointing_to(rect)
        pop.set_position(self._Gtk.PositionType.BOTTOM)

    def _show_context_menu(
        self,
        anchor_widget,
        item: FileItem | None = None,
        *,
        pointer_pos: tuple[float, float] | None = None,
    ) -> None:
        Gtk = self._Gtk
        if item is not None:
            tab = self.model.active_tab
            if tab is not None and item.uri not in tab.selection:
                tab.set_selection([item.uri])
                self._render_action_bar()
                self._render_details_pane()
                self._render_status()

        avail = self.controller.action_availability()
        pop = Gtk.Popover.new(anchor_widget)
        self._anchor_popover_at_pointer(pop, pointer_pos)
        self._context_popover = pop
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        outer.set_border_width(8)
        outer.set_size_request(255, -1)

        # Compact quick-action icon row (Cut, Copy, Paste, Rename, Move to Trash)
        quick_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        quick_row.get_style_context().add_class("files-context-quick-row")
        for icon, tip, enabled, action in (
            ("edit-cut-symbolic", "Cut (Ctrl+X)", avail.can_cut, self.controller.cut_selected),
            ("edit-copy-symbolic", "Copy (Ctrl+C)", avail.can_copy, self.controller.copy_selected),
            ("edit-paste-symbolic", "Paste (Ctrl+V)", avail.can_paste, self._start_paste),
            ("document-edit-symbolic", "Rename (F2)", avail.can_rename, self._prompt_rename),
            (
                "user-trash-symbolic",
                "Move to Trash (Delete)",
                avail.can_trash,
                self.controller.trash_selected_async,
            ),
        ):
            btn = self._make_cmd_button(icon, None, tip)
            btn.set_sensitive(enabled)
            btn.connect("clicked", lambda _w, fn=action, p=pop: (p.popdown(), fn()))
            quick_row.pack_start(btn, True, True, 0)
        outer.pack_start(quick_row, False, False, 0)
        outer.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

        active_sub: dict[str, object] = {"sub": None}

        def _close_active_sub(*_args) -> bool:
            sub = active_sub.get("sub")
            if sub is not None:
                sub.popdown()
                active_sub["sub"] = None
            return False

        def _add_row(
            label: str,
            callback,
            *,
            icon: str | None = None,
            gicon=None,
            accel: str | None = None,
            sensitive: bool = True,
        ) -> None:
            btn = self._make_menu_row(
                label,
                icon_name=icon,
                gicon=gicon,
                accel=accel,
                sensitive=sensitive,
                on_click=lambda fn=callback, p=pop: (_close_active_sub(), p.popdown(), fn()),
            )
            btn.connect("enter-notify-event", _close_active_sub)
            outer.pack_start(btn, False, False, 0)

        in_trash = self.model.active_tab is not None and self.model.active_tab.location.uri == TRASH_URI

        if item is None:
            if in_trash:
                _add_row(
                    "Empty Trash",
                    self._confirm_empty_trash,
                    icon="edit-clear-all-symbolic",
                    sensitive=avail.can_empty_trash,
                )
            else:
                def _build_new_submenu(sub_box) -> None:
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Folder…",
                            icon_name="folder-new-symbolic",
                            accel="Ctrl+Shift+N",
                            sensitive=avail.can_create_folder,
                            on_click=lambda: (_close_active_sub(), pop.popdown(), self._prompt_new_folder()),
                        ),
                        False,
                        False,
                        0,
                    )
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Empty File…",
                            icon_name="document-new-symbolic",
                            sensitive=avail.can_create_folder,
                            on_click=lambda: (_close_active_sub(), pop.popdown(), self._prompt_new_file()),
                        ),
                        False,
                        False,
                        0,
                    )

                outer.pack_start(
                    self._make_side_submenu_row(
                        pop,
                        active_sub,
                        "New",
                        icon_name="list-add-symbolic",
                        sensitive=avail.can_create_folder,
                        build_items=_build_new_submenu,
                    ),
                    False,
                    False,
                    0,
                )
                _add_row(
                    "Paste",
                    self._start_paste,
                    icon="edit-paste-symbolic",
                    accel="Ctrl+V",
                    sensitive=avail.can_paste,
                )
                outer.pack_start(
                    Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
                )
                _add_row(
                    "Open Terminal Here",
                    self.controller.open_terminal_here,
                    icon="utilities-terminal-symbolic",
                    accel="F4",
                    sensitive=avail.can_open_terminal,
                )
        elif in_trash:
            _add_row(
                "Restore from Trash",
                self.controller.restore_selected_from_trash_async,
                icon="edit-undo-symbolic",
                sensitive=avail.can_restore_from_trash,
            )
            _add_row(
                "Delete Permanently…",
                self._confirm_permanent_delete,
                icon="edit-delete-symbolic",
                accel="Shift+Del",
                sensitive=avail.can_permanent_delete,
            )
        else:
            selected_now = tab.selected_items() if tab is not None else []
            multi_selected = len(selected_now) > 1
            selected_files = [it for it in selected_now if not it.is_dir]
            if multi_selected:
                _add_row(
                    f"Open ({len(selected_now)} items)",
                    self._activate_selected_items,
                    icon="document-open-symbolic",
                    accel="Enter",
                )
            elif item.is_dir:
                _add_row(
                    "Open",
                    lambda i=item: self._navigate_to(Location.from_uri(i.uri)),
                    icon="folder-open-symbolic",
                    accel="Enter",
                )
                _add_row(
                    "Open in New Tab",
                    lambda i=item: self._new_tab(Location.from_uri(i.uri), activate=False),
                    icon="tab-new-symbolic",
                )
                _add_row(
                    "Open Terminal Here",
                    lambda i=item: self.controller.open_terminal_here(i.uri),
                    icon="utilities-terminal-symbolic",
                    accel="F4",
                )
                if self.controller.is_user_pinned(item.uri):
                    _add_row(
                        "Unpin from Quick Access",
                        lambda i=item: self.controller.unpin_folder(i.uri),
                        icon="non-starred-symbolic",
                    )
                else:
                    _add_row(
                        "Pin to Quick Access",
                        lambda i=item: self.controller.pin_folder(Location.from_uri(i.uri)),
                        icon="starred-symbolic",
                    )
            else:
                _add_row(
                    "Open",
                    lambda i=item: self._open_or_choose_app(i),
                    icon="document-open-symbolic",
                    accel="Enter",
                )
                if item.is_executable:
                    _add_row(
                        "Run in Terminal",
                        lambda i=item: self.controller.run_in_terminal(i.uri),
                        icon="utilities-terminal-symbolic",
                    )

            if (not multi_selected and not item.is_dir) or (multi_selected and selected_files):
                primary_file = item if not item.is_dir else selected_files[0]
                target_uris = [it.uri for it in selected_files] if multi_selected else [primary_file.uri]
                apps = list_apps_for_mime(primary_file.mime_type)
                default_app = get_default_app_for_mime(primary_file.mime_type)
                default_id = default_app.desktop_id if default_app is not None else None

                def _build_open_with_submenu(
                    sub_box,
                    choices=apps,
                    target=primary_file,
                    uris_batch=target_uris,
                    def_id=default_id,
                ) -> None:
                    for app in choices:
                        lbl = (
                            f"{app.display_name} (Default)"
                            if app.desktop_id == def_id
                            else app.display_name
                        )
                        sub_box.pack_start(
                            self._make_menu_row(
                                lbl,
                                icon_name="application-x-executable",
                                gicon=app.gicon,
                                on_click=lambda ub=uris_batch, aid=app.desktop_id: (
                                    _close_active_sub(),
                                    pop.popdown(),
                                    self.controller.open_files_with(ub, aid),
                                ),
                            ),
                            False,
                            False,
                            0,
                        )
                    if choices:
                        sub_box.pack_start(
                            Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL),
                            False,
                            False,
                            4,
                        )
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Choose Another Application…",
                            icon_name="preferences-desktop-default-applications-symbolic",
                            on_click=lambda t=target, ub=uris_batch: (
                                _close_active_sub(),
                                pop.popdown(),
                                self._show_open_with_dialog(t, uris=ub),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )

                outer.pack_start(
                    self._make_side_submenu_row(
                        pop,
                        active_sub,
                        "Open With",
                        icon_name="applications-other-symbolic",
                        build_items=_build_open_with_submenu,
                    ),
                    False,
                    False,
                    0,
                )
                if is_archive_name(item.name):
                    outer.pack_start(
                        Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
                    )
                    _add_row(
                        "Extract Here",
                        lambda i=item: self.controller.extract_archive_async(i.uri),
                        icon="package-x-generic-symbolic",
                    )
                    _add_row(
                        "Extract To…",
                        lambda i=item: self._prompt_extract_to(i.uri),
                        icon="folder-open-symbolic",
                    )

            outer.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
            _add_row(
                "Compress…",
                self._prompt_compress,
                icon="package-x-generic-symbolic",
                sensitive=avail.can_copy,
            )
            _add_row(
                "Duplicate",
                self.controller.duplicate_selected_async,
                icon="edit-copy-symbolic",
                sensitive=avail.can_copy,
            )
            _add_row(
                "Make Link",
                lambda i=item: self.controller.make_link_async(i.uri),
                icon="emblem-symbolic-link",
                sensitive=avail.can_create_folder,
            )

            def _build_send_to_submenu(sub_box, target=item) -> None:
                desktop_dir = Path.home() / "Desktop"
                if desktop_dir.is_dir():
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Desktop (Create Link)",
                            icon_name="user-desktop-symbolic",
                            on_click=lambda t=target: (
                                _close_active_sub(),
                                pop.popdown(),
                                self.controller.make_link_async(
                                    t.uri, Location.from_path(desktop_dir).uri
                                ),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )
                if target.is_dir:
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Quick Access",
                            icon_name="starred-symbolic",
                            on_click=lambda t=target: (
                                _close_active_sub(),
                                pop.popdown(),
                                self.controller.pin_folder(Location.from_uri(t.uri)),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )
                removable = [
                    v for v in self.controller.home_snapshot.volumes if v.can_eject and v.uri
                ]
                for vol in removable:
                    sub_box.pack_start(
                        self._make_menu_row(
                            vol.name,
                            icon_name="drive-removable-media-symbolic",
                            on_click=lambda v_uri=vol.uri: (
                                _close_active_sub(),
                                pop.popdown(),
                                self._start_drop_transfer(
                                    list(self.model.active_tab.selection)
                                    if self.model.active_tab
                                    else [target.uri],
                                    v_uri,
                                    copy_requested=True,
                                ),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )

            outer.pack_start(
                self._make_side_submenu_row(
                    pop,
                    active_sub,
                    "Send To",
                    icon_name="document-send-symbolic",
                    build_items=_build_send_to_submenu,
                ),
                False,
                False,
                0,
            )
            _add_row(
                "Copy Location",
                lambda i=item: self._copy_location_text(i.uri),
                icon="insert-link-symbolic",
            )
            _add_row(
                "Delete Permanently…",
                self._confirm_permanent_delete,
                icon="edit-delete-symbolic",
                accel="Shift+Del",
                sensitive=avail.can_permanent_delete,
            )

        outer.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        if item is not None:
            _add_row(
                "Properties…",
                lambda i=item: self._show_properties_dialog(i),
                icon="dialog-information-symbolic",
                accel="Alt+Enter",
            )
        else:
            _add_row(
                "Hide Details" if self.model.preview_pane_visible else "Show Details",
                self.controller.toggle_preview_pane,
                icon="sidebar-show-right-symbolic",
                accel="Alt+P",
            )

        outer.show_all()
        pop.add(outer)
        pop.popup()

    def _copy_location_text(self, uri: str) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        loc = Location.from_uri(uri)
        text = loc.posix_path or uri
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)

    def _render_home(self) -> None:
        Gtk = self._Gtk
        for child in self._home_box.get_children():
            self._home_box.remove(child)

        snap = self.controller.home_snapshot

        title = Gtk.Label(label="Home", xalign=0.0)
        title.get_style_context().add_class("kali-ux-title")
        self._home_box.pack_start(title, False, False, 0)

        pinned_hdr = Gtk.Label(label="Quick Access", xalign=0.0)
        pinned_hdr.get_style_context().add_class("kali-ux-muted")
        self._home_box.pack_start(pinned_hdr, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(4)
        flow.set_column_spacing(10)
        flow.set_row_spacing(10)
        for place in snap.pinned:
            card_btn = Gtk.Button()
            card_btn.get_style_context().add_class("kali-ux-card")
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.pack_start(
                Gtk.Image.new_from_icon_name(place.icon_name, Gtk.IconSize.LARGE_TOOLBAR),
                False,
                False,
                0,
            )
            box.pack_start(Gtk.Label(label=place.label, xalign=0.0), True, True, 0)
            card_btn.add(box)
            card_btn.connect(
                "clicked",
                lambda _w, u=place.uri: self._navigate_to(Location.from_uri(u)),
            )
            card_btn.connect(
                "button-press-event",
                lambda _w, ev, u=place.uri: self._on_place_middle_click(ev, u),
            )
            flow.add(card_btn)
        self._home_box.pack_start(flow, False, False, 0)

        if self.model.show_recent_on_home:
            recent_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            recent_hdr = Gtk.Label(label="Recent Files", xalign=0.0)
            recent_hdr.get_style_context().add_class("kali-ux-muted")
            hide_recent_btn = Gtk.Button(label="Hide")
            hide_recent_btn.set_relief(Gtk.ReliefStyle.NONE)
            hide_recent_btn.get_style_context().add_class("files-crumb-btn")
            hide_recent_btn.set_tooltip_text("Hide recent files on Home")
            hide_recent_btn.connect(
                "clicked", lambda *_: self.controller.set_show_recent_on_home(False)
            )
            recent_row.pack_start(recent_hdr, True, True, 0)
            recent_row.pack_end(hide_recent_btn, False, False, 0)
            self._home_box.pack_start(recent_row, False, False, 0)

            if snap.recent_files:
                recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for rec in snap.recent_files:
                    rec_btn = Gtk.Button()
                    rec_btn.set_relief(Gtk.ReliefStyle.NONE)
                    rec_btn.get_style_context().add_class("files-sidebar-btn")
                    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                    row.pack_start(
                        Gtk.Image.new_from_icon_name(
                            "document-open-recent-symbolic", Gtk.IconSize.MENU
                        ),
                        False,
                        False,
                        0,
                    )
                    row.pack_start(Gtk.Label(label=rec.name, xalign=0.0), True, True, 0)
                    rec_btn.add(row)
                    rec_btn.connect("clicked", lambda _w, u=rec.uri: self.controller.open_file(u))
                    recent_box.pack_start(rec_btn, False, False, 0)
                self._home_box.pack_start(recent_box, False, False, 0)
            else:
                empty_recent = Gtk.Label(
                    label="No recent GTK/GIO files available yet.",
                    xalign=0.0,
                )
                empty_recent.get_style_context().add_class("kali-ux-muted")
                self._home_box.pack_start(empty_recent, False, False, 0)

        self._home_box.show_all()

    def _render_directory_list(self, items: list[FileItem]) -> None:
        Gtk, Pango, GLib = self._Gtk, self._Pango, self._GLib
        self._render_seq += 1
        render_seq = self._render_seq

        tab = self.model.active_tab
        if tab is not None:
            arrow = " ▼" if tab.sort_descending else " ▲"
            for key, base_title in (
                (SortKey.NAME, "Name"),
                (SortKey.MODIFIED, "Date Modified"),
                (SortKey.TYPE, "Type"),
                (SortKey.SIZE, "Size"),
            ):
                btn = self._col_header_buttons.get(key)
                if btn is not None:
                    btn.set_label(f"{base_title}{arrow}" if tab.sort_key == key else base_title)

        vadj = self._dir_scroll.get_vadjustment()
        saved_scroll = (
            tab.scroll_positions.get(tab.location.uri, tab.scroll_offset)
            if tab is not None
            else 0.0
        )
        focus_uri = tab.pending_focus_uri if tab is not None else None
        selected_set = set(tab.selection) if tab is not None else set()
        focus_widget_holder: list[object] = []

        for child in self._dir_listbox.get_children():
            self._dir_listbox.remove(child)

        chunk_size = 160

        def _append_chunk(start: int) -> bool:
            if render_seq != self._render_seq:
                return False
            end = min(start + chunk_size, len(items))
            for item in items[start:end]:
                row = Gtk.ListBoxRow()
                row._kali_item = item
                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                hbox.set_border_width(6)
                if item.is_broken_symlink:
                    hbox.get_style_context().add_class("files-broken-symlink")
                hbox.pack_start(
                    self._make_item_icon_widget(item, pixel_size=20), False, False, 0
                )

                label_text = item.name
                if item.is_dir and not item.is_writable:
                    label_text = f"{label_text} 🔒"
                elif item.is_broken_symlink:
                    label_text = f"{label_text} (broken link)"
                elif item.is_symlink:
                    label_text = f"{label_text} ↗"
                name_lbl = Gtk.Label(label=label_text, xalign=0.0)
                name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                hbox.pack_start(name_lbl, True, True, 0)

                mtime_lbl = Gtk.Label(label=format_modified_ts(item.modified_ts), xalign=0.0)
                mtime_lbl.set_width_chars(16)
                mtime_lbl.get_style_context().add_class("kali-ux-muted")
                hbox.pack_start(mtime_lbl, False, False, 0)

                kind_lbl = Gtk.Label(
                    label=describe_mime_type(item.mime_type, is_dir=item.is_dir), xalign=0.0
                )
                kind_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                kind_lbl.set_width_chars(16)
                kind_lbl.get_style_context().add_class("kali-ux-muted")
                hbox.pack_start(kind_lbl, False, False, 0)

                size_lbl = Gtk.Label(label=format_size(item.size, is_dir=item.is_dir), xalign=1.0)
                size_lbl.set_width_chars(10)
                size_lbl.get_style_context().add_class("kali-ux-muted")
                hbox.pack_start(size_lbl, False, False, 0)

                ev = Gtk.EventBox()
                ev.set_visible_window(False)
                ev.set_above_child(False)
                ev.add(hbox)
                ev.connect(
                    "button-press-event",
                    lambda w, event, fi=item, r=row: self._on_item_button_press(event, fi, w, r),
                )
                self._install_file_drag_source(ev, item)
                if item.is_dir:
                    self._install_file_drop_target(ev, lambda u=item.uri: u)
                row.add(ev)
                self._dir_listbox.add(row)
                if item.uri in selected_set:
                    self._dir_listbox.select_row(row)
                if focus_uri and item.uri == focus_uri:
                    focus_widget_holder.append(row)

            self._dir_listbox.show_all()
            if end < len(items):
                GLib.idle_add(_append_chunk, end)
            else:
                if focus_widget_holder:
                    target_w = focus_widget_holder[0]
                    if tab is not None:
                        tab.pending_focus_uri = None
                    GLib.idle_add(
                        lambda w=target_w: (
                            self._scroll_widget_into_view(self._dir_scroll, w),
                            w.grab_focus(),
                            False,
                        )[2]
                    )
                elif vadj is not None and saved_scroll > 0:
                    GLib.idle_add(
                        lambda: (vadj.set_value(min(saved_scroll, vadj.get_upper())), False)[1]
                    )
            return False

        _append_chunk(0)

    def _render_status(self) -> None:
        tab = self.model.active_tab
        if tab is None:
            self._status_label.set_text("")
            return
        notice = self.controller.status_notice
        if notice:
            if self._notice_timer_id is not None:
                try:
                    self._GLib.source_remove(self._notice_timer_id)
                except Exception:
                    pass
            self._notice_timer_id = self._GLib.timeout_add(3000, self._clear_status_notice)
        if tab.location.uri == HOME_URI:
            count = len(self.controller.home_snapshot.pinned)
            base = f"Home · {count} pinned locations"
            self._status_label.set_text(f"{base}  —  {notice}" if notice else base)
            return
        if tab.load_state == TabLoadState.LOADING:
            self._status_label.set_text("Loading…")
            return
        total = len(tab.items)
        visible = len(tab.visible_items())
        selected = len(tab.selection)
        if tab.search_query.strip():
            base = f"{visible} of {total} items match"
        else:
            base = f"{total} items"
        if selected:
            base = f"{base} · {selected} selected"
        self._status_label.set_text(f"{base}  —  {notice}" if notice else base)

    def _clear_status_notice(self) -> bool:
        self._notice_timer_id = None
        if self.controller.status_notice is not None:
            self.controller.status_notice = None
            self._render_status()
        return False

    # ---- Drag-and-drop & search helpers ----

    def _active_dir_uri(self) -> str | None:
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI or tab.location.is_virtual:
            return None
        return tab.location.uri

    def _install_file_drag_source(self, widget, item: FileItem) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        uri_target = Gtk.TargetEntry.new(URI_LIST_MIME, 0, 1)
        widget.drag_source_set(
            Gdk.ModifierType.BUTTON1_MASK,
            [uri_target],
            Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
        )

        def _on_drag_get(_w, _ctx, sel, _info, _time, fi=item) -> None:
            tab = self.model.active_tab
            if tab is not None and fi.uri in tab.selection:
                uris = list(tab.selection)
            else:
                uris = [fi.uri]
            sel.set_uris(uris)

        widget.connect("drag-begin", lambda *_: setattr(self, "_pending_single_select", None))
        widget.connect("drag-data-get", _on_drag_get)

    def _install_file_drop_target(self, widget, dest_uri_getter: Callable[[], str | None]) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        uri_target = Gtk.TargetEntry.new(URI_LIST_MIME, 0, 1)
        widget.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [uri_target],
            Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
        )
        widget.connect(
            "drag-data-received",
            lambda _w, ctx, _x, _y, sel, _info, _time: self._handle_uri_drop(
                ctx, sel, dest_uri_getter()
            ),
        )

    def _handle_uri_drop(self, drag_context, selection_data, dest_uri: str | None) -> None:
        if not dest_uri or dest_uri == HOME_URI:
            return
        uris = list(selection_data.get_uris() or ())
        if not uris:
            raw = selection_data.get_text()
            if raw:
                uris = list(decode_uri_list(raw))
        if not uris:
            return
        copy_requested = drag_context.get_selected_action() == self._Gdk.DragAction.COPY
        self._start_drop_transfer(uris, dest_uri, copy_requested=copy_requested)

    def _start_drop_transfer(
        self,
        uris: list[str],
        dest_uri: str,
        *,
        copy_requested: bool,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> None:
        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                choice = self._prompt_conflict_dialog(len(result.conflict_uris))
                if choice is not None:
                    self._start_drop_transfer(
                        uris,
                        dest_uri,
                        copy_requested=copy_requested,
                        conflict=choice,
                    )

        self.controller.drop_uris_into_async(
            uris,
            dest_uri,
            copy_requested=copy_requested,
            conflict=conflict,
            on_done=_on_done,
        )

    def _on_search_changed(self, entry) -> None:
        if self._syncing_search:
            return
        self.controller.set_search_query(entry.get_text())

    def _on_search_key_press(self, _entry, event) -> bool:
        if event.keyval == self._Gdk.KEY_Escape:
            self._clear_search_and_focus()
            return True
        return False

    def _clear_search_and_focus(self) -> None:
        self.controller.clear_search()
        self._dir_listbox.grab_focus()

    def _toggle_pin_active_folder(self) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.is_virtual:
            return
        if self.controller.is_user_pinned(tab.location.uri):
            self.controller.unpin_folder(tab.location.uri)
        else:
            self.controller.pin_folder(tab.location)

    # ---- Interaction handlers ----

    def _dismiss_error(self) -> None:
        self.model.address_bar.error_message = None
        self.controller.clear_transient_error()
        self._error_banner.hide()

    def _capture_active_scroll(self) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return
        scroll_win = self._icons_scroll if tab.view_mode == ViewMode.ICONS else self._dir_scroll
        vadj = scroll_win.get_vadjustment()
        if vadj is not None:
            val = float(vadj.get_value())
            tab.scroll_offset = val
            tab.scroll_positions[tab.location.uri] = val

    @staticmethod
    def _scroll_widget_into_view(scroll_win, widget) -> None:
        vadj = scroll_win.get_vadjustment()
        if vadj is None:
            return
        alloc = widget.get_allocation()
        page_size = vadj.get_page_size()
        if page_size <= 0:
            return
        cur = vadj.get_value()
        top = float(alloc.y)
        bottom = float(alloc.y + alloc.height)
        if top < cur or bottom > (cur + page_size):
            # Center the returned-to folder cleanly inside the viewport.
            target = max(0.0, top - max(0.0, (page_size - alloc.height) / 2.0))
            max_val = max(0.0, vadj.get_upper() - page_size)
            vadj.set_value(min(target, max_val))

    def _navigate_to(self, location: Location) -> None:
        self._capture_active_scroll()
        self.controller.navigate_to(location)

    def _go_back(self) -> None:
        self._capture_active_scroll()
        self.controller.go_back()

    def _go_forward(self) -> None:
        self._capture_active_scroll()
        self.controller.go_forward()

    def _go_up(self) -> None:
        self._capture_active_scroll()
        self.controller.go_up()

    def _new_tab(self, location: Location | None = None, *, activate: bool = True) -> None:
        self._capture_active_scroll()
        self.controller.new_tab(location=location, activate=activate)
        if not activate:
            self._render_tabs()

    def _close_tab(self, tab_id: str | None = None) -> None:
        should_close = self.controller.close_tab(tab_id)
        if should_close and self.window is not None:
            self._restoring_geometry = False
            self._save_session_and_geometry(capture_live=True)
            self.window.destroy()

    def _activate_tab(self, tab_id: str) -> None:
        self._capture_active_scroll()
        self.controller.activate_tab(tab_id)

    def _begin_address_edit(self) -> None:
        self.model.begin_address_edit()
        self._render_navigation_and_address()
        self._address_entry.grab_focus()
        self._address_entry.select_region(0, -1)

    def _on_address_area_click(self, _widget, event) -> bool:
        if event.button == 1:
            self._begin_address_edit()
            return True
        return False

    def _on_address_activate(self, entry) -> None:
        if not self.controller.commit_address(entry.get_text()):
            self._render_navigation_and_address()

    def _on_address_entry_key(self, _entry, event) -> bool:
        if event.keyval == self._Gdk.KEY_Escape:
            self.model.cancel_address_edit()
            self._render_navigation_and_address()
            return True
        return False

    def _on_tab_button_press(self, event, tab_id: str, widget=None) -> bool:
        if event.button == 2:
            self._close_tab(tab_id)
            return True
        if event.button == 3 and widget is not None:
            self._show_tab_context_menu(widget, tab_id, pointer_pos=(event.x, event.y))
            return True
        return False

    def _show_tab_context_menu(
        self,
        anchor_widget,
        tab_id: str,
        *,
        pointer_pos: tuple[float, float] | None = None,
    ) -> None:
        Gtk = self._Gtk
        pop = Gtk.Popover.new(anchor_widget)
        self._anchor_popover_at_pointer(pop, pointer_pos)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(8)
        for label, cb, enabled in (
            ("Duplicate Tab", lambda tid=tab_id: self.controller.duplicate_tab(tid), True),
            (
                "Close Other Tabs",
                lambda tid=tab_id: self.controller.close_other_tabs(tid),
                len(self.model.tabs) > 1,
            ),
            ("Close Tab", lambda tid=tab_id: self._close_tab(tid), True),
        ):
            btn = Gtk.Button(label=label)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("files-sidebar-btn")
            btn.set_sensitive(enabled)
            btn.connect("clicked", lambda _w, fn=cb, p=pop: (p.popdown(), fn()))
            box.pack_start(btn, False, False, 0)
        box.show_all()
        pop.add(box)
        pop.popup()

    def _on_tab_pill_drop(
        self,
        drag_context,
        selection_data,
        info: int,
        dest_tab_id: str,
        dest_tab_uri: str,
    ) -> None:
        if info == 1:
            self._handle_uri_drop(drag_context, selection_data, dest_tab_uri)
            return
        raw = selection_data.get_text()
        if raw is None:
            return
        src_tab_id = raw.strip()
        if src_tab_id and self.controller.reorder_tab_by_id(src_tab_id, dest_tab_id):
            self._render_tabs()

    def _on_place_middle_click(self, event, uri: str) -> bool:
        if event.button == 2:
            self._new_tab(Location.from_uri(uri), activate=False)
            return True
        return False

    def _on_item_button_press(self, event, item: FileItem, widget=None, container=None) -> bool:
        Gdk = self._Gdk
        tab = self.model.active_tab
        if event.button == 1 and event.type == Gdk.EventType._2BUTTON_PRESS:
            if item.is_dir:
                self._navigate_to(Location.from_uri(item.uri))
            else:
                self._open_or_choose_app(item)
            return True
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS and container is not None:
            ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
            shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
            is_icons = tab is not None and tab.view_mode == ViewMode.ICONS
            idx = container.get_index()
            if shift and self._selection_anchor_index is not None:
                lo, hi = sorted((self._selection_anchor_index, idx))
                if is_icons:
                    if not ctrl:
                        self._icons_flowbox.unselect_all()
                    for c in self._icons_flowbox.get_children():
                        if lo <= c.get_index() <= hi:
                            self._icons_flowbox.select_child(c)
                else:
                    if not ctrl:
                        self._dir_listbox.unselect_all()
                    for r in self._dir_listbox.get_children():
                        if lo <= r.get_index() <= hi:
                            self._dir_listbox.select_row(r)
                return True
            if ctrl:
                self._selection_anchor_index = idx
                if is_icons:
                    if container.is_selected():
                        self._icons_flowbox.unselect_child(container)
                    else:
                        self._icons_flowbox.select_child(container)
                else:
                    if container.is_selected():
                        self._dir_listbox.unselect_row(container)
                    else:
                        self._dir_listbox.select_row(container)
                return True
            self._selection_anchor_index = idx
            if not container.is_selected():
                if is_icons:
                    self._icons_flowbox.unselect_all()
                    self._icons_flowbox.select_child(container)
                else:
                    self._dir_listbox.unselect_all()
                    self._dir_listbox.select_row(container)
                self._pending_single_select = None
            else:
                # Keep multi-selection intact on press so the user can drag all selected items;
                # collapse to single item on release if no drag happened.
                self._pending_single_select = (container, is_icons)
            return False
        if event.button == 2 and item.is_dir:
            self._new_tab(Location.from_uri(item.uri), activate=False)
            return True
        if event.button == 3 and widget is not None:
            if tab is not None and item.uri not in tab.selection and container is not None:
                if tab.view_mode == ViewMode.ICONS:
                    self._icons_flowbox.unselect_all()
                    self._icons_flowbox.select_child(container)
                else:
                    self._dir_listbox.unselect_all()
                    self._dir_listbox.select_row(container)
            self._show_context_menu(widget, item, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_list_bg_button_press(self, listbox, event) -> bool:
        row = listbox.get_row_at_y(int(event.y))
        if row is not None:
            return False
        listbox.unselect_all()
        self._selection_anchor_index = None
        if event.button == 1:
            self._list_rubber_start = (event.x, event.y)
            self._list_rubber_current = (event.x, event.y)
            listbox.queue_draw()
            return True
        if event.button == 3:
            self._show_context_menu(listbox, None, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_list_motion(self, listbox, event) -> bool:
        if self._list_rubber_start is None:
            return False
        if not (event.state & self._Gdk.ModifierType.BUTTON1_MASK):
            self._list_rubber_start = None
            self._list_rubber_current = None
            listbox.queue_draw()
            return False
        self._list_rubber_current = (event.x, event.y)
        listbox.queue_draw()
        x1, y1 = self._list_rubber_start
        ry1, ry2 = min(y1, event.y), max(y1, event.y)
        if abs(event.x - x1) < 6 and (ry2 - ry1) < 6:
            return False
        for row in listbox.get_children():
            alloc = row.get_allocation()
            if alloc.y < ry2 and (alloc.y + alloc.height) > ry1:
                listbox.select_row(row)
            else:
                listbox.unselect_row(row)
        return True

    def _on_list_release(self, listbox, _event) -> bool:
        if self._list_rubber_start is not None:
            self._list_rubber_start = None
            self._list_rubber_current = None
            listbox.queue_draw()
        if self._pending_single_select is not None:
            container, is_icons = self._pending_single_select
            self._pending_single_select = None
            if not is_icons:
                self._dir_listbox.unselect_all()
                self._dir_listbox.select_row(container)
        return False

    def _on_list_rubber_draw(self, area, cr) -> bool:
        return self._draw_rubber_rect(area, cr, self._list_rubber_start, self._list_rubber_current)

    def _on_icons_canvas_button_press(self, canvas, event) -> bool:
        # Ignore clicks that originated on an icon tile inside _icons_flowbox.
        coords = canvas.translate_coordinates(self._icons_flowbox, int(event.x), int(event.y))
        if coords is not None:
            fx, fy = coords
            if self._icons_flowbox.get_child_at_pos(int(fx), int(fy)) is not None:
                return False
        self._icons_flowbox.unselect_all()
        self._selection_anchor_index = None
        if event.button == 1:
            self._rubber_band_start = (event.x, event.y)
            self._rubber_band_current = (event.x, event.y)
            self._icons_canvas.queue_draw()
            return True
        if event.button == 3:
            self._show_context_menu(canvas, None, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_icons_bg_button_press(self, flowbox, event) -> bool:
        child = flowbox.get_child_at_pos(int(event.x), int(event.y))
        if child is not None:
            self._rubber_band_start = None
            self._rubber_band_current = None
            return False
        flowbox.unselect_all()
        self._selection_anchor_index = None
        if event.button == 1:
            coords = flowbox.translate_coordinates(self._icons_canvas, int(event.x), int(event.y))
            pt = (float(coords[0]), float(coords[1])) if coords is not None else (event.x, event.y)
            self._rubber_band_start = pt
            self._rubber_band_current = pt
            self._icons_canvas.queue_draw()
            return True
        if event.button == 3:
            self._show_context_menu(flowbox, None, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_icons_motion(self, widget, event) -> bool:
        if self._rubber_band_start is None:
            return False
        if not (event.state & self._Gdk.ModifierType.BUTTON1_MASK):
            self._rubber_band_start = None
            self._rubber_band_current = None
            self._icons_canvas.queue_draw()
            return False
        if widget is not self._icons_canvas:
            coords = widget.translate_coordinates(self._icons_canvas, int(event.x), int(event.y))
            cur = (float(coords[0]), float(coords[1])) if coords is not None else (event.x, event.y)
        else:
            cur = (event.x, event.y)
        self._rubber_band_current = cur
        self._icons_canvas.queue_draw()

        x1, y1 = self._rubber_band_start
        rx1, rx2 = min(x1, cur[0]), max(x1, cur[0])
        ry1, ry2 = min(y1, cur[1]), max(y1, cur[1])
        if (rx2 - rx1) < 6 and (ry2 - ry1) < 6:
            return False
        fb_alloc = self._icons_flowbox.get_allocation()
        for child in self._icons_flowbox.get_children():
            alloc = child.get_allocation()
            cx = alloc.x + fb_alloc.x
            cy = alloc.y + fb_alloc.y
            intersects = (
                cx < rx2
                and (cx + alloc.width) > rx1
                and cy < ry2
                and (cy + alloc.height) > ry1
            )
            if intersects:
                self._icons_flowbox.select_child(child)
            else:
                self._icons_flowbox.unselect_child(child)
        return True

    def _on_icons_release(self, _widget, _event) -> bool:
        if self._rubber_band_start is not None:
            self._rubber_band_start = None
            self._rubber_band_current = None
            self._icons_canvas.queue_draw()
        if self._pending_single_select is not None:
            container, is_icons = self._pending_single_select
            self._pending_single_select = None
            if is_icons:
                self._icons_flowbox.unselect_all()
                self._icons_flowbox.select_child(container)
        return False

    def _on_rubber_band_draw(self, area, cr) -> bool:
        return self._draw_rubber_rect(area, cr, self._rubber_band_start, self._rubber_band_current)

    def _draw_rubber_rect(self, area, cr, start, current) -> bool:
        if start is None or current is None:
            return False
        x1, y1 = start
        x2, y2 = current
        rx, ry = min(x1, x2), min(y1, y2)
        rw, rh = abs(x2 - x1), abs(y2 - y1)
        if rw < 6 and rh < 6:
            return False
        ok, rgba = area.get_style_context().lookup_color("theme_selected_bg_color")
        if ok:
            r, g, b = rgba.red, rgba.green, rgba.blue
        else:
            r, g, b = 0.24, 0.56, 0.96
        cr.set_source_rgba(r, g, b, 0.20)
        cr.rectangle(rx, ry, rw, rh)
        cr.fill_preserve()
        cr.set_source_rgba(r, g, b, 0.80)
        cr.set_line_width(1.25)
        cr.stroke()
        return False

    def _on_icons_scroll_event(self, _widget, event) -> bool:
        if not (event.state & self._Gdk.ModifierType.CONTROL_MASK):
            return False
        if event.direction == self._Gdk.ScrollDirection.UP or event.delta_y < 0:
            self.controller.zoom_icons(1)
            return True
        if event.direction == self._Gdk.ScrollDirection.DOWN or event.delta_y > 0:
            self.controller.zoom_icons(-1)
            return True
        return False

    def _on_icon_child_activated(self, _flowbox, child) -> None:
        item: FileItem | None = getattr(child, "_kali_item", None)
        if item is None:
            return
        if item.is_dir:
            self._navigate_to(Location.from_uri(item.uri))
        else:
            self._open_or_choose_app(item)

    def _on_icon_selection_changed(self, flowbox) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        selected = [
            child._kali_item.uri
            for child in flowbox.get_selected_children()
            if hasattr(child, "_kali_item")
        ]
        tab.set_selection(selected)
        self._render_action_bar()
        self._render_details_pane()
        self._render_status()

    def _on_dir_row_activated(self, _listbox, row) -> None:
        item: FileItem | None = getattr(row, "_kali_item", None)
        if item is None:
            return
        if item.is_dir:
            self._navigate_to(Location.from_uri(item.uri))
        else:
            self._open_or_choose_app(item)

    def _prompt_compress(self) -> None:
        tab = self.model.active_tab
        if tab is None or not tab.selection:
            return
        selected = tab.selected_items()
        default_stem = selected[0].name if len(selected) == 1 else tab.title
        if len(selected) == 1 and not selected[0].is_dir:
            default_stem = Path(selected[0].name).stem or selected[0].name

        Gtk = self._Gtk
        dialog = Gtk.Dialog(
            title="Compress",
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Create Archive", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_border_width(14)
        area.set_spacing(10)

        area.pack_start(Gtk.Label(label="Archive name:", xalign=0.0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_text(default_stem)
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)

        area.pack_start(Gtk.Label(label="Format:", xalign=0.0), False, False, 0)
        combo = Gtk.ComboBoxText()
        for fmt in COMPRESS_FORMATS:
            combo.append(fmt, f".{fmt}")
        combo.set_active(0)
        area.pack_start(combo, False, False, 0)

        dialog.show_all()
        resp = dialog.run()
        stem = entry.get_text().strip()
        fmt = combo.get_active_id() or "zip"
        dialog.destroy()
        if resp != Gtk.ResponseType.OK or not stem:
            return
        archive_name = stem if stem.endswith(f".{fmt}") else f"{stem}.{fmt}"
        self.controller.compress_selected_async(archive_name, fmt=fmt)

    def _prompt_extract_to(self, archive_uri: str) -> None:
        Gtk = self._Gtk
        dialog = Gtk.FileChooserDialog(
            title="Extract Archive To…",
            transient_for=self.window,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Extract Here", Gtk.ResponseType.OK)
        tab = self.model.active_tab
        if tab is not None and tab.location.posix_path:
            dialog.set_current_folder(tab.location.posix_path)
        resp = dialog.run()
        chosen = dialog.get_uri() if resp == Gtk.ResponseType.OK else None
        dialog.destroy()
        if chosen:
            self.controller.extract_archive_async(archive_uri, dest_dir_uri=chosen)

    def _show_properties_dialog(self, item: FileItem) -> None:
        Gtk, GLib = self._Gtk, self._GLib
        details = self.controller.metadata_provider.get_details(item.uri)
        loc = Location.from_uri(item.uri)
        local_path = loc.posix_path

        dialog = Gtk.Dialog(
            title=f"{item.name} — Properties",
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(430, 360)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        notebook = Gtk.Notebook()
        dialog.get_content_area().pack_start(notebook, True, True, 0)

        # Tab 1: General
        gen_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gen_box.set_border_width(14)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        top.pack_start(self._make_item_icon_widget(item, pixel_size=48), False, False, 0)
        title_lbl = Gtk.Label(label=item.name, xalign=0.0)
        title_lbl.get_style_context().add_class("kali-ux-title")
        title_lbl.set_line_wrap(True)
        top.pack_start(title_lbl, True, True, 0)
        gen_box.pack_start(top, False, False, 4)

        rows = [
            ("Type", describe_mime_type(item.mime_type, is_dir=item.is_dir)),
            ("Location", str(Path(local_path).parent) if local_path else item.uri),
            ("Size", format_size(item.size, is_dir=item.is_dir)),
            ("Modified", format_modified_ts(item.modified_ts)),
        ]
        if details is not None and details.owner:
            rows.append(("Owner", details.owner))
        if details is not None and details.symlink_target:
            rows.append(("Symlink Target", details.symlink_target))
        for k, v in rows:
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            kl = Gtk.Label(label=f"{k}:", xalign=0.0)
            kl.set_width_chars(14)
            kl.get_style_context().add_class("kali-ux-muted")
            vl = Gtk.Label(label=v, xalign=0.0)
            vl.set_selectable(True)
            vl.set_line_wrap(True)
            r.pack_start(kl, False, False, 0)
            r.pack_start(vl, True, True, 0)
            gen_box.pack_start(r, False, False, 0)

        if not item.is_dir:
            def_app = get_default_app_for_mime(item.mime_type)
            ow_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ow_k = Gtk.Label(label="Opens with:", xalign=0.0)
            ow_k.set_width_chars(14)
            ow_k.get_style_context().add_class("kali-ux-muted")
            ow_v = Gtk.Label(
                label=def_app.display_name if def_app is not None else "No default app",
                xalign=0.0,
            )
            ow_btn = Gtk.Button(label="Change…")

            def _change_default(*_args) -> None:
                chosen = self._show_open_with_dialog(item, set_default_only=True)
                if chosen is not None:
                    ow_v.set_text(chosen)

            ow_btn.connect("clicked", _change_default)
            ow_row.pack_start(ow_k, False, False, 0)
            ow_row.pack_start(ow_v, True, True, 0)
            ow_row.pack_end(ow_btn, False, False, 0)
            gen_box.pack_start(ow_row, False, False, 4)

        notebook.append_page(gen_box, Gtk.Label(label="General"))

        # Tab 2: Permissions (with chmod +x toggle for Kali workflows)
        perm_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        perm_box.set_border_width(14)
        perm_status = Gtk.Label(label="", xalign=0.0)
        perm_status.get_style_context().add_class("kali-ux-muted")
        if local_path and os.path.exists(local_path):
            st = os.stat(local_path)
            mode = stat.S_IMODE(st.st_mode)
            mode_lbl = Gtk.Label(label=f"Mode: {stat.filemode(st.st_mode)} ({oct(mode)})", xalign=0.0)
            perm_box.pack_start(mode_lbl, False, False, 0)

            def _toggle_bit(bit: int, active: bool) -> None:
                try:
                    cur = stat.S_IMODE(os.stat(local_path).st_mode)
                    new_mode = (cur | bit) if active else (cur & ~bit)
                    os.chmod(local_path, new_mode)
                    mode_lbl.set_text(
                        f"Mode: {stat.filemode(os.stat(local_path).st_mode)} ({oct(new_mode)})"
                    )
                    perm_status.set_text("Permissions updated.")
                except OSError as exc:
                    perm_status.set_text(f"Cannot change permissions: {exc}")

            for label, bit in (
                ("Owner can write", stat.S_IWUSR),
                ("Group can read", stat.S_IRGRP),
                ("Others can read", stat.S_IROTH),
            ):
                chk = Gtk.CheckButton(label=label)
                chk.set_active(bool(mode & bit))
                chk.connect("toggled", lambda w, b=bit: _toggle_bit(b, bool(w.get_active())))
                perm_box.pack_start(chk, False, False, 0)

            if not item.is_dir:
                exec_chk = Gtk.CheckButton(label="Allow this file to run as a program (chmod +x)")
                exec_chk.set_active(bool(mode & stat.S_IXUSR))
                exec_chk.connect(
                    "toggled",
                    lambda w: _toggle_bit(stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH, bool(w.get_active())),
                )
                perm_box.pack_start(exec_chk, False, False, 4)
        else:
            perm_box.pack_start(
                Gtk.Label(label="Permissions cannot be edited for this location.", xalign=0.0),
                False,
                False,
                0,
            )
        perm_box.pack_start(perm_status, False, False, 0)
        notebook.append_page(perm_box, Gtk.Label(label="Permissions"))

        # Tab 3: Checksums (async SHA-256 / MD5 for files)
        if not item.is_dir and local_path and os.path.isfile(local_path):
            hash_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            hash_box.set_border_width(14)
            sha_lbl = Gtk.Label(label="SHA-256: (click Compute)", xalign=0.0)
            sha_lbl.set_selectable(True)
            sha_lbl.set_line_wrap(True)
            md5_lbl = Gtk.Label(label="MD5: (click Compute)", xalign=0.0)
            md5_lbl.set_selectable(True)
            md5_lbl.set_line_wrap(True)
            compute_btn = Gtk.Button(label="Compute SHA-256 & MD5")

            def _compute(*_args) -> None:
                compute_btn.set_sensitive(False)
                sha_lbl.set_text("SHA-256: Computing…")
                md5_lbl.set_text("MD5: Computing…")

                def _worker() -> None:
                    h_sha = hashlib.sha256()
                    h_md5 = hashlib.md5(usedforsecurity=False)
                    try:
                        with open(local_path, "rb") as fh:
                            while True:
                                chunk = fh.read(65536)
                                if not chunk:
                                    break
                                h_sha.update(chunk)
                                h_md5.update(chunk)
                        sha_hex = h_sha.hexdigest()
                        md5_hex = h_md5.hexdigest()
                    except OSError as exc:
                        sha_hex = f"Error: {exc}"
                        md5_hex = ""

                    def _apply() -> bool:
                        sha_lbl.set_text(f"SHA-256: {sha_hex}")
                        md5_lbl.set_text(f"MD5: {md5_hex}")
                        compute_btn.set_sensitive(True)
                        return False

                    GLib.idle_add(_apply)

                threading.Thread(target=_worker, daemon=True).start()

            compute_btn.connect("clicked", _compute)
            hash_box.pack_start(compute_btn, False, False, 0)
            hash_box.pack_start(sha_lbl, False, False, 0)
            hash_box.pack_start(md5_lbl, False, False, 0)
            notebook.append_page(hash_box, Gtk.Label(label="Checksums"))

        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _show_open_with_dialog(
        self,
        item: FileItem,
        *,
        set_default_only: bool = False,
        uris: Sequence[str] | None = None,
    ) -> str | None:
        """Show a searchable dialog to choose an app and optionally set it as default."""
        Gtk = self._Gtk
        type_desc = describe_mime_type(item.mime_type, is_dir=item.is_dir)
        recommended = list_apps_for_mime(item.mime_type, limit=12)
        rec_ids = {a.desktop_id for a in recommended}
        others = [a for a in list_all_desktop_apps() if a.desktop_id not in rec_ids]
        all_apps = recommended + others
        current_default = get_default_app_for_mime(item.mime_type)

        dialog = Gtk.Dialog(
            title=f"Choose Application — {item.name}",
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(420, 460)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        action_label = "Set as Default" if set_default_only else "Open"
        ok_btn = dialog.add_button(action_label, Gtk.ResponseType.OK)
        ok_btn.set_sensitive(False)
        dialog.set_default_response(Gtk.ResponseType.OK)

        area = dialog.get_content_area()
        area.set_border_width(14)
        area.set_spacing(10)

        hdr = Gtk.Label(
            label=f"Select an application for {type_desc} ({item.mime_type}):",
            xalign=0.0,
        )
        hdr.set_line_wrap(True)
        area.pack_start(hdr, False, False, 0)

        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search installed applications (e.g. VLC, MPV, Code)…")
        area.pack_start(search, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(260)
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.get_style_context().add_class("files-listbox")
        scroll.add(listbox)
        area.pack_start(scroll, True, True, 0)

        always_chk = Gtk.CheckButton(
            label=f"Always use this application to open {type_desc} files"
        )
        always_chk.set_active(set_default_only or current_default is None)
        if set_default_only:
            always_chk.set_sensitive(False)
        area.pack_start(always_chk, False, False, 0)

        def _populate(query: str = "") -> None:
            for child in listbox.get_children():
                listbox.remove(child)
            q = query.strip().lower()
            for app in all_apps:
                if q and q not in app.display_name.lower() and q not in app.desktop_id.lower():
                    continue
                row = Gtk.ListBoxRow()
                row._kali_app = app
                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                hbox.set_border_width(6)
                if app.gicon is not None:
                    img = Gtk.Image.new_from_gicon(app.gicon, Gtk.IconSize.LARGE_TOOLBAR)
                else:
                    img = Gtk.Image.new_from_icon_name(
                        "application-x-executable", Gtk.IconSize.LARGE_TOOLBAR
                    )
                img.set_pixel_size(24)
                hbox.pack_start(img, False, False, 0)
                lbl_text = (
                    f"{app.display_name} (Current Default)"
                    if current_default and app.desktop_id == current_default.desktop_id
                    else app.display_name
                )
                hbox.pack_start(Gtk.Label(label=lbl_text, xalign=0.0), True, True, 0)
                row.add(hbox)
                listbox.add(row)
            listbox.show_all()

        def _on_sel_changed(*_args) -> None:
            ok_btn.set_sensitive(listbox.get_selected_row() is not None)

        listbox.connect("selected-rows-changed", _on_sel_changed)
        listbox.connect("row-activated", lambda *_: dialog.response(Gtk.ResponseType.OK))
        search.connect("search-changed", lambda e: _populate(e.get_text()))
        _populate()

        dialog.show_all()
        resp = dialog.run()
        selected_row = listbox.get_selected_row()
        chosen_app = getattr(selected_row, "_kali_app", None) if selected_row is not None else None
        make_default = bool(always_chk.get_active())
        dialog.destroy()

        if resp != Gtk.ResponseType.OK or chosen_app is None:
            return None

        if make_default:
            self.controller.set_default_app(item.mime_type, chosen_app.desktop_id)
        if not set_default_only:
            target_uris = list(uris) if uris else [item.uri]
            self.controller.open_files_with(target_uris, chosen_app.desktop_id)
        return chosen_app.display_name

    def _open_or_choose_app(self, item: FileItem) -> None:
        res = self.controller.open_file(item.uri)
        if not res.ok:
            self._show_open_with_dialog(item)

    def _activate_selected_items(self) -> bool:
        """Open all selected items (like Thunar on Enter): batch files by default app, open multiple folders in tabs."""
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return False
        selected = tab.selected_items()
        if not selected:
            return False
        if len(selected) == 1:
            only = selected[0]
            if only.is_dir:
                self._navigate_to(Location.from_uri(only.uri))
            else:
                self._open_or_choose_app(only)
            return True

        dirs = [it for it in selected if it.is_dir]
        files = [it for it in selected if not it.is_dir]
        if files:
            results = self.controller.open_files(files)
            if results and all(not r.ok for r in results):
                self._show_open_with_dialog(files[0], uris=[f.uri for f in files])
        for folder in dirs:
            self._new_tab(Location.from_uri(folder.uri), activate=False)
        return True

    def _prompt_new_folder(self) -> None:
        if not self.controller.action_availability().can_create_folder:
            return
        name = self._prompt_text_dialog("New Folder", "Folder name:", "")
        if name is None:
            return

        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                self.controller.transient_error = result.error_message
                self._render_navigation_and_address()

        self.controller.create_folder_async(name, on_done=_on_done)

    def _prompt_new_file(self) -> None:
        if not self.controller.action_availability().can_create_folder:
            return
        name = self._prompt_text_dialog("New Empty File", "File name:", "untitled.txt", select_end=8)
        if name is None:
            return

        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                self.controller.transient_error = result.error_message
                self._render_navigation_and_address()

        self.controller.create_file_async(name, on_done=_on_done)

    def _prompt_rename(self) -> None:
        tab = self.model.active_tab
        if tab is None or not self.controller.action_availability().can_rename:
            return
        selected = tab.selected_items()
        if len(selected) != 1:
            return
        item = selected[0]
        stem_end = rename_stem_selection_end(item.name, is_dir=item.is_dir)
        new_name = self._prompt_text_dialog("Rename", "New name:", item.name, select_end=stem_end)
        if new_name is None or new_name == item.name:
            return

        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                self.controller.transient_error = result.error_message
                self._render_navigation_and_address()

        self.controller.rename_selected_async(new_name, on_done=_on_done)

    def _prompt_text_dialog(
        self,
        title: str,
        prompt: str,
        initial: str,
        *,
        select_end: int | None = None,
    ) -> str | None:
        Gtk = self._Gtk
        dialog = Gtk.Dialog(
            title=title,
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("OK", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_border_width(12)
        area.set_spacing(8)
        area.pack_start(Gtk.Label(label=prompt, xalign=0.0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_text(initial)
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)
        dialog.show_all()
        entry.grab_focus()
        if select_end is not None:
            entry.select_region(0, select_end)
        response = dialog.run()
        value = entry.get_text() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        return value

    def _confirm_permanent_delete(self) -> None:
        tab = self.model.active_tab
        if tab is None or not self.controller.action_availability().can_permanent_delete:
            return
        count = len(tab.selection)
        Gtk = self._Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=f"Permanently delete {count} {'item' if count == 1 else 'items'}?",
        )
        dialog.format_secondary_text("This cannot be undone and will bypass the Trash.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Delete Permanently", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.OK:
            self.controller.delete_permanently_selected_async()

    def _confirm_empty_trash(self) -> None:
        if not self.controller.action_availability().can_empty_trash:
            return
        Gtk = self._Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text="Empty Trash?",
        )
        dialog.format_secondary_text("All items in Trash will be permanently deleted.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Empty Trash", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.OK:
            self.controller.empty_trash_async()

    def _start_paste(self, conflict: ConflictPolicy = ConflictPolicy.ASK) -> None:
        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                choice = self._prompt_conflict_dialog(len(result.conflict_uris))
                if choice is not None:
                    self._start_paste(conflict=choice)

        self.controller.paste_async(conflict=conflict, on_done=_on_done)

    def _prompt_conflict_dialog(self, conflict_count: int) -> ConflictPolicy | None:
        Gtk = self._Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="File name conflict",
        )
        noun = "item" if conflict_count == 1 else "items"
        dialog.format_secondary_text(
            f"{conflict_count} {noun} already exist in this folder. How would you like to proceed?"
        )
        dialog.add_button("Cancel", 0)
        dialog.add_button("Skip", 1)
        dialog.add_button("Keep Both", 2)
        dialog.add_button("Replace", 3)
        dialog.set_default_response(2)
        response = dialog.run()
        dialog.destroy()
        return {
            1: ConflictPolicy.SKIP,
            2: ConflictPolicy.KEEP_BOTH,
            3: ConflictPolicy.REPLACE,
        }.get(response)

    def _on_dir_selection_changed(self, listbox) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        selected = [
            row._kali_item.uri
            for row in listbox.get_selected_rows()
            if hasattr(row, "_kali_item")
        ]
        tab.set_selection(selected)
        self._render_action_bar()
        self._render_details_pane()
        self._render_status()

    def _on_key_press(self, _window, event) -> bool:
        Gdk = self._Gdk
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        key = event.keyval
        in_text_input = (
            self.model.address_bar.mode == AddressBarMode.ENTRY
            or self._search_entry.has_focus()
        )

        if ctrl and key in (Gdk.KEY_t, Gdk.KEY_T):
            self._new_tab()
            return True
        if ctrl and key in (Gdk.KEY_w, Gdk.KEY_W):
            self._close_tab()
            return True
        if ctrl and key in (Gdk.KEY_l, Gdk.KEY_L):
            self._begin_address_edit()
            return True
        if ctrl and key in (Gdk.KEY_f, Gdk.KEY_F):
            if self._search_entry.get_sensitive():
                self._search_entry.grab_focus()
                self._search_entry.select_region(0, -1)
            return True
        if ctrl and key in (Gdk.KEY_h, Gdk.KEY_H):
            self.controller.toggle_hidden()
            return True
        if not in_text_input:
            if ctrl and key in (Gdk.KEY_z, Gdk.KEY_Z):
                self.controller.undo_last_async()
                return True
            if ctrl and shift and key in (Gdk.KEY_n, Gdk.KEY_N):
                self._prompt_new_folder()
                return True
            if key == Gdk.KEY_F2:
                self._prompt_rename()
                return True
            if ctrl and key in (Gdk.KEY_x, Gdk.KEY_X):
                self.controller.cut_selected()
                return True
            if ctrl and key in (Gdk.KEY_c, Gdk.KEY_C):
                self.controller.copy_selected()
                return True
            if ctrl and key in (Gdk.KEY_v, Gdk.KEY_V):
                self._start_paste()
                return True
            if shift and key == Gdk.KEY_Delete:
                self._confirm_permanent_delete()
                return True
            if key == Gdk.KEY_Delete:
                self.controller.trash_selected_async()
                return True
            if key == Gdk.KEY_F4:
                self.controller.open_terminal_here()
                return True
            if key == Gdk.KEY_BackSpace:
                self._go_up()
                return True
            if ctrl and Gdk.KEY_1 <= key <= Gdk.KEY_9:
                self.controller.activate_tab_number(key - Gdk.KEY_0)
                return True
            if not ctrl and not alt:
                ch = chr(Gdk.keyval_to_unicode(key)) if Gdk.keyval_to_unicode(key) else ""
                if ch and ch.isprintable() and not ch.isspace():
                    self._handle_type_ahead(ch)
                    return True
            if ctrl and key in (Gdk.KEY_a, Gdk.KEY_A):
                if self.model.active_tab and self.model.active_tab.view_mode == ViewMode.ICONS:
                    self._icons_flowbox.select_all()
                else:
                    self._dir_listbox.select_all()
                return True
            if alt and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                tab = self.model.active_tab
                selected = tab.selected_items() if tab else []
                if len(selected) == 1:
                    self._show_properties_dialog(selected[0])
                else:
                    self.controller.toggle_preview_pane()
                return True
            if not ctrl and not alt and not shift and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                if self._activate_selected_items():
                    return True
            if alt and key in (Gdk.KEY_p, Gdk.KEY_P):
                self.controller.toggle_preview_pane()
                return True
            if key == Gdk.KEY_Menu or (shift and key == Gdk.KEY_F10):
                tab = self.model.active_tab
                selected = tab.selected_items() if tab else []
                self._show_context_menu(self._content_stack, selected[0] if selected else None)
                return True
        if key == Gdk.KEY_F5:
            self.controller.refresh_active_tab()
            return True
        if ctrl and key == Gdk.KEY_Tab:
            self.controller.next_tab()
            return True
        if ctrl and (key == Gdk.KEY_ISO_Left_Tab or (shift and key == Gdk.KEY_Tab)):
            self.controller.previous_tab()
            return True
        if alt and key == Gdk.KEY_Left:
            self._go_back()
            return True
        if alt and key == Gdk.KEY_Right:
            self._go_forward()
            return True
        if alt and key == Gdk.KEY_Up:
            self._go_up()
            return True
        if key == Gdk.KEY_Escape and self.model.address_bar.mode == AddressBarMode.ENTRY:
            self.model.cancel_address_edit()
            self._render_navigation_and_address()
            return True
        return False

    def _handle_type_ahead(self, ch: str) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return
        self._type_ahead_buf += ch
        if self._type_ahead_timer_id is not None:
            try:
                self._GLib.source_remove(self._type_ahead_timer_id)
            except Exception:
                pass
        self._type_ahead_timer_id = self._GLib.timeout_add(1000, self._clear_type_ahead)

        visible = tab.visible_items()
        idx = find_type_ahead_index(visible, self._type_ahead_buf)
        if idx is None:
            return
        if tab.view_mode == ViewMode.ICONS:
            children = self._icons_flowbox.get_children()
            if idx < len(children):
                self._icons_flowbox.unselect_all()
                self._icons_flowbox.select_child(children[idx])
                children[idx].grab_focus()
        else:
            row = self._dir_listbox.get_row_at_index(idx)
            if row is not None:
                self._dir_listbox.unselect_all()
                self._dir_listbox.select_row(row)
                row.grab_focus()

    def _clear_type_ahead(self) -> bool:
        self._type_ahead_timer_id = None
        self._type_ahead_buf = ""
        return False


def parse_startup_location(raw: str) -> Location:
    """Parse a CLI or desktop-entry (%U) path or URI argument into a Location."""
    cleaned = raw.strip()
    if "://" in cleaned:
        return Location.from_uri(cleaned)
    resolved = Path(cleaned).expanduser().resolve()
    return Location.from_path(resolved)


def build_initial_window_model(initial_locations: list[str] | str | None = None) -> FilesWindowModel:
    """Build a FilesWindowModel seeded with zero, one, or multiple startup paths/URIs."""
    model = FilesWindowModel()
    if not initial_locations:
        return model
    targets = [initial_locations] if isinstance(initial_locations, str) else list(initial_locations)
    parsed = [parse_startup_location(item) for item in targets if item and item.strip()]
    if not parsed:
        return model
    if model.active_tab is not None:
        model.active_tab.navigate(parsed[0])
    for loc in parsed[1:]:
        model.new_tab(loc, activate=False)
    return model


def run_files_window(initial_locations: list[str] | str | None = None) -> int:
    """Launch the standalone Kali UX Files GTK3 window."""
    Gdk, GLib, Gtk, Pango = _load_files_gtk3()
    if initial_locations:
        model = build_initial_window_model(initial_locations)
        saved_session = load_files_session_raw()
        if "show_recent_on_home" in saved_session:
            model.show_recent_on_home = bool(saved_session["show_recent_on_home"])
    else:
        model = load_files_session()
    try:
        from kali_ux.core.config import load_config

        cfg = load_config()
        files_cfg = cfg.get("features", {}).get("files", {})
        if isinstance(files_cfg, dict) and "show_recent_on_home" in files_cfg:
            model.show_recent_on_home = bool(files_cfg["show_recent_on_home"])
    except Exception:
        pass
    shell = FilesWindowShell(model=model, gtk_stack=(Gdk, GLib, Gtk, Pango))
    window = shell.build_window()
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    if not model.address_bar.error_message and not shell.controller.transient_error:
        shell._error_banner.hide()
    if shell.controller.active_progress is None:
        shell._progress_box.hide()
    if not model.preview_pane_visible:
        shell._details_scroll.hide()
    GLib.idle_add(shell.finish_geometry_restore)
    GLib.idle_add(lambda: (shell.controller.refresh_active_tab(), False)[1])
    Gtk.main()
    return 0
