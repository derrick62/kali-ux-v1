"""Clipboard, paste, drag-and-drop transfers, and undo/redo stack mixin for FilesShellController."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from kali_ux.features.files.gio_backend import (
    GioFileOperationsBackend,
    run_operation_async,
)
from kali_ux.features.files.model import Location
from kali_ux.features.files.operations import (
    ClipboardMode,
    ConflictPolicy,
    FileClipboard,
    OperationProgress,
    OperationResult,
    OperationStatus,
    UndoRecord,
    compute_action_availability,
    is_same_folder_copy,
    resolve_drop_transfer,
)


class FilesTransferControllerMixin:
    """Handles copy/cut/paste, drag-and-drop transfers, and reversible undo/redo history."""

    def _effective_clipboard(self) -> FileClipboard:
        """Return clipboard populated from desktop bridge (if available) or window-local clipboard."""
        if self._clipboard_bridge is not None:
            external = self._clipboard_bridge.read()
            if external is not None:
                mode, uris = external
                merged = FileClipboard(mode=mode, uris=uris)
                return merged
        return self.clipboard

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
        active_ops = [p.operation for p in self.active_operation_list()]
        if tab is None or not compute_action_availability(
            tab, effective, active_operations=active_ops
        ).can_paste:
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
                    self.redo_stack.clear()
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
        active_ops = [p.operation for p in self.active_operation_list()]
        if tab is None or not compute_action_availability(
            tab, effective, active_operations=active_ops
        ).can_paste:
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
                    self.redo_stack.clear()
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
        job_id = self._start_operation_job(
            OperationProgress(
                operation=op_name,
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
            self._update_operation_job(job_id, prog)
            self._notify()

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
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
                    self.redo_stack.clear()
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(
            _worker,
            on_progress=_on_progress,
            on_complete=_on_complete,
        )
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def _is_undo_or_redo_running(self) -> bool:
        return any(
            p.operation.lower() in ("undo", "redo") for p in self.active_operation_list()
        )

    @property
    def can_undo(self) -> bool:
        return bool(self.undo_stack) and not self._is_undo_or_redo_running()

    @property
    def can_redo(self) -> bool:
        return bool(self.redo_stack) and not self._is_undo_or_redo_running()

    def undo_last(self) -> OperationResult:
        """Synchronous undo helper for the most recent reversible rename/move."""
        if not self.undo_stack:
            return OperationResult(status=OperationStatus.FAILED, error_message="Nothing to undo.")
        record = self.undo_stack.pop()
        result, inverse = self._execute_undo_record_with_inverse(record)
        if result.status == OperationStatus.COMPLETED and inverse is not None:
            self.redo_stack.append(inverse)
        self._handle_operation_result(result)
        return result

    def undo_last_async(self, *, on_done: Callable[[OperationResult], None] | None = None) -> None:
        """Undo the most recent rename or move asynchronously."""
        if not self.can_undo:
            res = OperationResult(status=OperationStatus.FAILED, error_message="Nothing to undo.")
            if on_done is not None:
                on_done(res)
            return
        record = self.undo_stack.pop()
        job_id = self._start_operation_job(
            OperationProgress(
                operation="undo",
                current_index=1,
                total_items=1,
                current_name=record.description,
            )
        )
        self.transient_error = None
        self._notify()
        inverse_holder: list[UndoRecord | None] = [None]

        def _worker(cancellable, _progress_cb):
            res, inv = self._execute_undo_record_with_inverse(record, cancellable=cancellable)
            inverse_holder[0] = inv
            return res

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED and inverse_holder[0] is not None:
                self.redo_stack.append(inverse_holder[0])
                self.status_notice = f"Undid {record.description}"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(_worker, on_complete=_on_complete)
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def redo_last(self) -> OperationResult:
        """Synchronous redo helper for the most recently undone rename/move."""
        if not self.redo_stack:
            return OperationResult(status=OperationStatus.FAILED, error_message="Nothing to redo.")
        record = self.redo_stack.pop()
        result, inverse = self._execute_undo_record_with_inverse(record)
        if result.status == OperationStatus.COMPLETED and inverse is not None:
            self.undo_stack.append(inverse)
        self._handle_operation_result(result)
        return result

    def redo_last_async(self, *, on_done: Callable[[OperationResult], None] | None = None) -> None:
        """Redo the most recently undone rename or move asynchronously."""
        if not self.can_redo:
            res = OperationResult(status=OperationStatus.FAILED, error_message="Nothing to redo.")
            if on_done is not None:
                on_done(res)
            return
        record = self.redo_stack.pop()
        job_id = self._start_operation_job(
            OperationProgress(
                operation="redo",
                current_index=1,
                total_items=1,
                current_name=record.description,
            )
        )
        self.transient_error = None
        self._notify()
        inverse_holder: list[UndoRecord | None] = [None]

        def _worker(cancellable, _progress_cb):
            res, inv = self._execute_undo_record_with_inverse(record, cancellable=cancellable)
            inverse_holder[0] = inv
            return res

        def _on_complete(result: OperationResult) -> None:
            self._finish_operation_job(job_id)
            if result.status == OperationStatus.COMPLETED and inverse_holder[0] is not None:
                self.undo_stack.append(inverse_holder[0])
                self.status_notice = f"Redid {record.description}"
            self._handle_operation_result(result)
            if on_done is not None:
                on_done(result)

        cancel = run_operation_async(_worker, on_complete=_on_complete)
        self._operation_cancellables[job_id] = cancel
        self._active_op_cancellable = cancel

    def _execute_undo_record(self, record: UndoRecord, *, cancellable=None) -> OperationResult:
        result, _inverse = self._execute_undo_record_with_inverse(record, cancellable=cancellable)
        return result

    def _execute_undo_record_with_inverse(
        self,
        record: UndoRecord,
        *,
        cancellable=None,
    ) -> tuple[OperationResult, UndoRecord | None]:
        backend = self.ops_backend
        if record.kind == "rename" and record.source_uri and record.target_value:
            prev_name = Location.from_uri(record.source_uri).label
            if isinstance(backend, GioFileOperationsBackend):
                res = backend.rename(record.source_uri, record.target_value, cancellable=cancellable)
            else:
                res = backend.rename(record.source_uri, record.target_value)
            inverse = (
                UndoRecord(
                    kind="rename",
                    description=record.description,
                    source_uri=res.affected_uris[0],
                    target_value=prev_name,
                )
                if res.status == OperationStatus.COMPLETED and res.affected_uris
                else None
            )
            return res, inverse
        if record.kind == "move" and record.moved_pairs:
            affected: list[str] = []
            inverse_pairs: list[tuple[str, str]] = []
            errors: list[str] = []
            for current_uri, orig_parent_uri in record.moved_pairs:
                cur_parent = Location.from_uri(current_uri).parent()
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
                if res.status == OperationStatus.COMPLETED and res.affected_uris and cur_parent is not None:
                    inverse_pairs.append((res.affected_uris[0], cur_parent.uri))
                if res.status != OperationStatus.COMPLETED and res.error_message:
                    errors.append(res.error_message)
            if errors and affected:
                return (
                    OperationResult(
                        status=OperationStatus.PARTIAL,
                        affected_uris=tuple(affected),
                        error_message="; ".join(errors),
                    ),
                    None,
                )
            if errors:
                return (
                    OperationResult(status=OperationStatus.FAILED, error_message="; ".join(errors)),
                    None,
                )
            inverse = (
                UndoRecord(
                    kind="move",
                    description=record.description,
                    moved_pairs=tuple(inverse_pairs),
                )
                if inverse_pairs
                else None
            )
            return (
                OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected)),
                inverse,
            )
        return (
            OperationResult(status=OperationStatus.FAILED, error_message="Unsupported undo record."),
            None,
        )
