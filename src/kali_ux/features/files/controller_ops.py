"""File mutation operations mixin: create, rename, duplicate, symlink, archives, trash, delete."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from kali_ux.features.files.archives import compress_items, extract_archive
from kali_ux.features.files.gio_backend import (
    GioFileOperationsBackend,
    run_operation_async,
)
from kali_ux.features.files.model import HOME_URI, Location
from kali_ux.features.files.operations import (
    ActionAvailability,
    ConflictPolicy,
    OperationProgress,
    OperationResult,
    OperationStatus,
    UndoRecord,
    compute_action_availability,
    unique_new_folder_name,
)


class FilesOperationsControllerMixin:
    """Coordinates sync and async file mutations, archive jobs, and trash/delete actions."""

    def action_availability(self) -> ActionAvailability:
        """Compute which file actions are currently enabled."""
        active_ops = [p.operation for p in self.active_operation_list()]
        return compute_action_availability(
            self.model.active_tab,
            self._effective_clipboard(),
            active_operations=active_ops,
        )

    def cancel_active_operation(self) -> None:
        """Cancel all in-flight file operations."""
        for cancel in list(self._operation_cancellables.values()):
            try:
                cancel.cancel()
            except Exception:
                pass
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
        inline_rename: bool = False,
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
        job_id = self._start_operation_job(
            OperationProgress(
                operation="create folder",
                current_index=1,
                total_items=1,
                current_name=name.strip(),
            )
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.create_folder(parent_uri, name, cancellable=cancellable)
            return backend.create_folder(parent_uri, name)

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            rename_uri = (
                result.affected_uris[0]
                if (inline_rename and result.status == OperationStatus.COMPLETED and result.affected_uris)
                else None
            )
            self._handle_operation_result(result, inline_rename_uri=rename_uri)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker,
            on_complete=_on_complete,
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def create_new_folder_inline_async(
        self,
        *,
        base_name: str = "New folder",
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Explorer-style New Folder: create a unique 'New folder', select it, and open inline rename."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_create_folder:
            res = OperationResult(
                status=OperationStatus.FAILED,
                error_message="Cannot create a folder in this location.",
            )
            if on_done is not None:
                on_done(res)
            return
        existing = {item.name for item in tab.items}
        folder_name = unique_new_folder_name(existing, base=base_name)
        self.create_folder_async(folder_name, inline_rename=True, on_done=on_done)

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
        job_id = self._start_operation_job(
            OperationProgress(
                operation="create file",
                current_index=1,
                total_items=1,
                current_name=name.strip(),
            )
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
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Created '{name.strip()}'"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(_worker, on_complete=_on_complete)
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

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
            self.redo_stack.clear()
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
        job_id = self._start_operation_job(
            OperationProgress(
                operation="rename",
                current_index=1,
                total_items=1,
                current_name=new_name.strip(),
            )
        )
        self.transient_error = None
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.rename(target_uri, new_name, cancellable=cancellable)
            return backend.rename(target_uri, new_name)

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED and result.affected_uris:
                self.undo_stack.append(
                    UndoRecord(
                        kind="rename",
                        description=f"Rename '{old_name}'",
                        source_uri=result.affected_uris[0],
                        target_value=old_name,
                    )
                )
                self.redo_stack.clear()
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker,
            on_complete=_on_complete,
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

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
        job_id = self._start_operation_job(
            OperationProgress(
                operation="create link",
                current_index=1,
                total_items=1,
                current_name=Location.from_uri(target_uri).label,
            )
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
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = "Created symbolic link"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(_worker, on_complete=_on_complete)
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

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
        job_id = self._start_operation_job(
            OperationProgress(
                operation="compress",
                current_index=0,
                total_items=len(uris),
                current_name=archive_name,
            )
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
            self._update_operation_job(job_id, prog)
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Created {archive_name}"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker, on_progress=_on_progress, on_complete=_on_complete
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def extract_archive_async(
        self,
        archive_uri: str,
        dest_dir_uri: str | None = None,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        """Extract an archive asynchronously using our built-in Transfer Card."""
        job_id = self._start_operation_job(
            OperationProgress(
                operation="extract",
                current_index=0,
                total_items=1,
                current_name=Location.from_uri(archive_uri).label,
            )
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
            self._update_operation_job(job_id, prog)
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Extracted {Location.from_uri(archive_uri).label}"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker, on_progress=_on_progress, on_complete=_on_complete
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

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
        neighbor = tab.neighbor_after_removal(uris)
        job_id = self._start_operation_job(
            OperationProgress(
                operation="delete",
                current_index=0,
                total_items=len(uris),
                current_name="",
            )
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
            self._update_operation_job(job_id, prog)
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Permanently deleted {len(result.affected_uris)} item(s)"
            self._handle_operation_result(
                result,
                select_uris=(neighbor,) if neighbor else (),
            )
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker, on_progress=_on_progress, on_complete=_on_complete
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def restore_selected_from_trash_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_restore_from_trash:
            return
        uris = list(tab.selection)
        neighbor = tab.neighbor_after_removal(uris)
        job_id = self._start_operation_job(
            OperationProgress(
                operation="restore",
                current_index=0,
                total_items=len(uris),
                current_name="",
            )
        )
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.restore_from_trash(uris, cancellable=cancellable)
            return OperationResult(status=OperationStatus.FAILED, error_message="Trash unavailable.")

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = f"Restored {len(result.affected_uris)} item(s) from Trash"
            self._handle_operation_result(
                result,
                select_uris=(neighbor,) if neighbor else (),
            )
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(_worker, on_complete=_on_complete)
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def empty_trash_async(
        self,
        *,
        on_done: Callable[[OperationResult], None] | None = None,
    ) -> None:
        if not self.action_availability().can_empty_trash:
            return
        job_id = self._start_operation_job(
            OperationProgress(
                operation="empty trash",
                current_index=1,
                total_items=1,
                current_name="Trash",
            )
        )
        self._notify()

        def _worker(cancellable, _progress_cb):
            backend = self.ops_backend
            if isinstance(backend, GioFileOperationsBackend):
                return backend.empty_trash(cancellable=cancellable)
            return OperationResult(status=OperationStatus.FAILED, error_message="Trash unavailable.")

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED:
                self.status_notice = "Trash emptied"
            self._handle_operation_result(result, select_uris=())
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(_worker, on_complete=_on_complete)
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def trash_selected(self) -> OperationResult:
        """Synchronous trash helper (used in headless tests; GTK UI uses trash_selected_async)."""
        tab = self.model.active_tab
        if tab is None or not self.action_availability().can_trash:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Select one or more items to move to Trash.",
            )
        uris = list(tab.selection)
        neighbor = tab.neighbor_after_removal(uris)
        result = self.ops_backend.move_to_trash(uris)
        self._handle_operation_result(
            result,
            select_uris=(neighbor,) if neighbor else (),
        )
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
        neighbor = tab.neighbor_after_removal(uris)
        job_id = self._start_operation_job(
            OperationProgress(
                operation="trash",
                current_index=0,
                total_items=len(uris),
                current_name="",
            )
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
            self._update_operation_job(job_id, prog)
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            self._handle_operation_result(
                result,
                select_uris=(neighbor,) if neighbor else (),
            )
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker,
            on_progress=_on_progress,
            on_complete=_on_complete,
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def _handle_operation_result(
        self,
        result: OperationResult,
        *,
        select_uris: Sequence[str] | None = None,
        inline_rename_uri: str | None = None,
    ) -> None:
        if result.status in (OperationStatus.COMPLETED, OperationStatus.PARTIAL):
            self.transient_error = result.error_message if result.status == OperationStatus.PARTIAL else None
            target_select = (
                select_uris
                if select_uris is not None
                else (result.affected_uris if result.affected_uris else None)
            )
            self.refresh_active_tab(
                select_uris=target_select,
                inline_rename_uri=inline_rename_uri,
            )
        elif result.status == OperationStatus.CANCELLED:
            self.transient_error = "Operation cancelled."
            self.refresh_active_tab()
        elif result.status == OperationStatus.FAILED:
            self.transient_error = result.error_message or "File operation failed."
            self._notify()
        else:
            # CONFLICT is surfaced directly to the caller/UI for resolution.
            self._notify()
