"""Toolkit-independent document session controller for Kali UX Writer.

Coordinates document state, undo/redo, format adapters, atomic saves,
backups, crash recovery, recent documents, and actionable error reporting.
"""

from __future__ import annotations

import errno
from dataclasses import dataclass, field
from pathlib import Path

from kali_ux.features.writer.adapters import (
    AdapterError,
    AdapterWarning,
    FormatRegistry,
)
from kali_ux.features.writer.model import UndoRedoStack, WriterDocument
from kali_ux.features.writer.recent import RecentDocument, RecentDocumentsStore
from kali_ux.features.writer.recovery import (
    RecoveryEntry,
    RecoveryManager,
    create_backup_copy,
)
from kali_ux.features.writer.state import DocumentState, DocumentStateMachine


@dataclass(frozen=True)
class ActionableError:
    """User-readable failure description with an explicit suggested next step."""

    headline: str
    detail: str
    next_step: str


@dataclass
class SessionOutcome:
    """Result returned by WriterSessionController commands."""

    ok: bool
    path: Path | None = None
    needs_path: bool = False
    warnings: list[AdapterWarning] = field(default_factory=list)
    error: ActionableError | None = None
    backup_path: Path | None = None


def format_actionable_error(
    exc: BaseException,
    *,
    action: str,
    path: Path | None = None,
) -> ActionableError:
    """Translate OS/adapter errors into clear, actionable guidance."""
    target = str(path) if path is not None else "the document"
    cause = exc.__cause__ if isinstance(exc, AdapterError) and exc.__cause__ is not None else exc

    if isinstance(cause, PermissionError) or getattr(cause, "errno", None) in (
        errno.EACCES,
        errno.EPERM,
    ):
        return ActionableError(
            headline=f"Permission denied while trying to {action} file",
            detail=f"You do not have permission to {action} '{target}'.",
            next_step="Choose a folder you own (such as Documents) or use Save As to pick another location.",
        )
    if isinstance(cause, FileNotFoundError) or getattr(cause, "errno", None) == errno.ENOENT:
        return ActionableError(
            headline=f"File or folder not found",
            detail=f"'{target}' does not exist or was moved.",
            next_step="Check the file path or choose an existing folder before trying again.",
        )
    if isinstance(cause, IsADirectoryError) or getattr(cause, "errno", None) == errno.EISDIR:
        return ActionableError(
            headline="Selected path is a folder",
            detail=f"'{target}' is a directory, not a document file.",
            next_step="Enter a file name (for example, document.odt or document.html).",
        )
    if getattr(cause, "errno", None) == errno.ENOSPC:
        return ActionableError(
            headline="Not enough disk space",
            detail=f"Could not {action} '{target}' because the destination disk is full.",
            next_step="Free up disk space or save to another drive. Your previous saved copy was not overwritten.",
        )
    if isinstance(exc, AdapterError):
        return ActionableError(
            headline=f"Could not {action} document",
            detail=str(exc),
            next_step="Verify the file format (.html, .odt, .md, or .txt) or try saving as a different format.",
        )
    return ActionableError(
        headline=f"Unexpected error while trying to {action} document",
        detail=str(exc) or exc.__class__.__name__,
        next_step="Try saving a copy to a different location so your work is preserved.",
    )


