"""Home landing view models (pinned locations, XDG dirs, GTK/GIO recent files, volumes)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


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
