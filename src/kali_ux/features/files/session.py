"""Session persistence, startup helpers, default places, and formatting for Kali UX Files."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from kali_ux.features.files.gio_backend import GioHomeDataProvider
from kali_ux.features.files.home import HomeDataProvider, PinnedLocation
from kali_ux.features.files.model import FileItem, FilesWindowModel, IconZoom, Location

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
                stat_res = entry.stat(follow_symlinks=True)
                size = 0 if is_dir else stat_res.st_size
                mtime = stat_res.st_mtime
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
