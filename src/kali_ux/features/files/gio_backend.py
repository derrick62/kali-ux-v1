"""Asynchronous GIO/GVfs backend for Kali UX Files (Phase 5).

All directory enumeration runs asynchronously via GIO so the GTK3 main loop
stays responsive. File contents are never read merely to list a directory.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from kali_ux.features.files.home import (
    HomeDataProvider,
    HomeSnapshot,
    PinnedLocation,
    RecentItem,
    VolumeInfo,
    load_gtk_bookmarks,
)
from kali_ux.features.files.model import FileItem, Location, TabLoadState
from kali_ux.features.files.operations import (
    ConflictPolicy,
    OperationProgress,
    OperationResult,
    OperationStatus,
    unique_copy_name,
)

ENUMERATE_ATTRIBUTES = ",".join(
    (
        "standard::name",
        "standard::type",
        "standard::size",
        "standard::content-type",
        "standard::is-hidden",
        "standard::is-symlink",
        "standard::symlink-target",
        "access::can-write",
        "access::can-execute",
        "time::modified",
    )
)
ENUMERATE_CHUNK_SIZE = 100


def _load_gio():
    """Import GLib and Gio explicitly via PyGObject."""
    try:
        from gi.repository import Gio, GLib
    except ImportError as exc:
        raise RuntimeError(
            "Kali UX Files needs PyGObject/GIO (python3-gi) for filesystem access."
        ) from exc
    return Gio, GLib


@dataclass(frozen=True)
class DirectoryLoadResult:
    """Outcome of an asynchronous GIO directory enumeration."""

    uri: str
    state: TabLoadState
    items: tuple[FileItem, ...] = ()
    error_message: str | None = None
    cancelled: bool = False


@dataclass(frozen=True)
class OpenFileResult:
    """Outcome of opening a file with the desktop default application."""

    uri: str
    ok: bool
    error_message: str | None = None


def classify_gio_error(err: Exception, Gio=None) -> tuple[TabLoadState, str]:
    """Map a GLib/GIO or OS error to a semantic TabLoadState and user message."""
    if Gio is None:
        try:
            Gio, _ = _load_gio()
        except RuntimeError:
            Gio = None

    code = getattr(err, "code", None)
    message = getattr(err, "message", None) or str(err) or "Unable to open location."

    if Gio is not None and code is not None:
        if code == int(Gio.IOErrorEnum.CANCELLED):
            return TabLoadState.IDLE, ""
        if code == int(Gio.IOErrorEnum.PERMISSION_DENIED):
            return TabLoadState.INACCESSIBLE, message
        if code == int(Gio.IOErrorEnum.NOT_FOUND):
            return TabLoadState.DISAPPEARED, message
        if code == int(Gio.IOErrorEnum.NOT_DIRECTORY):
            return TabLoadState.ERROR, message

    if isinstance(err, PermissionError):
        return TabLoadState.INACCESSIBLE, message
    if isinstance(err, FileNotFoundError):
        return TabLoadState.DISAPPEARED, message
    return TabLoadState.ERROR, message


def describe_mime_type(mime_type: str, *, is_dir: bool = False) -> str:
    """Return a concise, human-friendly type label using GIO when available."""
    if is_dir:
        return "Folder"
    try:
        Gio, _ = _load_gio()
        desc = Gio.content_type_get_description(mime_type)
        if desc:
            return str(desc)
    except Exception:
        pass
    if "/" in mime_type:
        return mime_type.split("/", 1)[1].upper()
    return "File"


def resolve_mime_gicon(mime_type: str, *, is_dir: bool = False):
    """Return a GIO themed icon for a MIME type (e.g. PDF, Python, PNG, Folder)."""
    Gio, _ = _load_gio()
    if is_dir:
        return Gio.ThemedIcon.new_with_default_fallbacks("folder")
    try:
        gicon = Gio.content_type_get_icon(mime_type)
        if gicon is not None:
            return gicon
    except Exception:
        pass
    return Gio.ThemedIcon.new_with_default_fallbacks("text-x-generic")


def enumerate_directory_async(
    uri: str,
    *,
    show_hidden: bool = False,
    cancellable=None,
    on_complete: Callable[[DirectoryLoadResult], None],
):
    """Enumerate a GIO directory asynchronously without blocking the UI thread.

    Returns the ``Gio.Cancellable`` controlling this operation.
    """
    Gio, GLib = _load_gio()
    cancel = cancellable or Gio.Cancellable()
    gfile = Gio.File.new_for_uri(uri)
    collected: list[FileItem] = []

    def _finish_error(exc: Exception) -> None:
        code = getattr(exc, "code", None)
        if code == int(Gio.IOErrorEnum.CANCELLED) or cancel.is_cancelled():
            on_complete(
                DirectoryLoadResult(
                    uri=uri,
                    state=TabLoadState.IDLE,
                    cancelled=True,
                )
            )
            return
        state, msg = classify_gio_error(exc, Gio=Gio)
        on_complete(DirectoryLoadResult(uri=uri, state=state, error_message=msg))

    def _on_next_files(enumerator, res) -> None:
        try:
            infos = enumerator.next_files_finish(res)
        except GLib.Error as exc:
            _finish_error(exc)
            return

        if cancel.is_cancelled():
            on_complete(DirectoryLoadResult(uri=uri, state=TabLoadState.IDLE, cancelled=True))
            return

        if not infos:
            try:
                enumerator.close_async(GLib.PRIORITY_DEFAULT, None, None, None)
            except Exception:
                pass
            collected.sort(key=lambda item: (not item.is_dir, item.name.lower()))
            state = TabLoadState.EMPTY if not collected else TabLoadState.READY
            on_complete(DirectoryLoadResult(uri=uri, state=state, items=tuple(collected)))
            return

        for info in infos:
            name = info.get_name()
            if not name:
                continue
            is_hidden = bool(info.get_is_hidden() or name.startswith("."))
            if is_hidden and not show_hidden:
                continue
            file_type = info.get_file_type()
            is_dir = file_type == Gio.FileType.DIRECTORY
            is_symlink = bool(info.get_is_symlink())
            symlink_target = info.get_symlink_target() or None
            is_broken_symlink = False
            if is_symlink and file_type == Gio.FileType.UNKNOWN:
                is_broken_symlink = True
            can_write = (
                bool(info.get_attribute_boolean("access::can-write"))
                if info.has_attribute("access::can-write")
                else True
            )
            can_exec = (
                bool(info.get_attribute_boolean("access::can-execute"))
                if (not is_dir and info.has_attribute("access::can-execute"))
                else False
            )
            size = 0 if is_dir else max(0, int(info.get_size()))
            mime = info.get_content_type() or (
                "inode/directory" if is_dir else "application/octet-stream"
            )
            mtime_val = info.get_attribute_uint64("time::modified")
            modified_ts = float(mtime_val) if mtime_val else None
            child = gfile.get_child(name)
            collected.append(
                FileItem(
                    uri=child.get_uri(),
                    name=name,
                    is_dir=is_dir,
                    size=size,
                    modified_ts=modified_ts,
                    mime_type=mime,
                    is_hidden=is_hidden,
                    is_symlink=is_symlink,
                    is_broken_symlink=is_broken_symlink,
                    is_writable=can_write,
                    is_executable=can_exec,
                    symlink_target=symlink_target,
                )
            )

        enumerator.next_files_async(
            ENUMERATE_CHUNK_SIZE,
            GLib.PRIORITY_DEFAULT,
            cancel,
            _on_next_files,
        )

    def _on_enumerated(source_file, res) -> None:
        try:
            enumerator = source_file.enumerate_children_finish(res)
        except GLib.Error as exc:
            _finish_error(exc)
            return

        if cancel.is_cancelled():
            on_complete(DirectoryLoadResult(uri=uri, state=TabLoadState.IDLE, cancelled=True))
            return

        enumerator.next_files_async(
            ENUMERATE_CHUNK_SIZE,
            GLib.PRIORITY_DEFAULT,
            cancel,
            _on_next_files,
        )

    gfile.enumerate_children_async(
        ENUMERATE_ATTRIBUTES,
        Gio.FileQueryInfoFlags.NONE,
        GLib.PRIORITY_DEFAULT,
        cancel,
        _on_enumerated,
    )
    return cancel


def open_file_uri(uri: str) -> OpenFileResult:
    """Open a file URI using the desktop's configured default application via GIO."""
    try:
        Gio, _GLib = _load_gio()
        launched = Gio.AppInfo.launch_default_for_uri(uri, None)
        if not launched:
            return OpenFileResult(
                uri=uri,
                ok=False,
                error_message="Desktop default application could not be launched.",
            )
        return OpenFileResult(uri=uri, ok=True)
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc) or "No default application available."
        return OpenFileResult(uri=uri, ok=False, error_message=msg)


