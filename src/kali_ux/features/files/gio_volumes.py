"""GIO volume discovery, safe ejection, and Home/recent-files data provider."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from kali_ux.features.files.gio_directory import _load_gio
from kali_ux.features.files.home import (
    HomeDataProvider,
    HomeSnapshot,
    PinnedLocation,
    RecentItem,
    VolumeInfo,
    load_gtk_bookmarks,
)
from kali_ux.features.files.model import Location


def parse_recently_used_xbel(
    xbel_path: Path | None = None,
    *,
    limit: int = 12,
) -> tuple[list[RecentItem], bool]:
    """Read GTK/GIO recent files from recently-used.xbel without custom tracking.

    Returns ``(items, recent_available)``. Degrades cleanly when the file is
    absent, empty, or unreadable.
    """
    path = xbel_path or Path(
        os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    ) / "recently-used.xbel"
    if not path.exists():
        return [], False

    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except (OSError, ET.ParseError):
        return [], False

    entries: list[RecentItem] = []
    for elem in root.findall("bookmark"):
        href = elem.attrib.get("href", "").strip()
        if not href:
            continue
        parsed = urlparse(href)
        if parsed.scheme == "file":
            local_path = Path(unquote(parsed.path))
            if not local_path.exists():
                continue
            name = local_path.name or str(local_path)
        else:
            name = unquote(parsed.path.rstrip("/").rsplit("/", 1)[-1]) or href

        modified_raw = elem.attrib.get("modified") or elem.attrib.get("visited")
        modified_ts: float | None = None
        if modified_raw:
            try:
                modified_ts = datetime.fromisoformat(modified_raw.replace("Z", "+00:00")).timestamp()
            except ValueError:
                modified_ts = None

        mime = "application/octet-stream"
        for info in elem.iter():
            if info.tag.endswith("mime-type") and "type" in info.attrib:
                mime = info.attrib["type"]
                break

        entries.append(
            RecentItem(
                name=name,
                uri=href,
                mime_type=mime,
                modified_ts=modified_ts,
            )
        )

    entries.sort(key=lambda item: item.modified_ts or 0.0, reverse=True)
    return entries[:limit], True


def discover_gio_volumes() -> list[VolumeInfo]:
    """Discover mounted volumes via GIO VolumeMonitor, always including File System (/)."""
    volumes: list[VolumeInfo] = [
        VolumeInfo(
            name="File System (/)",
            uri=Location.from_path("/").uri,
            is_mounted=True,
            can_eject=False,
            icon_name="drive-harddisk",
        )
    ]
    seen_uris = {volumes[0].uri}
    try:
        Gio, _ = _load_gio()
        monitor = Gio.VolumeMonitor.get()
        for mount in monitor.get_mounts():
            root = mount.get_root()
            uri = root.get_uri() if root is not None else None
            if not uri or uri in seen_uris:
                continue
            seen_uris.add(uri)
            volumes.append(
                VolumeInfo(
                    name=mount.get_name() or uri,
                    uri=uri,
                    is_mounted=True,
                    can_eject=bool(mount.can_eject() or mount.can_unmount()),
                    icon_name="drive-removable-media",
                )
            )
    except Exception:
        pass
    return volumes


class GioHomeDataProvider(HomeDataProvider):
    """Real HomeDataProvider combining XDG pinned places, GTK bookmarks, recent files, and GIO mounts."""

    def __init__(
        self,
        *,
        pinned: list[PinnedLocation],
        xbel_path: Path | None = None,
        bookmarks_path: Path | None = None,
    ) -> None:
        self._pinned = list(pinned)
        self._xbel_path = xbel_path
        self._bookmarks_path = bookmarks_path

    def load_snapshot(self) -> HomeSnapshot:
        recent_items, recent_available = parse_recently_used_xbel(self._xbel_path)
        volumes = discover_gio_volumes()
        merged_pinned: list[PinnedLocation] = list(self._pinned)
        seen = {p.uri for p in merged_pinned}
        for bm in load_gtk_bookmarks(self._bookmarks_path):
            if bm.uri not in seen:
                seen.add(bm.uri)
                merged_pinned.append(bm)
        return HomeSnapshot(
            pinned=tuple(merged_pinned),
            recent_files=tuple(recent_items),
            volumes=tuple(volumes),
            recent_available=recent_available,
        )


def eject_volume_async(
    uri: str,
    *,
    on_complete: Callable[[bool, str | None], None],
) -> None:
    """Safely eject or unmount a mounted GIO volume asynchronously."""
    try:
        Gio, GLib = _load_gio()
        monitor = Gio.VolumeMonitor.get()
        target_mount = None
        for mount in monitor.get_mounts():
            root = mount.get_root()
            if root is not None and root.get_uri() == uri:
                target_mount = mount
                break
        if target_mount is None:
            on_complete(False, "Volume is no longer mounted.")
            return

        if target_mount.can_eject():
            def _on_ejected(mount, res) -> None:
                try:
                    mount.eject_with_operation_finish(res)
                    on_complete(True, None)
                except GLib.Error as exc:
                    on_complete(False, exc.message or "Could not eject volume.")

            target_mount.eject_with_operation(Gio.MountUnmountFlags.NONE, None, None, _on_ejected)
        elif target_mount.can_unmount():
            def _on_unmounted(mount, res) -> None:
                try:
                    mount.unmount_with_operation_finish(res)
                    on_complete(True, None)
                except GLib.Error as exc:
                    on_complete(False, exc.message or "Could not unmount volume.")

            target_mount.unmount_with_operation(
                Gio.MountUnmountFlags.NONE, None, None, _on_unmounted
            )
        else:
            on_complete(False, "This volume cannot be ejected.")
    except Exception as exc:
        on_complete(False, str(exc) or "Could not eject volume.")
