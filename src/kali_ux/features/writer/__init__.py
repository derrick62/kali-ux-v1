"""Kali UX Writer — focused native GTK3 document writing feature."""

from __future__ import annotations

from kali_ux.features.writer.adapters import (
    AdapterError,
    AdapterWarning,
    DocumentFormatAdapter,
    FormatInfo,
    FormatRegistry,
    HtmlAdapter,
    LoadResult,
    MarkdownAdapter,
    OdtAdapter,
    PlainTextAdapter,
    SaveResult,
    atomic_write_bytes,
)
from kali_ux.features.writer.app import (
    WriterWindow,
    extract_document_from_buffer_fast,
    run_writer_window,
)
from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    TextAlignment,
    TextRun,
    TextStyle,
    UndoRedoStack,
    WriterDocument,
)
from kali_ux.features.writer.recent import (
    RecentDocument,
    RecentDocumentsStore,
    register_with_gtk_recent_manager,
)
from kali_ux.features.writer.recovery import (
    RecoveryEntry,
    RecoveryManager,
    create_backup_copy,
)
from kali_ux.features.writer.session import (
    ActionableError,
    SessionOutcome,
    WriterSessionController,
    format_actionable_error,
)
from kali_ux.features.writer.spike_view import check_writer_environment
from kali_ux.features.writer.state import (
    ALLOWED_TRANSITIONS,
    DocumentState,
    DocumentStateMachine,
    InvalidStateTransitionError,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "ActionableError",
    "AdapterError",
    "AdapterWarning",
    "BlockType",
    "DocumentBlock",
    "DocumentFormatAdapter",
    "DocumentMetadata",
    "DocumentState",
    "DocumentStateMachine",
    "FormatInfo",
    "FormatRegistry",
    "HtmlAdapter",
    "InvalidStateTransitionError",
    "LoadResult",
    "MarkdownAdapter",
    "OdtAdapter",
    "PlainTextAdapter",
    "RecentDocument",
    "RecentDocumentsStore",
    "RecoveryEntry",
    "RecoveryManager",
    "SaveResult",
    "SessionOutcome",
    "TextAlignment",
    "TextRun",
    "TextStyle",
    "UndoRedoStack",
    "WriterDocument",
    "WriterSessionController",
    "WriterWindow",
    "atomic_write_bytes",
    "check_writer_environment",
    "create_backup_copy",
    "extract_document_from_buffer_fast",
    "format_actionable_error",
    "register_with_gtk_recent_manager",
    "run_writer_window",
]