def open_files_uris(items: Sequence[tuple[str, str]]) -> list[OpenFileResult]:
    """Open multiple ``(uri, mime_type)`` files, grouping URIs by their default application.

    Grouping by default ``Gio.AppInfo`` and invoking ``launch_uris(batch, None)``
    matches Thunar's behavior so media players (VLC, Parole, Audacious, mpv, etc.)
    receive all selected songs together as one playlist instead of replacing each other.
    """
    entries = [(uri, mime) for uri, mime in items if uri]
    if not entries:
        return []
    if len(entries) == 1:
        return [open_file_uri(entries[0][0])]

    try:
        Gio, _GLib = _load_gio()
    except Exception:
        return [open_file_uri(uri) for uri, _mime in entries]

    grouped: dict[str, tuple[object, list[str]]] = {}
    group_order: list[str] = []
    fallback_uris: list[str] = []

    for uri, mime in entries:
        eff_mime = mime
        if not eff_mime:
            try:
                guessed, _uncertain = Gio.content_type_guess(uri, None)
                eff_mime = str(guessed or "")
            except Exception:
                eff_mime = ""
        app = None
        if eff_mime:
            try:
                app = Gio.AppInfo.get_default_for_type(eff_mime, False)
            except Exception:
                app = None
        app_id = app.get_id() if app is not None else None
        if app is not None and app_id:
            if app_id not in grouped:
                grouped[app_id] = (app, [])
                group_order.append(app_id)
            grouped[app_id][1].append(uri)
        else:
            fallback_uris.append(uri)

    results_by_uri: dict[str, OpenFileResult] = {}
    for app_id in group_order:
        app, batch = grouped[app_id]
        try:
            launched = app.launch_uris(batch, None)
            if launched:
                for uri in batch:
                    results_by_uri[uri] = OpenFileResult(uri=uri, ok=True)
                continue
        except Exception:
            pass
        for uri in batch:
            results_by_uri[uri] = open_file_uri(uri)

    for uri in fallback_uris:
        results_by_uri[uri] = open_file_uri(uri)

    return [results_by_uri[uri] for uri, _mime in entries]


@dataclass(frozen=True)
class AppChoice:
    """Installed desktop application entry with its real GIO icon."""

    desktop_id: str
    display_name: str
    gicon: object | None = None


