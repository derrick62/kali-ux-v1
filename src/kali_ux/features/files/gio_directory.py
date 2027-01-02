"""Asynchronous GIO directory enumeration, MIME resolution, and watching."""

from __future__ import annotations

import mimetypes
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kali_ux.features.files.model import FileItem, Location, TabLoadState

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


class SearchCancelToken:
    """Lightweight thread-safe cancellation handle for background recursive search."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()


def search_directory_recursive(
    root_uri: str,
    query: str,
    *,
    show_hidden: bool = False,
    cancel_token: SearchCancelToken | None = None,
    max_results: int = 500,
) -> list[FileItem]:
    """Synchronously walk a local directory tree returning items matching query."""
    needle = query.strip().lower()
    if not needle:
        return []
    root_path = Location.from_uri(root_uri).posix_path
    if not root_path or not os.path.isdir(root_path):
        return []

    matches: list[FileItem] = []
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        if cancel_token is not None and cancel_token.is_cancelled():
            break
        if not show_hidden:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]
        dirnames.sort(key=str.lower)
        filenames.sort(key=str.lower)

        for entry_name, is_dir in (
            [(d, True) for d in dirnames] + [(f, False) for f in filenames]
        ):
            if cancel_token is not None and cancel_token.is_cancelled():
                return matches
            if needle not in entry_name.lower():
                continue
            full_path = os.path.join(dirpath, entry_name)
            try:
                is_symlink = os.path.islink(full_path)
                st = os.stat(full_path)
                size = 0 if is_dir else st.st_size
                mtime: float | None = st.st_mtime
                is_broken = False
            except OSError:
                is_symlink = os.path.islink(full_path)
                size = 0
                mtime = None
                is_broken = is_symlink
            mime = (
                "inode/directory"
                if is_dir
                else (mimetypes.guess_type(entry_name)[0] or "application/octet-stream")
            )
            matches.append(
                FileItem(
                    uri=Location.from_path(Path(full_path)).uri,
                    name=entry_name,
                    is_dir=is_dir,
                    size=size,
                    modified_ts=mtime,
                    mime_type=mime,
                    is_hidden=entry_name.startswith("."),
                    is_symlink=is_symlink,
                    is_broken_symlink=is_broken,
                )
            )
            if len(matches) >= max_results:
                return matches
    return matches


def search_directory_recursive_async(
    root_uri: str,
    query: str,
    *,
    show_hidden: bool = False,
    on_batch: Callable[[list[FileItem], bool], None],
    max_results: int = 500,
    batch_size: int = 40,
) -> SearchCancelToken:
    """Search root_uri and all subfolders on a background thread, marshaling batches via GLib."""
    token = SearchCancelToken()
    needle = query.strip().lower()
    root_path = Location.from_uri(root_uri).posix_path

    def _emit(items: list[FileItem], done: bool) -> None:
        try:
            _Gio, GLib = _load_gio()
            GLib.idle_add(lambda it=items, d=done: (on_batch(it, d), False)[1])
        except Exception:
            on_batch(items, done)

    if not needle or not root_path or not os.path.isdir(root_path):
        _emit([], True)
        return token

    def _worker() -> None:
        collected: list[FileItem] = []
        since_emit = 0
        try:
            for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
                if token.is_cancelled():
                    return
                if not show_hidden:
                    dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                    filenames = [f for f in filenames if not f.startswith(".")]
                dirnames.sort(key=str.lower)
                filenames.sort(key=str.lower)

                for entry_name, is_dir in (
                    [(d, True) for d in dirnames] + [(f, False) for f in filenames]
                ):
                    if token.is_cancelled():
                        return
                    if needle not in entry_name.lower():
                        continue
                    full_path = os.path.join(dirpath, entry_name)
                    try:
                        is_symlink = os.path.islink(full_path)
                        st = os.stat(full_path)
                        size = 0 if is_dir else st.st_size
                        mtime: float | None = st.st_mtime
                        is_broken = False
                    except OSError:
                        is_symlink = os.path.islink(full_path)
                        size = 0
                        mtime = None
                        is_broken = is_symlink
                    mime = (
                        "inode/directory"
                        if is_dir
                        else (mimetypes.guess_type(entry_name)[0] or "application/octet-stream")
                    )
                    collected.append(
                        FileItem(
                            uri=Location.from_path(Path(full_path)).uri,
                            name=entry_name,
                            is_dir=is_dir,
                            size=size,
                            modified_ts=mtime,
                            mime_type=mime,
                            is_hidden=entry_name.startswith("."),
                            is_symlink=is_symlink,
                            is_broken_symlink=is_broken,
                        )
                    )
                    since_emit += 1
                    if len(collected) >= max_results:
                        _emit(list(collected), True)
                        return
                    if since_emit >= batch_size:
                        since_emit = 0
                        _emit(list(collected), False)
        except OSError:
            pass
        if not token.is_cancelled():
            _emit(list(collected), True)

    threading.Thread(target=_worker, daemon=True).start()
    return token