class WriterSessionController:
    """Owns the lifecycle of an active Writer document independent of GTK."""

    def __init__(
        self,
        *,
        registry: FormatRegistry | None = None,
        recovery: RecoveryManager | None = None,
        recent: RecentDocumentsStore | None = None,
        backup_dir: Path | None = None,
    ) -> None:
        self.registry = registry or FormatRegistry()
        self.recovery = recovery or RecoveryManager()
        self.recent = recent or RecentDocumentsStore()
        self.backup_dir = backup_dir

        self.session_id: str = self.recovery.new_session_id()
        self.state_machine = DocumentStateMachine()
        self.document = WriterDocument()
        self.history = UndoRedoStack(self.document)
        self.last_warnings: list[AdapterWarning] = []

    @property
    def current_path(self) -> Path | None:
        return self.state_machine.path

    @property
    def state(self) -> DocumentState:
        return self.state_machine.state

    @property
    def is_dirty(self) -> bool:
        return self.state_machine.is_dirty

    def window_title(self) -> str:
        name = self.current_path.name if self.current_path else (
            self.document.metadata.title or "Untitled Document"
        )
        prefix = "• " if self.is_dirty else ""
        return f"{prefix}{name} — Kali UX Writer"

    def needs_save_confirmation(self) -> bool:
        return self.state_machine.is_dirty

    def new_document(self) -> SessionOutcome:
        """Start a fresh untitled document and clear the previous session's recovery snapshot."""
        self.recovery.clear_snapshot(self.session_id)
        self.session_id = self.recovery.new_session_id()
        self.document = WriterDocument()
        self.state_machine = DocumentStateMachine()
        self.history.reset(self.document)
        self.last_warnings = []
        return SessionOutcome(ok=True)

    def new_from_template(self, template_key: str) -> SessionOutcome:
        """Create a new unsaved document populated from a built-in starter template."""
        from kali_ux.features.writer.templates import create_from_template

        try:
            doc = create_from_template(template_key)
        except KeyError as exc:
            err = format_actionable_error(exc, action="create")
            return SessionOutcome(ok=False, error=err)

        self.recovery.clear_snapshot(self.session_id)
        self.session_id = self.recovery.new_session_id()
        self.document = doc
        self.state_machine = DocumentStateMachine()
        self.history.reset(self.document)
        self.last_warnings = []
        return SessionOutcome(ok=True)

    def open_document(self, path: Path) -> SessionOutcome:
        """Load a document from disk into the active session."""
        target = path.expanduser()
        try:
            if target.is_dir():
                raise IsADirectoryError(errno.EISDIR, "Is a directory", str(target))
            loaded = self.registry.load(target)
        except Exception as exc:
            err = format_actionable_error(exc, action="open", path=target)
            self.state_machine.fail(err.detail)
            return SessionOutcome(ok=False, path=target, error=err)

        self.recovery.clear_snapshot(self.session_id)
        self.session_id = self.recovery.new_session_id()
        self.document = loaded.document
        self.state_machine = DocumentStateMachine(state=DocumentState.CLEAN, path=target)
        self.history.reset(self.document)
        self.last_warnings = list(loaded.warnings)
        try:
            fmt = self.registry.for_key(loaded.format_key).info
            mime = fmt.mime_types[0] if fmt.mime_types else None
            self.recent.record(target, title=self.document.metadata.title, mime_type=mime)
        except Exception:
            pass
        return SessionOutcome(ok=True, path=target, warnings=list(loaded.warnings))

    def check_save_warnings(
        self,
        document: WriterDocument,
        target_path: Path | None = None,
    ) -> list[AdapterWarning]:
        """Inspect export warnings before saving so the UI can warn the user."""
        target = target_path or self.current_path
        if target is None:
            return []
        try:
            adapter = self.registry.for_path(target)
        except AdapterError:
            return []
        return adapter.check_export_warnings(document)

    def save_document(
        self,
        document: WriterDocument | None = None,
        *,
        path: Path | None = None,
        create_backup: bool = True,
    ) -> SessionOutcome:
        """Atomically save the active document, creating a pre-overwrite backup if present."""
        if document is not None:
            self.document = document.clone()

        target = path.expanduser() if path is not None else self.current_path
        if target is None:
            return SessionOutcome(ok=False, needs_path=True)

        backup_path: Path | None = None
        if create_backup and target.is_file():
            backup_path = create_backup_copy(target, backup_dir=self.backup_dir)

        self.state_machine.begin_save(target)
        try:
            if target.is_dir():
                raise IsADirectoryError(errno.EISDIR, "Is a directory", str(target))
            if not self.document.metadata.title or self.document.metadata.title == "Untitled Document":
                self.document.metadata.title = target.stem or "Untitled Document"
            saved = self.registry.save(self.document, target)
        except Exception as exc:
            err = format_actionable_error(exc, action="save", path=target)
            self.state_machine.fail(err.detail)
            return SessionOutcome(
                ok=False,
                path=target,
                error=err,
                backup_path=backup_path,
            )

        self.state_machine.complete_save(target)
        self.last_warnings = list(saved.warnings)
        self.recovery.clear_snapshot(self.session_id)
        try:
            fmt = self.registry.for_key(saved.format_key).info
            mime = fmt.mime_types[0] if fmt.mime_types else None
            self.recent.record(target, title=self.document.metadata.title, mime_type=mime)
        except Exception:
            pass
        return SessionOutcome(
            ok=True,
            path=target,
            warnings=list(saved.warnings),
            backup_path=backup_path,
        )

    def mark_edited(
        self,
        document: WriterDocument,
        *,
        record_history: bool = True,
        write_recovery: bool = False,
    ) -> None:
        """Update active document after an edit, marking state dirty."""
        self.document = document.clone()
        if record_history:
            self.history.commit(self.document)
        if self.state_machine.state != DocumentState.DIRTY:
            self.state_machine.mark_dirty()
        if write_recovery:
            self.save_recovery_snapshot()

    def save_recovery_snapshot(self) -> RecoveryEntry | None:
        """Persist a crash-recovery snapshot when the document has unsaved edits."""
        if not self.is_dirty:
            return None
        try:
            return self.recovery.write_snapshot(
                self.session_id,
                self.document,
                original_path=self.current_path,
            )
        except Exception:
            return None

    def list_recoverable(self) -> list[RecoveryEntry]:
        return self.recovery.list_recoverable()

    def recover_snapshot(self, recovery_id: str) -> SessionOutcome:
        """Restore a document from a recovery snapshot and mark it dirty for saving."""
        self.state_machine.begin_recovery()
        try:
            recovered_doc, entry = self.recovery.load_snapshot(recovery_id)
        except Exception as exc:
            err = format_actionable_error(exc, action="recover")
            self.state_machine.fail(err.detail)
            return SessionOutcome(ok=False, error=err)

        self.session_id = entry.recovery_id
        self.document = recovered_doc
        self.state_machine.path = entry.original_path
        self.state_machine.transition(DocumentState.DIRTY, path=entry.original_path)
        self.history.reset(self.document)
        return SessionOutcome(ok=True, path=entry.original_path)

    def discard_recovery(self, recovery_id: str) -> None:
        self.recovery.clear_snapshot(recovery_id)

    def clear_active_recovery(self) -> None:
        self.recovery.clear_snapshot(self.session_id)

    def list_recent(self, *, limit: int = 10, existing_only: bool = True) -> list[RecentDocument]:
        return self.recent.list_recent(limit=limit, existing_only=existing_only)

    def undo(self) -> WriterDocument | None:
        prev = self.history.undo()
        if prev is None:
            return None
        self.document = prev
        if self.state_machine.state != DocumentState.DIRTY:
            self.state_machine.mark_dirty()
        return prev

    def redo(self) -> WriterDocument | None:
        nxt = self.history.redo()
        if nxt is None:
            return None
        self.document = nxt
        if self.state_machine.state != DocumentState.DIRTY:
            self.state_machine.mark_dirty()
        return nxt
