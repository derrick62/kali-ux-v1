"""Home landing view models (pinned locations, XDG dirs, GTK/GIO recent files, volumes)."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlparse

from kali_ux.features.files.model import Location


@dataclass(frozen=True)
class PinnedLocation:
    """User-pinned shortcut shown on Home and in the sidebar."""

    label: str
    uri: str
    icon_name: str = "folder"
    is_xdg_default: bool = False


@dataclass(frozen=True)
class RecentItem:
    """Recent file sourced strictly from GTK/GIO recent-file data."""

    name: str
    uri: str
    mime_type: str = "application/octet-stream"
    modified_ts: float | None = None


@dataclass(frozen=True)
class VolumeInfo:
    """Mounted or mountable volume discovered via GIO VolumeMonitor."""

    name: str
    uri: str | None
    is_mounted: bool = True
    can_eject: bool = False
    icon_name: str = "drive-harddisk"


@dataclass(frozen=True)
class HomeSnapshot:
    """Immutable snapshot rendered by the virtual Home landing view."""

    pinned: tuple[PinnedLocation, ...] = ()
    recent_files: tuple[RecentItem, ...] = ()
    volumes: tuple[VolumeInfo, ...] = ()
    recent_available: bool = True


class HomeDataProvider(Protocol):
    """Abstract provider for Home landing data."""

    def load_snapshot(self) -> HomeSnapshot: ...


@dataclass
class FakeHomeDataProvider:
    """Deterministic Home provider for tests (including empty/unavailable recent data)."""

    pinned: list[PinnedLocation] = field(default_factory=list)
    recent_files: list[RecentItem] = field(default_factory=list)
    volumes: list[VolumeInfo] = field(default_factory=list)
    recent_available: bool = True

    def load_snapshot(self) -> HomeSnapshot:
        return HomeSnapshot(
            pinned=tuple(self.pinned),
            recent_files=tuple(self.recent_files) if self.recent_available else (),
            volumes=tuple(self.volumes),
            recent_available=self.recent_available,
        )


def gtk_bookmarks_path() -> Path:
    """Return the standard XDG GTK3 bookmarks file shared with Thunar and file dialogs."""
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    return config_home / "gtk-3.0" / "bookmarks"


def load_gtk_bookmarks(path: Path | None = None) -> list[PinnedLocation]:
    """Parse ~/.config/gtk-3.0/bookmarks into PinnedLocation entries."""
    bm_path = path or gtk_bookmarks_path()
    if not bm_path.is_file():
        return []
    result: list[PinnedLocation] = []
    seen: set[str] = set()
    try:
        lines = bm_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        parts = stripped.split(" ", 1)
        uri = parts[0].strip()
        if not uri or uri in seen:
            continue
        seen.add(uri)
        if len(parts) == 2 and parts[1].strip():
            label = parts[1].strip()
        else:
            parsed = urlparse(uri)
            name = unquote(parsed.path.rstrip("/")).rsplit("/", 1)[-1]
            label = name or uri
        result.append(
            PinnedLocation(
                label=label,
                uri=uri,
                icon_name="folder",
                is_xdg_default=False,
            )
        )
    return result


def save_gtk_bookmarks(bookmarks: list[PinnedLocation], path: Path | None = None) -> None:
    """Persist user-pinned locations in standard GTK3 bookmarks format."""
    bm_path = path or gtk_bookmarks_path()
    bm_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    seen: set[str] = set()
    for bm in bookmarks:
        if bm.is_xdg_default or bm.uri in seen:
            continue
        seen.add(bm.uri)
        lines.append(f"{bm.uri} {bm.label}" if bm.label else bm.uri)
    bm_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def pin_location(
    bookmarks: list[PinnedLocation],
    location: Location,
    *,
    label: str | None = None,
) -> list[PinnedLocation]:
    """Add location to bookmarks if not already present."""
    if any(b.uri == location.uri for b in bookmarks):
        return list(bookmarks)
    return [
        *bookmarks,
        PinnedLocation(
            label=label or location.label,
            uri=location.uri,
            icon_name="folder",
            is_xdg_default=False,
        ),
    ]


def unpin_location(bookmarks: list[PinnedLocation], uri: str) -> list[PinnedLocation]:
    """Remove a user-pinned location by URI."""
    return [b for b in bookmarks if b.uri != uri]


def reorder_pinned(
    bookmarks: list[PinnedLocation],
    from_index: int,
    to_index: int,
) -> list[PinnedLocation]:
    """Reorder pinned locations safely."""
    items = list(bookmarks)
    if not (0 <= from_index < len(items)) or not (0 <= to_index < len(items)):
        return items
    moved = items.pop(from_index)
    items.insert(to_index, moved)
    return items
