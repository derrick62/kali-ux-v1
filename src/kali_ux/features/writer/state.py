"""Document lifecycle state machine for Kali UX Writer.

Tracks explicit document states independently of any UI toolkit:
new, clean, dirty, saving, saved, failed, and recovering.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class DocumentState(str, Enum):
    """Explicit lifecycle states for an open Writer document."""

    NEW = "new"
    CLEAN = "clean"
    DIRTY = "dirty"
    SAVING = "saving"
    SAVED = "saved"
    FAILED = "failed"
    RECOVERING = "recovering"


ALLOWED_TRANSITIONS: dict[DocumentState, frozenset[DocumentState]] = {
    DocumentState.NEW: frozenset(
        {
            DocumentState.DIRTY,
            DocumentState.SAVING,
            DocumentState.CLEAN,
            DocumentState.RECOVERING,
            DocumentState.FAILED,
        }
    ),
    DocumentState.CLEAN: frozenset(
        {
            DocumentState.DIRTY,
            DocumentState.SAVING,
            DocumentState.RECOVERING,
            DocumentState.FAILED,
        }
    ),
    DocumentState.DIRTY: frozenset(
        {
            DocumentState.SAVING,
            DocumentState.CLEAN,
            DocumentState.RECOVERING,
            DocumentState.FAILED,
        }
    ),
    DocumentState.SAVING: frozenset(
        {
            DocumentState.SAVED,
            DocumentState.FAILED,
        }
    ),
    DocumentState.SAVED: frozenset(
        {
            DocumentState.CLEAN,
            DocumentState.DIRTY,
            DocumentState.SAVING,
            DocumentState.FAILED,
        }
    ),
    DocumentState.FAILED: frozenset(
        {
            DocumentState.DIRTY,
            DocumentState.SAVING,
            DocumentState.RECOVERING,
            DocumentState.CLEAN,
        }
    ),
    DocumentState.RECOVERING: frozenset(
        {
            DocumentState.CLEAN,
            DocumentState.DIRTY,
            DocumentState.FAILED,
        }
    ),
}


class InvalidStateTransitionError(ValueError):
    """Raised when a document attempts an unsupported lifecycle transition."""


@dataclass
class DocumentStateMachine:
    """Tracks document lifecycle state, path binding, and failure context."""

    state: DocumentState = DocumentState.NEW
    path: Path | None = None
    last_error: str | None = None
    history: list[DocumentState] = field(default_factory=lambda: [DocumentState.NEW])

    @property
    def is_dirty(self) -> bool:
        """Whether the document has unsaved edits or an unresolved save failure."""
        return self.state in {DocumentState.DIRTY, DocumentState.FAILED}

    @property
    def is_saving(self) -> bool:
        return self.state == DocumentState.SAVING

    def transition(
        self,
        target: DocumentState,
        *,
        path: Path | None = None,
        error: str | None = None,
    ) -> DocumentState:
        """Transition to a validated target state."""
        if target == self.state:
            if path is not None:
                self.path = path
            if target == DocumentState.FAILED and error is not None:
                self.last_error = error
            return self.state

        allowed = ALLOWED_TRANSITIONS.get(self.state, frozenset())
        if target not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition document from '{self.state.value}' to '{target.value}'"
            )

        self.state = target
        self.history.append(target)
        if path is not None:
            self.path = path
        if target == DocumentState.FAILED:
            self.last_error = error or "Unknown document operation failure"
        elif target in {DocumentState.CLEAN, DocumentState.SAVED}:
            self.last_error = None
        return self.state

    def mark_dirty(self) -> DocumentState:
        return self.transition(DocumentState.DIRTY)

    def begin_save(self, target_path: Path | None = None) -> DocumentState:
        return self.transition(DocumentState.SAVING, path=target_path)

    def complete_save(self, saved_path: Path | None = None) -> DocumentState:
        self.transition(DocumentState.SAVED, path=saved_path)
        return self.transition(DocumentState.CLEAN, path=saved_path)

    def fail(self, error: str) -> DocumentState:
        return self.transition(DocumentState.FAILED, error=error)

    def begin_recovery(self) -> DocumentState:
        return self.transition(DocumentState.RECOVERING)
