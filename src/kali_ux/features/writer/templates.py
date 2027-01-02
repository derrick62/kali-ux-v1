"""Built-in starter templates for the Kali UX Writer start screen."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    TextRun,
    TextStyle,
    WriterDocument,
)


@dataclass(frozen=True)
class DocumentTemplate:
    """Metadata and factory for a Writer starter template."""

    key: str
    title: str
    description: str
    factory: Callable[[], WriterDocument]


def _blank_template() -> WriterDocument:
    return WriterDocument()


def _meeting_notes_template() -> WriterDocument:
    return WriterDocument(
        metadata=DocumentMetadata(title="Meeting Notes"),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Meeting Notes")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [
                    TextRun("Date: ", TextStyle(bold=True)),
                    TextRun("YYYY-MM-DD   |   "),
                    TextRun("Attendees: ", TextStyle(bold=True)),
                    TextRun("Add names here"),
                ],
            ),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Agenda")]),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Topic 1")]),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Topic 2")]),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Action Items")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Owner — Task description")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Owner — Follow-up item")]),
        ],
    )


def _short_report_template() -> WriterDocument:
    return WriterDocument(
        metadata=DocumentMetadata(title="Short Report"),
        blocks=[
            DocumentBlock(BlockType.HEADING_1, [TextRun("Report Title")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [TextRun("Prepared by: Your Name", TextStyle(italic=True))],
            ),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Executive Summary")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [TextRun("Summarize the purpose, scope, and main conclusion in a few sentences.")],
            ),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Key Findings")]),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Finding 1")]),
            DocumentBlock(BlockType.BULLET_LIST, [TextRun("Finding 2")]),
            DocumentBlock(BlockType.HEADING_2, [TextRun("Next Steps")]),
            DocumentBlock(BlockType.NUMBERED_LIST, [TextRun("Recommended action")]),
        ],
    )


def _letter_template() -> WriterDocument:
    return WriterDocument(
        metadata=DocumentMetadata(title="Formal Letter"),
        blocks=[
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Your Name")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Date")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Dear Recipient,")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("")]),
            DocumentBlock(
                BlockType.PARAGRAPH,
                [TextRun("Write the body of your letter here.")],
            ),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Sincerely,")]),
            DocumentBlock(BlockType.PARAGRAPH, [TextRun("Your Name")]),
        ],
    )


BUILT_IN_TEMPLATES: tuple[DocumentTemplate, ...] = (
    DocumentTemplate(
        key="blank",
        title="Blank Document",
        description="Start from a clean page.",
        factory=_blank_template,
    ),
    DocumentTemplate(
        key="meeting_notes",
        title="Meeting Notes",
        description="Agenda, attendees, and numbered action items.",
        factory=_meeting_notes_template,
    ),
    DocumentTemplate(
        key="short_report",
        title="Short Report",
        description="Structured summary, key findings, and next steps.",
        factory=_short_report_template,
    ),
    DocumentTemplate(
        key="letter",
        title="Formal Letter",
        description="Simple greeting, body, and sign-off layout.",
        factory=_letter_template,
    ),
)


def create_from_template(template_key: str) -> WriterDocument:
    """Create a fresh WriterDocument from a built-in template key."""
    for tpl in BUILT_IN_TEMPLATES:
        if tpl.key == template_key:
            return tpl.factory()
    raise KeyError(f"Unknown template key: '{template_key}'")