def _load_desktop_app_info(desktop_id: str):
    """Load a DesktopAppInfo using GioUnix when available, returning None if missing."""
    try:
        from gi.repository import GioUnix

        return GioUnix.DesktopAppInfo.new(desktop_id)
    except TypeError:
        return None
    except Exception:
        try:
            Gio, _ = _load_gio()
            return Gio.DesktopAppInfo.new(desktop_id)
        except TypeError:
            return None


def get_app_gicon(desktop_id: str | None):
    """Return the real Gio.Icon for a desktop ID, or None if unavailable."""
    if not desktop_id:
        return None
    try:
        info = _load_desktop_app_info(desktop_id)
        return info.get_icon() if info is not None else None
    except Exception:
        return None


def list_apps_for_mime(mime_type: str, *, limit: int = 10) -> list[AppChoice]:
    """Return installed desktop applications with their real GIO icons for a MIME type."""
    if not mime_type:
        return []
    try:
        Gio, _ = _load_gio()
        apps = Gio.AppInfo.get_all_for_type(mime_type)
    except Exception:
        return []
    seen: set[str] = set()
    result: list[AppChoice] = []
    for app in apps:
        app_id = app.get_id()
        if not app_id or app_id in seen or app_id in ("kali-ux-files.desktop", "kali-ux.desktop"):
            continue
        seen.add(app_id)
        name = app.get_display_name() or app.get_name() or app_id
        gicon = app.get_icon()
        result.append(AppChoice(desktop_id=str(app_id), display_name=str(name), gicon=gicon))
        if len(result) >= limit:
            break
    return result


def list_all_desktop_apps() -> list[AppChoice]:
    """Return all user-visible installed desktop applications sorted by name."""
    try:
        Gio, _ = _load_gio()
        apps = Gio.AppInfo.get_all()
    except Exception:
        return []
    seen: set[str] = set()
    result: list[AppChoice] = []
    for app in apps:
        if not app.should_show():
            continue
        app_id = app.get_id()
        if not app_id or app_id in seen or app_id in ("kali-ux-files.desktop", "kali-ux.desktop"):
            continue
        seen.add(app_id)
        name = app.get_display_name() or app.get_name() or app_id
        result.append(AppChoice(desktop_id=str(app_id), display_name=str(name), gicon=app.get_icon()))
    result.sort(key=lambda a: a.display_name.lower())
    return result


def get_default_app_for_mime(mime_type: str) -> AppChoice | None:
    """Return the currently configured default desktop application for a MIME type."""
    if not mime_type:
        return None
    try:
        Gio, _ = _load_gio()
        app = Gio.AppInfo.get_default_for_type(mime_type, False)
        if app is None:
            return None
        app_id = app.get_id()
        if not app_id:
            return None
        name = app.get_display_name() or app.get_name() or app_id
        return AppChoice(desktop_id=str(app_id), display_name=str(name), gicon=app.get_icon())
    except Exception:
        return None


def set_default_app_for_mime(mime_type: str, desktop_id: str) -> tuple[bool, str]:
    """Set desktop_id as the user's XDG default application for mime_type via GIO."""
    if not mime_type or not desktop_id:
        return False, "MIME type and application ID are required."
    try:
        app_info = _load_desktop_app_info(desktop_id)
        if app_info is None:
            return False, f"Application '{desktop_id}' is not installed."
        ok = bool(app_info.set_as_default_for_type(mime_type))
        if not ok:
            return False, f"Could not set {app_info.get_display_name() or desktop_id} as default."
        name = app_info.get_display_name() or desktop_id
        return True, f"Set {name} as default for {describe_mime_type(mime_type)}."
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc) or "Could not update default application."
        return False, msg


def open_files_with_app(uris: Sequence[str], desktop_id: str) -> OpenFileResult:
    """Launch one or more file URIs together with a specific installed desktop application."""
    uri_list = [u for u in uris if u]
    first_uri = uri_list[0] if uri_list else ""
    if not uri_list:
        return OpenFileResult(uri="", ok=False, error_message="No files selected.")
    try:
        app_info = _load_desktop_app_info(desktop_id)
        if app_info is None:
            return OpenFileResult(
                uri=first_uri,
                ok=False,
                error_message=f"Application '{desktop_id}' is not installed.",
            )
        launched = app_info.launch_uris(uri_list, None)
        if not launched:
            return OpenFileResult(
                uri=first_uri,
                ok=False,
                error_message=f"Could not launch {app_info.get_display_name() or desktop_id}.",
            )
        return OpenFileResult(uri=first_uri, ok=True)
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc) or "Could not launch application."
        return OpenFileResult(uri=first_uri, ok=False, error_message=msg)


def open_file_with_app(uri: str, desktop_id: str) -> OpenFileResult:
    """Launch a file URI with a specific installed desktop application."""
    return open_files_with_app([uri], desktop_id)


def watch_directory(
    uri: str,
    *,
    on_changed: Callable[[], None],
    on_deleted: Callable[[], None],
):
    """Attach a Gio.FileMonitor to watch a directory for external changes or removal.

    Returns the monitor object (caller must call ``monitor.cancel()`` when done),
    or None if monitoring is unavailable for this location.
    """
    try:
        Gio, _ = _load_gio()
        gfile = Gio.File.new_for_uri(uri)
        monitor = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
    except Exception:
        return None

    def _handle(_monitor, file_obj, _other_file, event_type) -> None:
        if event_type in (
            Gio.FileMonitorEvent.DELETED,
            Gio.FileMonitorEvent.UNMOUNTED,
        ):
            if file_obj is not None and file_obj.get_uri() == uri:
                on_deleted()
                return
        if event_type in (
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.DELETED,
            Gio.FileMonitorEvent.MOVED_IN,
            Gio.FileMonitorEvent.MOVED_OUT,
            Gio.FileMonitorEvent.RENAMED,
            Gio.FileMonitorEvent.ATTRIBUTE_CHANGED,
        ):
            on_changed()

    monitor.connect("changed", _handle)
    return monitor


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


