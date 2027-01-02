"""GTK-independent document model and undo/redo history for Kali UX Writer."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from enum import Enum


class BlockType(str, Enum):
    """Supported block-level document elements."""

    PARAGRAPH = "paragraph"
    HEADING_1 = "heading_1"
    HEADING_2 = "heading_2"
    HEADING_3 = "heading_3"
    BULLET_LIST = "bullet_list"
    NUMBERED_LIST = "numbered_list"
    PAGE_BREAK = "page_break"
    IMAGE = "image"
    TABLE = "table"


class TextAlignment(str, Enum):
    """Paragraph/block horizontal alignment."""

    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    JUSTIFY = "justify"


@dataclass(frozen=True)
class TextStyle:
    """Inline character formatting attributes."""

    bold: bool = False
    italic: bool = False
    underline: bool = False
    font_size: int | None = None
    color: str | None = None
    link: str | None = None

    def is_plain(self) -> bool:
        return not (
            self.bold
            or self.italic
            or self.underline
            or self.font_size is not None
            or self.color is not None
            or self.link is not None
        )


@dataclass
class TextRun:
    """A contiguous span of text sharing a single inline style."""

    text: str
    style: TextStyle = field(default_factory=TextStyle)


@dataclass
class DocumentBlock:
    """A single block element in a Writer document."""

    block_type: BlockType = BlockType.PARAGRAPH
    runs: list[TextRun] = field(default_factory=list)
    alignment: TextAlignment = TextAlignment.LEFT
    indent_level: int = 0
    image_path: str | None = None
    image_alt: str = ""
    image_width_px: int | None = None
    table_rows: list[list[str]] = field(default_factory=list)
    bookmark: str | None = None

    def plain_text(self) -> str:
        if self.block_type == BlockType.PAGE_BREAK:
            return ""
        if self.block_type == BlockType.IMAGE:
            return self.image_alt or ""
        if self.block_type == BlockType.TABLE:
            return "\n".join(" | ".join(row) for row in self.table_rows)
        return "".join(run.text for run in self.runs)

    def has_rich_formatting(self) -> bool:
        if self.block_type != BlockType.PARAGRAPH:
            return True
        if self.alignment != TextAlignment.LEFT or self.indent_level > 0:
            return True
        return any(not run.style.is_plain() for run in self.runs)


PAPER_SIZES_PT: dict[str, tuple[float, float]] = {
    "A4": (595.28, 841.89),
    "Letter": (612.0, 792.0),
    "Legal": (612.0, 1008.0),
}


@dataclass
class PageSetup:
    """Page-oriented layout settings (paper size, orientation, margins, header/footer)."""

    paper_size: str = "A4"
    orientation: str = "portrait"
    margin_top_pt: float = 56.0
    margin_bottom_pt: float = 56.0
    margin_left_pt: float = 56.0
    margin_right_pt: float = 56.0
    header_text: str = ""
    footer_text: str = ""
    show_page_numbers: bool = False

    def dimensions_pt(self) -> tuple[float, float]:
        w, h = PAPER_SIZES_PT.get(self.paper_size, PAPER_SIZES_PT["A4"])
        if self.orientation == "landscape":
            return (h, w)
        return (w, h)


@dataclass
class DocumentMetadata:
    """Basic document-level metadata."""

    title: str = "Untitled Document"
    author: str = ""
    subject: str = ""
    language: str = "en-US"


@dataclass
class WriterDocument:
    """Toolkit-independent internal document representation."""

    blocks: list[DocumentBlock] = field(
        default_factory=lambda: [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
    )
    metadata: DocumentMetadata = field(default_factory=DocumentMetadata)
    page_setup: PageSetup = field(default_factory=PageSetup)

    def plain_text(self) -> str:
        lines: list[str] = []
        for block in self.blocks:
            if block.block_type == BlockType.PAGE_BREAK:
                lines.append("\f")
            else:
                lines.append(block.plain_text())
        return "\n".join(lines)

    def word_count(self) -> int:
        count = 0
        for block in self.blocks:
            if block.block_type in {BlockType.PAGE_BREAK, BlockType.IMAGE}:
                continue
            count += len(block.plain_text().split())
        return count

    def character_count(self, *, include_spaces: bool = True) -> int:
        text = self.plain_text().replace("\f", "")
        if include_spaces:
            return len(text)
        return len("".join(text.split()))

    def has_rich_formatting(self) -> bool:
        return any(block.has_rich_formatting() for block in self.blocks)

    def clone(self) -> WriterDocument:
        return copy.deepcopy(self)

    @classmethod
    def from_plain_text(cls, text: str, title: str = "Untitled Document") -> WriterDocument:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        raw_lines = normalized.split("\n")
        blocks: list[DocumentBlock] = []
        for line in raw_lines:
            if line == "\f":
                blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
            else:
                blocks.append(DocumentBlock(BlockType.PARAGRAPH, [TextRun(line)]))
        if not blocks:
            blocks = [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
        return cls(blocks=blocks, metadata=DocumentMetadata(title=title))


class UndoRedoStack:
    """Deterministic, bounded undo/redo stack for WriterDocument snapshots."""

    def __init__(self, initial: WriterDocument | None = None, *, max_depth: int = 100) -> None:
        if max_depth < 1:
            raise ValueError("max_depth must be >= 1")
        self._max_depth = max_depth
        self._undo: list[WriterDocument] = []
        self._redo: list[WriterDocument] = []
        self._current: WriterDocument = initial.clone() if initial is not None else WriterDocument()

    @property
    def current(self) -> WriterDocument:
        return self._current.clone()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_depth(self) -> int:
        return len(self._undo)

    @property
    def redo_depth(self) -> int:
        return len(self._redo)

    def commit(self, document: WriterDocument) -> None:
        """Record a new document state, clearing the redo branch."""
        self._undo.append(self._current)
        if len(self._undo) > self._max_depth:
            self._undo.pop(0)
        self._current = document.clone()
        self._redo.clear()

    def undo(self) -> WriterDocument | None:
        """Revert to the previous state, returning it if available."""
        if not self._undo:
            return None
        self._redo.append(self._current)
        self._current = self._undo.pop()
        return self._current.clone()

    def redo(self) -> WriterDocument | None:
        """Re-apply an undone state, returning it if available."""
        if not self._redo:
            return None
        self._undo.append(self._current)
        self._current = self._redo.pop()
        return self._current.clone()

    def reset(self, document: WriterDocument) -> None:
        """Replace current state and clear both stacks (e.g. after open)."""
        self._current = document.clone()
        self._undo.clear()
        self._redo.clear()
