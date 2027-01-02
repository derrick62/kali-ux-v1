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
from kali_ux.features.writer.docx_adapter import DocxAdapter
from kali_ux.features.writer.export_print import (
    export_document_to_pdf,
    run_print_dialog,
    run_print_preview,
)
from kali_ux.features.writer.formatting import (
    FONT_SIZES_PT,
    PAGE_BREAK_MARKER,
    adjust_indent,
    apply_alignment,
    apply_block_style,
    apply_font_size,
    apply_text_color,
    configure_writer_tags,
    extract_rich_document_from_buffer,
    find_matches,
    insert_hyperlink,
    insert_page_break,
    insert_table,
    load_rich_document_into_buffer,
)
from kali_ux.features.writer.model import (
    PAPER_SIZES_PT,
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    PageSetup,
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
from kali_ux.features.writer.rtf_adapter import RtfAdapter
from kali_ux.features.writer.session import (
    ActionableError,
    SessionOutcome,
    WriterSessionController,
    format_actionable_error,
)
from kali_ux.features.writer.spellcheck import (
    SpellCheckService,
    SpellCheckStatus,
    SpellIssue,
)
from kali_ux.features.writer.spike_view import check_writer_environment
from kali_ux.features.writer.state import (
    ALLOWED_TRANSITIONS,
    DocumentState,
    DocumentStateMachine,
    InvalidStateTransitionError,
)
from kali_ux.features.writer.templates import (
    BUILT_IN_TEMPLATES,
    DocumentTemplate,
    create_from_template,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "BUILT_IN_TEMPLATES",
    "FONT_SIZES_PT",
    "PAGE_BREAK_MARKER",
    "PAPER_SIZES_PT",
    "ActionableError",
    "AdapterError",
    "AdapterWarning",
    "BlockType",
    "DocumentBlock",
    "DocumentFormatAdapter",
    "DocumentMetadata",
    "DocumentState",
    "DocumentStateMachine",
    "DocumentTemplate",
    "DocxAdapter",
    "FormatInfo",
    "FormatRegistry",
    "HtmlAdapter",
    "InvalidStateTransitionError",
    "LoadResult",
    "MarkdownAdapter",
    "OdtAdapter",
    "PageSetup",
    "PlainTextAdapter",
    "RecentDocument",
    "RecentDocumentsStore",
    "RecoveryEntry",
    "RecoveryManager",
    "RtfAdapter",
    "SaveResult",
    "SessionOutcome",
    "SpellCheckService",
    "SpellCheckStatus",
    "SpellIssue",
    "TextAlignment",
    "TextRun",
    "TextStyle",
    "UndoRedoStack",
    "WriterDocument",
    "WriterSessionController",
    "WriterWindow",
    "adjust_indent",
    "apply_alignment",
    "apply_block_style",
    "apply_font_size",
    "apply_text_color",
    "atomic_write_bytes",
    "check_writer_environment",
    "configure_writer_tags",
    "create_backup_copy",
    "create_from_template",
    "export_document_to_pdf",
    "extract_document_from_buffer_fast",
    "extract_rich_document_from_buffer",
    "find_matches",
    "format_actionable_error",
    "insert_hyperlink",
    "insert_page_break",
    "insert_table",
    "load_rich_document_into_buffer",
    "register_with_gtk_recent_manager",
    "run_print_dialog",
    "run_print_preview",
    "run_writer_window",
]
