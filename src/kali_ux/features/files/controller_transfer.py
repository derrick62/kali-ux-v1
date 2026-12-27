"""Clipboard, paste, drag-and-drop transfers, and undo stack mixin for FilesShellController."""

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
    """Handles copy/cut/paste, drag-and-drop transfers, and reversible undo history."""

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

    @property
    def can_undo(self) -> bool:
        return bool(self.undo_stack) and self.active_progress is None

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