def _validate_entry_name(name: str) -> str | None:
    cleaned = name.strip()
    if not cleaned or "/" in cleaned or cleaned in (".", ".."):
        return None
    return cleaned


def _is_same_or_descendant(src_file, dst_dir) -> bool:
    """Return True if dst_dir is src_file itself or inside src_file."""
    if src_file.equal(dst_dir):
        return True
    return bool(dst_dir.has_prefix(src_file))


def _delete_tree_gio(gfile, cancellable, Gio) -> None:
    """Recursively remove a destination directory when ConflictPolicy.REPLACE is explicitly chosen."""
    ftype = gfile.query_file_type(Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, cancellable)
    if ftype == Gio.FileType.DIRECTORY:
        enumerator = gfile.enumerate_children(
            "standard::name",
            Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
            cancellable,
        )
        try:
            while True:
                info = enumerator.next_file(cancellable)
                if info is None:
                    break
                child = gfile.get_child(info.get_name())
                _delete_tree_gio(child, cancellable, Gio)
        finally:
            enumerator.close(cancellable)
    gfile.delete(cancellable)


def _copy_recursive_gio(
    src_file,
    dst_file,
    *,
    cancellable,
    Gio,
    overwrite: bool,
    on_bytes: Callable[[int, int], None] | None = None,
) -> None:
    """Copy a file, symlink, or directory tree via GIO with cancellation and progress."""
    ftype = src_file.query_file_type(Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, cancellable)
    if ftype == Gio.FileType.DIRECTORY:
        if overwrite and dst_file.query_exists(cancellable):
            _delete_tree_gio(dst_file, cancellable, Gio)
        dst_file.make_directory(cancellable)
        enumerator = src_file.enumerate_children(
            "standard::name",
            Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
            cancellable,
        )
        try:
            while True:
                info = enumerator.next_file(cancellable)
                if info is None:
                    break
                name = info.get_name()
                _copy_recursive_gio(
                    src_file.get_child(name),
                    dst_file.get_child(name),
                    cancellable=cancellable,
                    Gio=Gio,
                    overwrite=overwrite,
                    on_bytes=on_bytes,
                )
        finally:
            enumerator.close(cancellable)
        return

    flags = Gio.FileCopyFlags.NOFOLLOW_SYMLINKS
    if overwrite:
        flags |= Gio.FileCopyFlags.OVERWRITE

    def _progress_cb(current_bytes: int, total_bytes: int, _data=None) -> None:
        if on_bytes is not None:
            on_bytes(current_bytes, total_bytes)

    src_file.copy(dst_file, flags, cancellable, _progress_cb if on_bytes else None, None)


