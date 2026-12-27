"""GIO-backed file operations backend and async worker runner."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from kali_ux.features.files.gio_directory import ENUMERATE_ATTRIBUTES, _load_gio
from kali_ux.features.files.model import FileItem, Location
from kali_ux.features.files.operations import (
    ConflictPolicy,
    OperationProgress,
    OperationResult,
    OperationStatus,
    unique_copy_name,
)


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