class GioFileOperationsBackend:
    """Real GIO-backed file operations backend (Phase 6).

    Never elevates privileges and always uses freedesktop Trash rather than
    silently falling back to permanent deletion.
    """

    def list_directory(self, uri: str) -> list[FileItem]:
        Gio, _ = _load_gio()
        gfile = Gio.File.new_for_uri(uri)
        enumerator = gfile.enumerate_children(
            ENUMERATE_ATTRIBUTES,
            Gio.FileQueryInfoFlags.NONE,
            None,
        )
        items: list[FileItem] = []
        try:
            while True:
                info = enumerator.next_file(None)
                if info is None:
                    break
                name = info.get_name()
                if not name:
                    continue
                is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
                size = 0 if is_dir else max(0, int(info.get_size()))
                mime = info.get_content_type() or (
                    "inode/directory" if is_dir else "application/octet-stream"
                )
                mtime = info.get_attribute_uint64("time::modified")
                items.append(
                    FileItem(
                        uri=gfile.get_child(name).get_uri(),
                        name=name,
                        is_dir=is_dir,
                        size=size,
                        modified_ts=float(mtime) if mtime else None,
                        mime_type=mime,
                        is_hidden=bool(info.get_is_hidden() or name.startswith(".")),
                        is_symlink=bool(info.get_is_symlink()),
                    )
                )
        finally:
            enumerator.close(None)
        items.sort(key=lambda item: (not item.is_dir, item.name.lower()))
        return items

    def create_folder(self, parent_uri: str, name: str, *, cancellable=None) -> OperationResult:
        cleaned = _validate_entry_name(name)
        if cleaned is None:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Folder name is invalid.",
            )
        Gio, GLib = _load_gio()
        parent = Gio.File.new_for_uri(parent_uri)
        target = parent.get_child(cleaned)
        try:
            target.make_directory(cancellable)
        except GLib.Error as exc:
            if exc.code == int(Gio.IOErrorEnum.EXISTS):
                return OperationResult(
                    status=OperationStatus.CONFLICT,
                    conflict_uris=(target.get_uri(),),
                    error_message=f"'{cleaned}' already exists.",
                )
            if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                return OperationResult(status=OperationStatus.CANCELLED)
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Could not create folder.",
            )
        return OperationResult(
            status=OperationStatus.COMPLETED,
            affected_uris=(target.get_uri(),),
        )

    def create_symlink(
        self,
        target_uri: str,
        dest_dir_uri: str,
        *,
        link_name: str | None = None,
        cancellable=None,
    ) -> OperationResult:
        """Create a symbolic link inside dest_dir_uri pointing to target_uri."""
        target_path = Location.from_uri(target_uri).posix_path
        dest_path = Location.from_uri(dest_dir_uri).posix_path
        if not target_path or not dest_path:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Symbolic links require local filesystem paths.",
            )
        Gio, GLib = _load_gio()
        dst_dir = Gio.File.new_for_uri(dest_dir_uri)
        existing = self._existing_names(dst_dir, cancellable, Gio)
        base = link_name or f"Link to {Path(target_path).name}"
        if base in existing:
            base = unique_copy_name(base, existing, is_dir=True)
        link_file = dst_dir.get_child(base)
        try:
            link_file.make_symbolic_link(target_path, cancellable)
        except GLib.Error as exc:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Could not create symbolic link.",
            )
        return OperationResult(
            status=OperationStatus.COMPLETED,
            affected_uris=(link_file.get_uri(),),
        )

    def create_file(self, parent_uri: str, name: str, *, cancellable=None) -> OperationResult:
        """Create a new empty file in parent_uri without overwriting existing entries."""
        cleaned = _validate_entry_name(name)
        if cleaned is None:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="File name is invalid.",
            )
        Gio, GLib = _load_gio()
        parent = Gio.File.new_for_uri(parent_uri)
        target = parent.get_child(cleaned)
        try:
            stream = target.create(Gio.FileCreateFlags.NONE, cancellable)
            stream.close(cancellable)
        except GLib.Error as exc:
            if exc.code == int(Gio.IOErrorEnum.EXISTS):
                return OperationResult(
                    status=OperationStatus.CONFLICT,
                    conflict_uris=(target.get_uri(),),
                    error_message=f"'{cleaned}' already exists.",
                )
            if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                return OperationResult(status=OperationStatus.CANCELLED)
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Could not create file.",
            )
        return OperationResult(
            status=OperationStatus.COMPLETED,
            affected_uris=(target.get_uri(),),
        )

    def create_symlink(
        self,
        target_uri: str,
        dest_dir_uri: str,
        *,
        link_name: str | None = None,
        cancellable=None,
    ) -> OperationResult:
        """Create a symbolic link inside dest_dir_uri pointing to target_uri."""
        target_path = Location.from_uri(target_uri).posix_path
        dest_path = Location.from_uri(dest_dir_uri).posix_path
        if not target_path or not dest_path:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Symbolic links require local filesystem paths.",
            )
        Gio, GLib = _load_gio()
        dst_dir = Gio.File.new_for_uri(dest_dir_uri)
        existing = self._existing_names(dst_dir, cancellable, Gio)
        base = link_name or f"Link to {Path(target_path).name}"
        if base in existing:
            base = unique_copy_name(base, existing, is_dir=True)
        link_file = dst_dir.get_child(base)
        try:
            link_file.make_symbolic_link(target_path, cancellable)
        except GLib.Error as exc:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Could not create symbolic link.",
            )
        return OperationResult(
            status=OperationStatus.COMPLETED,
            affected_uris=(link_file.get_uri(),),
        )

    def rename(self, uri: str, new_name: str, *, cancellable=None) -> OperationResult:
        cleaned = _validate_entry_name(new_name)
        if cleaned is None:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="New name is invalid.",
            )
        Gio, GLib = _load_gio()
        src = Gio.File.new_for_uri(uri)
        parent = src.get_parent()
        if parent is None:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Cannot rename a root location.",
            )
        target = parent.get_child(cleaned)
        if not src.equal(target) and target.query_exists(cancellable):
            return OperationResult(
                status=OperationStatus.CONFLICT,
                conflict_uris=(target.get_uri(),),
                error_message=f"'{cleaned}' already exists.",
            )
        try:
            renamed = src.set_display_name(cleaned, cancellable)
        except GLib.Error as exc:
            if exc.code == int(Gio.IOErrorEnum.EXISTS):
                return OperationResult(
                    status=OperationStatus.CONFLICT,
                    conflict_uris=(target.get_uri(),),
                    error_message=f"'{cleaned}' already exists.",
                )
            if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                return OperationResult(status=OperationStatus.CANCELLED)
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Could not rename item.",
            )
        return OperationResult(
            status=OperationStatus.COMPLETED,
            affected_uris=(renamed.get_uri(),),
        )

    def copy(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
        cancellable=None,
        on_progress: Callable[[OperationProgress], None] | None = None,
    ) -> OperationResult:
        return self._transfer(
            source_uris,
            dest_dir_uri,
            move=False,
            conflict=conflict,
            cancellable=cancellable,
            on_progress=on_progress,
        )

    def move(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
        cancellable=None,
        on_progress: Callable[[OperationProgress], None] | None = None,
    ) -> OperationResult:
        return self._transfer(
            source_uris,
            dest_dir_uri,
            move=True,
            conflict=conflict,
            cancellable=cancellable,
            on_progress=on_progress,
        )

    def move_to_trash(
        self,
        uris: list[str],
        *,
        cancellable=None,
        on_progress: Callable[[OperationProgress], None] | None = None,
    ) -> OperationResult:
        if not uris:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No items selected to move to Trash.",
            )
        Gio, GLib = _load_gio()
        affected: list[str] = []
        errors: list[str] = []
        total = len(uris)

        for idx, uri in enumerate(uris, start=1):
            if cancellable is not None and cancellable.is_cancelled():
                return OperationResult(
                    status=OperationStatus.CANCELLED,
                    affected_uris=tuple(affected),
                )
            gfile = Gio.File.new_for_uri(uri)
            name = gfile.get_basename() or uri
            if on_progress is not None:
                on_progress(
                    OperationProgress(
                        operation="trash",
                        current_index=idx,
                        total_items=total,
                        current_name=name,
                    )
                )
            try:
                gfile.trash(cancellable)
                affected.append(uri)
            except GLib.Error as exc:
                if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                    return OperationResult(
                        status=OperationStatus.CANCELLED,
                        affected_uris=tuple(affected),
                    )
                errors.append(f"{name}: {exc.message}")

        if errors and affected:
            return OperationResult(
                status=OperationStatus.PARTIAL,
                affected_uris=tuple(affected),
                error_message="; ".join(errors),
            )
        if errors:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="; ".join(errors),
            )
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def delete_permanently(
        self,
        uris: list[str],
        *,
        cancellable=None,
        on_progress: Callable[[OperationProgress], None] | None = None,
    ) -> OperationResult:
        """Permanently delete items (only called after explicit user confirmation)."""
        if not uris:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No items selected to delete.",
            )
        Gio, GLib = _load_gio()
        affected: list[str] = []
        errors: list[str] = []
        total = len(uris)

        for idx, uri in enumerate(uris, start=1):
            if cancellable is not None and cancellable.is_cancelled():
                return OperationResult(
                    status=OperationStatus.CANCELLED,
                    affected_uris=tuple(affected),
                )
            gfile = Gio.File.new_for_uri(uri)
            name = gfile.get_basename() or uri
            if on_progress is not None:
                on_progress(
                    OperationProgress(
                        operation="delete",
                        current_index=idx,
                        total_items=total,
                        current_name=name,
                    )
                )
            try:
                _delete_tree_gio(gfile, cancellable, Gio)
                affected.append(uri)
            except GLib.Error as exc:
                if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                    return OperationResult(
                        status=OperationStatus.CANCELLED,
                        affected_uris=tuple(affected),
                    )
                errors.append(f"{name}: {exc.message}")

        if errors and affected:
            return OperationResult(
                status=OperationStatus.PARTIAL,
                affected_uris=tuple(affected),
                error_message="; ".join(errors),
            )
        if errors:
            return OperationResult(status=OperationStatus.FAILED, error_message="; ".join(errors))
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def restore_from_trash(
        self,
        uris: list[str],
        *,
        cancellable=None,
    ) -> OperationResult:
        """Restore trashed items back to their recorded trash::orig-path parent."""
        if not uris:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No trashed items selected to restore.",
            )
        Gio, GLib = _load_gio()
        affected: list[str] = []
        errors: list[str] = []

        for uri in uris:
            if cancellable is not None and cancellable.is_cancelled():
                return OperationResult(
                    status=OperationStatus.CANCELLED,
                    affected_uris=tuple(affected),
                )
            gfile = Gio.File.new_for_uri(uri)
            try:
                info = gfile.query_info("trash::orig-path", Gio.FileQueryInfoFlags.NONE, cancellable)
                orig_path = info.get_attribute_byte_string("trash::orig-path")
                if not orig_path:
                    errors.append(f"{gfile.get_basename() or uri}: original path unknown")
                    continue
                target = Gio.File.new_for_path(orig_path)
                parent = target.get_parent()
                if parent is not None and not parent.query_exists(cancellable):
                    parent.make_directory_with_parents(cancellable)
                if target.query_exists(cancellable) and parent is not None:
                    existing = self._existing_names(parent, cancellable, Gio)
                    base = target.get_basename() or "restored"
                    target = parent.get_child(unique_copy_name(base, existing))
                gfile.move(target, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, cancellable, None, None)
                affected.append(target.get_uri())
            except GLib.Error as exc:
                if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                    return OperationResult(
                        status=OperationStatus.CANCELLED,
                        affected_uris=tuple(affected),
                    )
                errors.append(f"{gfile.get_basename() or uri}: {exc.message}")

        if errors and affected:
            return OperationResult(
                status=OperationStatus.PARTIAL,
                affected_uris=tuple(affected),
                error_message="; ".join(errors),
            )
        if errors:
            return OperationResult(status=OperationStatus.FAILED, error_message="; ".join(errors))
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def empty_trash(self, *, cancellable=None) -> OperationResult:
        """Permanently remove all items currently in trash:///."""
        Gio, GLib = _load_gio()
        trash_root = Gio.File.new_for_uri("trash:///")
        try:
            enumerator = trash_root.enumerate_children(
                "standard::name",
                Gio.FileQueryInfoFlags.NONE,
                cancellable,
            )
        except GLib.Error as exc:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Trash is unavailable.",
            )
        uris: list[str] = []
        try:
            while True:
                info = enumerator.next_file(cancellable)
                if info is None:
                    break
                name = info.get_name()
                if name:
                    uris.append(trash_root.get_child(name).get_uri())
        finally:
            enumerator.close(cancellable)
        if not uris:
            return OperationResult(status=OperationStatus.COMPLETED)
        return self.delete_permanently(uris, cancellable=cancellable)

    def _transfer(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        move: bool,
        conflict: ConflictPolicy,
        cancellable=None,
        on_progress: Callable[[OperationProgress], None] | None = None,
    ) -> OperationResult:
        if not source_uris:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No source items to transfer.",
            )
        Gio, GLib = _load_gio()
        dst_dir = Gio.File.new_for_uri(dest_dir_uri)
        if not dst_dir.query_exists(cancellable):
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Destination directory does not exist.",
            )

        op_label = "move" if move else "copy"
        affected: list[str] = []
        conflicts: list[str] = []
        errors: list[str] = []
        total = len(source_uris)

        for idx, src_uri in enumerate(source_uris, start=1):
            if cancellable is not None and cancellable.is_cancelled():
                return OperationResult(
                    status=OperationStatus.CANCELLED,
                    affected_uris=tuple(affected),
                )
            src = Gio.File.new_for_uri(src_uri)
            base_name = src.get_basename() or "item"
            if on_progress is not None:
                on_progress(
                    OperationProgress(
                        operation=op_label,
                        current_index=idx,
                        total_items=total,
                        current_name=base_name,
                    )
                )

            if _is_same_or_descendant(src, dst_dir):
                errors.append(f"Cannot {op_label} '{base_name}' into itself.")
                continue

            src_type = src.query_file_type(Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, cancellable)
            is_dir = src_type == Gio.FileType.DIRECTORY
            target = dst_dir.get_child(base_name)

            if target.query_exists(cancellable):
                if src.equal(target) and move:
                    # Moving an item onto itself is a safe no-op.
                    continue
                if conflict == ConflictPolicy.ASK:
                    conflicts.append(src_uri)
                    continue
                if conflict == ConflictPolicy.SKIP:
                    continue
                if conflict == ConflictPolicy.KEEP_BOTH:
                    existing = self._existing_names(dst_dir, cancellable, Gio)
                    new_name = unique_copy_name(base_name, existing, is_dir=is_dir)
                    target = dst_dir.get_child(new_name)

            overwrite = conflict == ConflictPolicy.REPLACE
            item_start = time.monotonic()
            last_emit = [0.0]

            def _bytes_cb(
                done: int,
                total_b: int,
                i=idx,
                n=base_name,
                t0=item_start,
                le=last_emit,
            ) -> None:
                if on_progress is None:
                    return
                now = time.monotonic()
                if done < total_b and (now - le[0]) < 0.05:
                    return
                le[0] = now
                elapsed = max(0.001, now - t0)
                speed = done / elapsed if done > 0 else 0.0
                eta = ((total_b - done) / speed) if (speed > 0 and total_b > done) else 0.0
                on_progress(
                    OperationProgress(
                        operation=op_label,
                        current_index=i,
                        total_items=total,
                        current_name=n,
                        bytes_done=done,
                        bytes_total=total_b,
                        bytes_per_second=speed,
                        eta_seconds=eta,
                    )
                )

            try:
                if move:
                    flags = Gio.FileCopyFlags.NOFOLLOW_SYMLINKS
                    if overwrite:
                        flags |= Gio.FileCopyFlags.OVERWRITE
                        if is_dir and target.query_exists(cancellable):
                            _delete_tree_gio(target, cancellable, Gio)
                    try:
                        src.move(
                            target,
                            flags,
                            cancellable,
                            (lambda cur, tot, _d=None: _bytes_cb(cur, tot)) if on_progress else None,
                            None,
                        )
                    except GLib.Error as move_err:
                        if move_err.code == int(Gio.IOErrorEnum.WOULD_RECURSE):
                            _copy_recursive_gio(
                                src,
                                target,
                                cancellable=cancellable,
                                Gio=Gio,
                                overwrite=overwrite,
                                on_bytes=_bytes_cb if on_progress else None,
                            )
                            _delete_tree_gio(src, cancellable, Gio)
                        else:
                            raise
                else:
                    _copy_recursive_gio(
                        src,
                        target,
                        cancellable=cancellable,
                        Gio=Gio,
                        overwrite=overwrite,
                        on_bytes=_bytes_cb if on_progress else None,
                    )
                affected.append(target.get_uri())
            except GLib.Error as exc:
                if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                    return OperationResult(
                        status=OperationStatus.CANCELLED,
                        affected_uris=tuple(affected),
                    )
                errors.append(f"{base_name}: {exc.message}")

        if conflicts:
            return OperationResult(
                status=OperationStatus.CONFLICT,
                affected_uris=tuple(affected),
                conflict_uris=tuple(conflicts),
                error_message="Destination already contains one or more items.",
            )
        if errors and affected:
            return OperationResult(
                status=OperationStatus.PARTIAL,
                affected_uris=tuple(affected),
                error_message="; ".join(errors),
            )
        if errors:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="; ".join(errors),
            )
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def delete_permanently(
        self,
        uris: list[str],
        *,
        cancellable=None,
        on_progress: Callable[[OperationProgress], None] | None = None,
    ) -> OperationResult:
        """Permanently delete items (only called after explicit user confirmation)."""
        if not uris:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No items selected to delete.",
            )
        Gio, GLib = _load_gio()
        affected: list[str] = []
        errors: list[str] = []
        total = len(uris)

        for idx, uri in enumerate(uris, start=1):
            if cancellable is not None and cancellable.is_cancelled():
                return OperationResult(
                    status=OperationStatus.CANCELLED,
                    affected_uris=tuple(affected),
                )
            gfile = Gio.File.new_for_uri(uri)
            name = gfile.get_basename() or uri
            if on_progress is not None:
                on_progress(
                    OperationProgress(
                        operation="delete",
                        current_index=idx,
                        total_items=total,
                        current_name=name,
                    )
                )
            try:
                _delete_tree_gio(gfile, cancellable, Gio)
                affected.append(uri)
            except GLib.Error as exc:
                if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                    return OperationResult(
                        status=OperationStatus.CANCELLED,
                        affected_uris=tuple(affected),
                    )
                errors.append(f"{name}: {exc.message}")

        if errors and affected:
            return OperationResult(
                status=OperationStatus.PARTIAL,
                affected_uris=tuple(affected),
                error_message="; ".join(errors),
            )
        if errors:
            return OperationResult(status=OperationStatus.FAILED, error_message="; ".join(errors))
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def restore_from_trash(
        self,
        uris: list[str],
        *,
        cancellable=None,
    ) -> OperationResult:
        """Restore trashed items back to their recorded trash::orig-path parent."""
        if not uris:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No trashed items selected to restore.",
            )
        Gio, GLib = _load_gio()
        affected: list[str] = []
        errors: list[str] = []

        for uri in uris:
            if cancellable is not None and cancellable.is_cancelled():
                return OperationResult(
                    status=OperationStatus.CANCELLED,
                    affected_uris=tuple(affected),
                )
            gfile = Gio.File.new_for_uri(uri)
            try:
                info = gfile.query_info("trash::orig-path", Gio.FileQueryInfoFlags.NONE, cancellable)
                orig_path = info.get_attribute_byte_string("trash::orig-path")
                if not orig_path:
                    errors.append(f"{gfile.get_basename() or uri}: original path unknown")
                    continue
                target = Gio.File.new_for_path(orig_path)
                parent = target.get_parent()
                if parent is not None and not parent.query_exists(cancellable):
                    parent.make_directory_with_parents(cancellable)
                if target.query_exists(cancellable) and parent is not None:
                    existing = self._existing_names(parent, cancellable, Gio)
                    base = target.get_basename() or "restored"
                    target = parent.get_child(unique_copy_name(base, existing))
                gfile.move(target, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, cancellable, None, None)
                affected.append(target.get_uri())
            except GLib.Error as exc:
                if exc.code == int(Gio.IOErrorEnum.CANCELLED):
                    return OperationResult(
                        status=OperationStatus.CANCELLED,
                        affected_uris=tuple(affected),
                    )
                errors.append(f"{gfile.get_basename() or uri}: {exc.message}")

        if errors and affected:
            return OperationResult(
                status=OperationStatus.PARTIAL,
                affected_uris=tuple(affected),
                error_message="; ".join(errors),
            )
        if errors:
            return OperationResult(status=OperationStatus.FAILED, error_message="; ".join(errors))
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def empty_trash(self, *, cancellable=None) -> OperationResult:
        """Permanently remove all items currently in trash:///."""
        Gio, GLib = _load_gio()
        trash_root = Gio.File.new_for_uri("trash:///")
        try:
            enumerator = trash_root.enumerate_children(
                "standard::name",
                Gio.FileQueryInfoFlags.NONE,
                cancellable,
            )
        except GLib.Error as exc:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=exc.message or "Trash is unavailable.",
            )
        uris: list[str] = []
        try:
            while True:
                info = enumerator.next_file(cancellable)
                if info is None:
                    break
                name = info.get_name()
                if name:
                    uris.append(trash_root.get_child(name).get_uri())
        finally:
            enumerator.close(cancellable)
        if not uris:
            return OperationResult(status=OperationStatus.COMPLETED)
        return self.delete_permanently(uris, cancellable=cancellable)

    @staticmethod
    def _existing_names(dst_dir, cancellable, Gio) -> set[str]:
        names: set[str] = set()
        enumerator = dst_dir.enumerate_children(
            "standard::name",
            Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
            cancellable,
        )
        try:
            while True:
                info = enumerator.next_file(cancellable)
                if info is None:
                    break
                name = info.get_name()
                if name:
                    names.add(name)
        finally:
            enumerator.close(cancellable)
        return names


def run_file_in_terminal(uri: str) -> tuple[bool, str | None]:
    """Execute an executable script or binary in the user's terminal emulator."""
    path = Location.from_uri(uri).posix_path
    if not path or not os.path.isfile(path):
        return False, "File is not a local executable."
    cwd = str(Path(path).parent)
    candidates = (
        ("xfce4-terminal", ["--working-directory", cwd, "--hold", "-e", path]),
        ("qterminal", ["--workdir", cwd, "-e", path]),
        ("x-terminal-emulator", ["-e", path]),
        ("xterm", ["-hold", "-e", path]),
    )
    for binary, args in candidates:
        exe = shutil.which(binary)
        if exe:
            try:
                subprocess.Popen(
                    [exe, *args],
                    cwd=cwd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, None
            except OSError as exc:
                return False, str(exc)
    return False, "No supported terminal emulator found."


def open_terminal_at(uri: str) -> tuple[bool, str | None]:
    """Open the user's XFCE/Kali terminal emulator in the given directory URI."""
    loc = Location.from_uri(uri)
    cwd = loc.posix_path
    if not cwd or not os.path.isdir(cwd):
        return False, "Open Terminal requires a local directory."

    candidates = (
        ("xfce4-terminal", ["--working-directory", cwd]),
        ("qterminal", ["--workdir", cwd]),
        ("x-terminal-emulator", []),
        ("gnome-terminal", ["--working-directory", cwd]),
        ("xterm", []),
    )
    for binary, args in candidates:
        exe = shutil.which(binary)
        if exe:
            try:
                subprocess.Popen(
                    [exe, *args],
                    cwd=cwd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, None
            except OSError as exc:
                return False, str(exc)
    return False, "No supported terminal emulator found."


def run_operation_async(
    worker: Callable[[object, Callable[[OperationProgress], None]], OperationResult],
    *,
    on_progress: Callable[[OperationProgress], None] | None = None,
    on_complete: Callable[[OperationResult], None],
):
    """Run a cancellable GIO file operation on a worker thread, marshaling callbacks to GLib."""
    Gio, GLib = _load_gio()
    cancellable = Gio.Cancellable()

    def _dispatch_progress(prog: OperationProgress) -> None:
        if on_progress is not None:
            GLib.idle_add(lambda p=prog: (on_progress(p), False)[1])

    def _thread_main() -> None:
        try:
            result = worker(cancellable, _dispatch_progress)
        except Exception as exc:
            result = OperationResult(
                status=OperationStatus.FAILED,
                error_message=str(exc) or "File operation failed.",
            )
        GLib.idle_add(lambda r=result: (on_complete(r), False)[1])

    thread = threading.Thread(target=_thread_main, daemon=True)
    thread.start()
    return cancellable
