"""GTK-independent document format adapters for Kali UX Writer.

All MVP adapters rely strictly on the Python standard library and write via
atomic temporary files so failed conversions never overwrite an existing file.
"""

from __future__ import annotations

import html
import os
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol, runtime_checkable

from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    PageSetup,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
)


@dataclass(frozen=True)
class FormatInfo:
    """Metadata describing a document format adapter."""

    key: str
    display_name: str
    extensions: tuple[str, ...]
    mime_types: tuple[str, ...]
    supports_rich_text: bool = True
    supports_images: bool = False


@dataclass(frozen=True)
class AdapterWarning:
    """Non-fatal compatibility or lossy-conversion warning."""

    code: str
    message: str


@dataclass
class LoadResult:
    """Result of loading a document from disk."""

    document: WriterDocument
    format_key: str
    warnings: list[AdapterWarning] = field(default_factory=list)


@dataclass
class SaveResult:
    """Result of atomically saving a document to disk."""

    path: Path
    format_key: str
    bytes_written: int
    warnings: list[AdapterWarning] = field(default_factory=list)


class AdapterError(OSError):
    """Raised when a document cannot be read, parsed, or safely written."""


@runtime_checkable
class DocumentFormatAdapter(Protocol):
    """Toolkit-independent persistence contract for document formats."""

    @property
    def info(self) -> FormatInfo: ...

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]: ...

    def load(self, path: Path) -> LoadResult: ...

    def save(self, document: WriterDocument, path: Path) -> SaveResult: ...


def atomic_write_bytes(target: Path, payload: bytes) -> int:
    """Atomically write bytes to target without clobbering on failure."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    temp_path = Path(temp_name)
    closed = False
    try:
        with os.fdopen(fd, "wb") as handle:
            closed = True
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temp_path.replace(target)
        return len(payload)
    except Exception:
        if not closed:
            try:
                os.close(fd)
            except OSError:
                pass
        temp_path.unlink(missing_ok=True)
        raise


def _sanitize_css_color(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}", cleaned):
        return cleaned
    return None


def _sanitize_link(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    lowered = cleaned.lower()
    if lowered.startswith(("http://", "https://", "mailto:", "#")):
        return cleaned
    return None


class PlainTextAdapter:
    """Plain UTF-8 text adapter (.txt)."""

    info = FormatInfo(
        key="txt",
        display_name="Plain Text",
        extensions=(".txt",),
        mime_types=("text/plain",),
        supports_rich_text=False,
        supports_images=False,
    )

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]:
        if document.has_rich_formatting():
            return [
                AdapterWarning(
                    code="lossy_plain_text",
                    message=(
                        "Plain text (.txt) removes headings, text styling, lists, "
                        "alignment, and images."
                    ),
                )
            ]
        return []

    def load(self, path: Path) -> LoadResult:
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AdapterError(f"Could not read plain text file {path}: {exc}") from exc
        doc = WriterDocument.from_plain_text(content, title=path.stem or "Untitled Document")
        return LoadResult(document=doc, format_key=self.info.key)

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        warnings = self.check_export_warnings(document)
        payload = document.plain_text().encode("utf-8")
        try:
            written = atomic_write_bytes(path, payload)
        except OSError as exc:
            raise AdapterError(f"Could not save plain text file {path}: {exc}") from exc
        return SaveResult(
            path=path,
            format_key=self.info.key,
            bytes_written=written,
            warnings=warnings,
        )


_INLINE_MD_RE = re.compile(
    r"(\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))"
)


def _parse_markdown_inline(text: str) -> list[TextRun]:
    if not text:
        return [TextRun("")]
    runs: list[TextRun] = []
    pos = 0
    for match in _INLINE_MD_RE.finditer(text):
        if match.start() > pos:
            runs.append(TextRun(text[pos : match.start()]))
        token = match.group(0)
        if token.startswith("**") and token.endswith("**"):
            runs.append(TextRun(token[2:-2], TextStyle(bold=True)))
        elif token.startswith("*") and token.endswith("*"):
            runs.append(TextRun(token[1:-1], TextStyle(italic=True)))
        elif token.startswith("["):
            label, _, target = token[1:-1].partition("](")
            runs.append(TextRun(label, TextStyle(link=_sanitize_link(target))))
        pos = match.end()
    if pos < len(text):
        runs.append(TextRun(text[pos:]))
    return runs or [TextRun("")]


def _render_markdown_runs(runs: list[TextRun]) -> str:
    parts: list[str] = []
    for run in runs:
        chunk = run.text
        if not chunk:
            continue
        if run.style.bold and run.style.italic:
            chunk = f"***{chunk}***"
        elif run.style.bold:
            chunk = f"**{chunk}**"
        elif run.style.italic:
            chunk = f"*{chunk}*"
        if run.style.link:
            chunk = f"[{chunk}]({run.style.link})"
        parts.append(chunk)
    return "".join(parts)


class MarkdownAdapter:
    """Markdown adapter (.md, .markdown) with headings, lists, and inline emphasis."""

    info = FormatInfo(
        key="md",
        display_name="Markdown",
        extensions=(".md", ".markdown"),
        mime_types=("text/markdown",),
        supports_rich_text=True,
        supports_images=True,
    )

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]:
        warnings: list[AdapterWarning] = []
        has_unsupported_style = any(
            block.alignment != TextAlignment.LEFT
            or any(
                run.style.underline or run.style.color is not None or run.style.font_size is not None
                for run in block.runs
            )
            for block in document.blocks
        )
        if has_unsupported_style:
            warnings.append(
                AdapterWarning(
                    code="lossy_markdown_styles",
                    message=(
                        "Markdown (.md) does not preserve underline, custom text colors, "
                        "font sizes, or paragraph alignment."
                    ),
                )
            )
        return warnings

    def load(self, path: Path) -> LoadResult:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AdapterError(f"Could not read Markdown file {path}: {exc}") from exc

        blocks: list[DocumentBlock] = []
        for line in raw.replace("\r\n", "\n").split("\n"):
            stripped = line.strip()
            if stripped == "---":
                blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
            elif line.startswith("### "):
                blocks.append(DocumentBlock(BlockType.HEADING_3, _parse_markdown_inline(line[4:])))
            elif line.startswith("## "):
                blocks.append(DocumentBlock(BlockType.HEADING_2, _parse_markdown_inline(line[3:])))
            elif line.startswith("# "):
                blocks.append(DocumentBlock(BlockType.HEADING_1, _parse_markdown_inline(line[2:])))
            elif re.match(r"^\s*[-*]\s+", line):
                indent = (len(line) - len(line.lstrip(" "))) // 2
                content = re.sub(r"^\s*[-*]\s+", "", line)
                blocks.append(
                    DocumentBlock(
                        BlockType.BULLET_LIST,
                        _parse_markdown_inline(content),
                        indent_level=indent,
                    )
                )
            elif re.match(r"^\s*\d+\.\s+", line):
                indent = (len(line) - len(line.lstrip(" "))) // 2
                content = re.sub(r"^\s*\d+\.\s+", "", line)
                blocks.append(
                    DocumentBlock(
                        BlockType.NUMBERED_LIST,
                        _parse_markdown_inline(content),
                        indent_level=indent,
                    )
                )
            elif re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", stripped):
                match = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", stripped)
                assert match is not None
                blocks.append(
                    DocumentBlock(
                        BlockType.IMAGE,
                        image_alt=match.group(1),
                        image_path=match.group(2),
                    )
                )
            else:
                blocks.append(DocumentBlock(BlockType.PARAGRAPH, _parse_markdown_inline(line)))

        if not blocks:
            blocks = [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
        doc = WriterDocument(
            blocks=blocks,
            metadata=DocumentMetadata(title=path.stem or "Untitled Document"),
        )
        return LoadResult(document=doc, format_key=self.info.key)

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        warnings = self.check_export_warnings(document)
        lines: list[str] = []
        numbered_index = 1
        for block in document.blocks:
            if block.block_type != BlockType.NUMBERED_LIST:
                numbered_index = 1
            indent = "  " * max(0, block.indent_level)
            rendered = _render_markdown_runs(block.runs)
            if block.block_type == BlockType.HEADING_1:
                lines.append(f"# {rendered}")
            elif block.block_type == BlockType.HEADING_2:
                lines.append(f"## {rendered}")
            elif block.block_type == BlockType.HEADING_3:
                lines.append(f"### {rendered}")
            elif block.block_type == BlockType.BULLET_LIST:
                lines.append(f"{indent}- {rendered}")
            elif block.block_type == BlockType.NUMBERED_LIST:
                lines.append(f"{indent}{numbered_index}. {rendered}")
                numbered_index += 1
            elif block.block_type == BlockType.PAGE_BREAK:
                lines.append("---")
            elif block.block_type == BlockType.IMAGE:
                lines.append(f"![{block.image_alt}]({block.image_path or ''})")
            elif block.block_type == BlockType.TABLE and block.table_rows:
                header = block.table_rows[0]
                lines.append("| " + " | ".join(header) + " |")
                lines.append("| " + " | ".join("---" for _ in header) + " |")
                for row in block.table_rows[1:]:
                    padded = list(row) + [""] * max(0, len(header) - len(row))
                    lines.append("| " + " | ".join(padded[: len(header)]) + " |")
            else:
                lines.append(rendered)

        payload = "\n".join(lines).encode("utf-8")
        try:
            written = atomic_write_bytes(path, payload)
        except OSError as exc:
            raise AdapterError(f"Could not save Markdown file {path}: {exc}") from exc
        return SaveResult(
            path=path,
            format_key=self.info.key,
            bytes_written=written,
            warnings=warnings,
        )


class _SemanticHtmlParser(HTMLParser):
    """Minimal, safe HTML5 subset parser for Kali UX Writer documents."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: str = "Untitled Document"
        self.author: str = ""
        self.subject: str = ""
        self.language: str = "en-US"
        self.page_setup = PageSetup()
        self.blocks: list[DocumentBlock] = []
        self._in_title = False
        self._in_body = False
        self._list_stack: list[BlockType] = []
        self._current_block: DocumentBlock | None = None
        self._style_stack: list[TextStyle] = [TextStyle()]
        self._table_rows: list[list[str]] | None = None
        self._current_row: list[str] | None = None
        self._current_cell: list[str] | None = None

    def _current_style(self) -> TextStyle:
        return self._style_stack[-1]

    def _parse_block_style(self, attrs: dict[str, str | None]) -> tuple[TextAlignment, int]:
        alignment = TextAlignment.LEFT
        indent = 0
        style_attr = attrs.get("style") or ""
        align_match = re.search(r"text-align\s*:\s*(left|center|right|justify)", style_attr)
        if align_match:
            alignment = TextAlignment(align_match.group(1))
        indent_attr = attrs.get("data-indent")
        if indent_attr and indent_attr.isdigit():
            indent = int(indent_attr)
        return alignment, indent

    def _start_block(self, block_type: BlockType, attrs: dict[str, str | None]) -> None:
        alignment, indent = self._parse_block_style(attrs)
        self._current_block = DocumentBlock(
            block_type=block_type,
            runs=[],
            alignment=alignment,
            indent_level=indent,
        )

    def _finish_block(self) -> None:
        if self._current_block is not None:
            if not self._current_block.runs and self._current_block.block_type not in {
                BlockType.PAGE_BREAK,
                BlockType.IMAGE,
            }:
                self._current_block.runs.append(TextRun(""))
            self.blocks.append(self._current_block)
            self._current_block = None

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs = dict(attrs_list)
        if tag == "html" and attrs.get("lang"):
            self.language = str(attrs["lang"])
            return
        if tag == "meta":
            name = (attrs.get("name") or "").lower()
            content = attrs.get("content") or ""
            if name == "author":
                self.author = content
            elif name == "description":
                self.subject = content
            elif name == "kali-writer-paper" and content:
                self.page_setup.paper_size = content
            elif name == "kali-writer-orientation" and content in ("portrait", "landscape"):
                self.page_setup.orientation = content
            elif name == "kali-writer-header":
                self.page_setup.header_text = content
            elif name == "kali-writer-footer":
                self.page_setup.footer_text = content
            elif name == "kali-writer-page-numbers":
                self.page_setup.show_page_numbers = content.lower() == "true"
            elif name == "kali-writer-margins":
                parts = content.split(",")
                if len(parts) == 4:
                    try:
                        (
                            self.page_setup.margin_top_pt,
                            self.page_setup.margin_right_pt,
                            self.page_setup.margin_bottom_pt,
                            self.page_setup.margin_left_pt,
                        ) = (float(p) for p in parts)
                    except ValueError:
                        pass
            return
        if tag == "title":
            self._in_title = True
            return
        if tag == "body":
            self._in_body = True
            return
        if not self._in_body and tag in {"html", "head", "meta", "style", "link"}:
            return

        if tag == "table":
            self._finish_block()
            self._table_rows = []
            return
        if tag == "tr" and self._table_rows is not None:
            self._current_row = []
            return
        if tag in {"td", "th"} and self._current_row is not None:
            self._current_cell = []
            return

        if tag == "ul":
            self._list_stack.append(BlockType.BULLET_LIST)
        elif tag == "ol":
            self._list_stack.append(BlockType.NUMBERED_LIST)
        elif tag == "li":
            list_type = self._list_stack[-1] if self._list_stack else BlockType.BULLET_LIST
            self._start_block(list_type, attrs)
        elif tag == "h1":
            self._start_block(BlockType.HEADING_1, attrs)
        elif tag == "h2":
            self._start_block(BlockType.HEADING_2, attrs)
        elif tag == "h3":
            self._start_block(BlockType.HEADING_3, attrs)
        elif tag == "p":
            self._start_block(BlockType.PARAGRAPH, attrs)
        elif tag == "hr":
            self._finish_block()
            self.blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
        elif tag == "img":
            self._finish_block()
            self.blocks.append(
                DocumentBlock(
                    BlockType.IMAGE,
                    image_path=attrs.get("src") or "",
                    image_alt=attrs.get("alt") or "",
                )
            )
        elif tag in {"strong", "b"}:
            s = self._current_style()
            self._style_stack.append(
                TextStyle(
                    bold=True,
                    italic=s.italic,
                    underline=s.underline,
                    font_size=s.font_size,
                    color=s.color,
                    link=s.link,
                )
            )
        elif tag in {"em", "i"}:
            s = self._current_style()
            self._style_stack.append(
                TextStyle(
                    bold=s.bold,
                    italic=True,
                    underline=s.underline,
                    font_size=s.font_size,
                    color=s.color,
                    link=s.link,
                )
            )
        elif tag == "u":
            s = self._current_style()
            self._style_stack.append(
                TextStyle(
                    bold=s.bold,
                    italic=s.italic,
                    underline=True,
                    font_size=s.font_size,
                    color=s.color,
                    link=s.link,
                )
            )
        elif tag == "a":
            s = self._current_style()
            self._style_stack.append(
                TextStyle(
                    bold=s.bold,
                    italic=s.italic,
                    underline=s.underline,
                    font_size=s.font_size,
                    color=s.color,
                    link=_sanitize_link(attrs.get("href")),
                )
            )
        elif tag == "span":
            s = self._current_style()
            style_attr = attrs.get("style") or ""
            color = s.color
            font_size = s.font_size
            color_match = re.search(r"color\s*:\s*(#[0-9a-fA-F]{3,8})", style_attr)
            if color_match:
                color = _sanitize_css_color(color_match.group(1))
            size_match = re.search(r"font-size\s*:\s*(\d+)pt", style_attr)
            if size_match:
                font_size = int(size_match.group(1))
            self._style_stack.append(
                TextStyle(
                    bold=s.bold,
                    italic=s.italic,
                    underline=s.underline,
                    font_size=font_size,
                    color=color,
                    link=s.link,
                )
            )

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        elif tag in {"td", "th"} and self._current_cell is not None and self._current_row is not None:
            self._current_row.append("".join(self._current_cell).strip())
            self._current_cell = None
        elif tag == "tr" and self._current_row is not None and self._table_rows is not None:
            self._table_rows.append(self._current_row)
            self._current_row = None
        elif tag == "table" and self._table_rows is not None:
            if self._table_rows:
                self.blocks.append(DocumentBlock(BlockType.TABLE, table_rows=self._table_rows))
            self._table_rows = None
        elif tag == "body":
            self._finish_block()
            self._in_body = False
        elif tag in {"ul", "ol"} and self._list_stack:
            self._list_stack.pop()
        elif tag in {"p", "h1", "h2", "h3", "li"}:
            self._finish_block()
        elif tag in {"strong", "b", "em", "i", "u", "a", "span"} and len(self._style_stack) > 1:
            self._style_stack.pop()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            cleaned = data.strip()
            if cleaned:
                self.title = cleaned
            return
        if self._current_cell is not None:
            self._current_cell.append(data)
            return
        if self._current_block is not None:
            self._current_block.runs.append(TextRun(data, self._current_style()))


def _render_html_run(run: TextRun) -> str:
    escaped = html.escape(run.text)
    if not escaped:
        return ""
    s = run.style
    span_styles: list[str] = []
    if s.font_size is not None:
        span_styles.append(f"font-size:{int(s.font_size)}pt")
    safe_color = _sanitize_css_color(s.color)
    if safe_color:
        span_styles.append(f"color:{safe_color}")
    if span_styles:
        escaped = f'<span style="{";".join(span_styles)}">{escaped}</span>'
    if s.underline:
        escaped = f"<u>{escaped}</u>"
    if s.italic:
        escaped = f"<em>{escaped}</em>"
    if s.bold:
        escaped = f"<strong>{escaped}</strong>"
    safe_link = _sanitize_link(s.link)
    if safe_link:
        escaped = f'<a href="{html.escape(safe_link, quote=True)}">{escaped}</a>'
    return escaped


class HtmlAdapter:
    """Semantic HTML5 subset adapter (.html, .htm) — lossless for Writer MVP features."""

    info = FormatInfo(
        key="html",
        display_name="HTML Document",
        extensions=(".html", ".htm"),
        mime_types=("text/html",),
        supports_rich_text=True,
        supports_images=True,
    )

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]:
        return []

    def load(self, path: Path) -> LoadResult:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AdapterError(f"Could not read HTML file {path}: {exc}") from exc
        parser = _SemanticHtmlParser()
        parser.feed(raw)
        parser.close()
        blocks = parser.blocks or [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
        doc = WriterDocument(
            blocks=blocks,
            metadata=DocumentMetadata(
                title=parser.title or path.stem or "Untitled Document",
                author=parser.author,
                subject=parser.subject,
                language=parser.language,
            ),
            page_setup=parser.page_setup,
        )
        return LoadResult(document=doc, format_key=self.info.key)

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        body_parts: list[str] = []
        open_list: str | None = None

        def close_list() -> None:
            nonlocal open_list
            if open_list is not None:
                body_parts.append(f"</{open_list}>")
                open_list = None

        for block in document.blocks:
            attrs: list[str] = []
            if block.alignment != TextAlignment.LEFT:
                attrs.append(f'style="text-align:{block.alignment.value}"')
            if block.indent_level > 0:
                attrs.append(f'data-indent="{int(block.indent_level)}"')
            attr_str = (" " + " ".join(attrs)) if attrs else ""
            inner = "".join(_render_html_run(run) for run in block.runs)

            if block.block_type == BlockType.BULLET_LIST:
                if open_list != "ul":
                    close_list()
                    body_parts.append("<ul>")
                    open_list = "ul"
                body_parts.append(f"<li{attr_str}>{inner}</li>")
            elif block.block_type == BlockType.NUMBERED_LIST:
                if open_list != "ol":
                    close_list()
                    body_parts.append("<ol>")
                    open_list = "ol"
                body_parts.append(f"<li{attr_str}>{inner}</li>")
            else:
                close_list()
                if block.block_type == BlockType.HEADING_1:
                    body_parts.append(f"<h1{attr_str}>{inner}</h1>")
                elif block.block_type == BlockType.HEADING_2:
                    body_parts.append(f"<h2{attr_str}>{inner}</h2>")
                elif block.block_type == BlockType.HEADING_3:
                    body_parts.append(f"<h3{attr_str}>{inner}</h3>")
                elif block.block_type == BlockType.PAGE_BREAK:
                    body_parts.append('<hr class="kali-ux-page-break" />')
                elif block.block_type == BlockType.IMAGE:
                    src = html.escape(block.image_path or "", quote=True)
                    alt = html.escape(block.image_alt or "", quote=True)
                    body_parts.append(f'<img src="{src}" alt="{alt}" />')
                elif block.block_type == BlockType.TABLE and block.table_rows:
                    t_lines = ["<table>"]
                    for r_idx, row in enumerate(block.table_rows):
                        cell_tag = "th" if r_idx == 0 else "td"
                        cells = "".join(
                            f"<{cell_tag}>{html.escape(cell)}</{cell_tag}>" for cell in row
                        )
                        t_lines.append(f"  <tr>{cells}</tr>")
                    t_lines.append("</table>")
                    body_parts.append("\n".join(t_lines))
                else:
                    body_parts.append(f"<p{attr_str}>{inner}</p>")

        close_list()
        title = html.escape(document.metadata.title or "Untitled Document")
        lang = html.escape(document.metadata.language or "en-US", quote=True)
        ps = document.page_setup
        margins = (
            f"{ps.margin_top_pt:g},{ps.margin_right_pt:g},"
            f"{ps.margin_bottom_pt:g},{ps.margin_left_pt:g}"
        )
        meta_tags = [
            '  <meta charset="utf-8" />',
            f"  <title>{title}</title>",
            f'  <meta name="kali-writer-paper" content="{html.escape(ps.paper_size, quote=True)}" />',
            f'  <meta name="kali-writer-orientation" content="{html.escape(ps.orientation, quote=True)}" />',
            f'  <meta name="kali-writer-margins" content="{margins}" />',
            f'  <meta name="kali-writer-page-numbers" content="{"true" if ps.show_page_numbers else "false"}" />',
        ]
        if document.metadata.author:
            meta_tags.append(
                f'  <meta name="author" content="{html.escape(document.metadata.author, quote=True)}" />'
            )
        if document.metadata.subject:
            meta_tags.append(
                f'  <meta name="description" content="{html.escape(document.metadata.subject, quote=True)}" />'
            )
        if ps.header_text:
            meta_tags.append(
                f'  <meta name="kali-writer-header" content="{html.escape(ps.header_text, quote=True)}" />'
            )
        if ps.footer_text:
            meta_tags.append(
                f'  <meta name="kali-writer-footer" content="{html.escape(ps.footer_text, quote=True)}" />'
            )
        html_doc = (
            "<!DOCTYPE html>\n"
            f'<html lang="{lang}">\n'
            "<head>\n"
            + "\n".join(meta_tags)
            + "\n</head>\n"
            "<body>\n"
            + "\n".join(body_parts)
            + "\n</body>\n</html>\n"
        )
        try:
            written = atomic_write_bytes(path, html_doc.encode("utf-8"))
        except OSError as exc:
            raise AdapterError(f"Could not save HTML file {path}: {exc}") from exc
        return SaveResult(path=path, format_key=self.info.key, bytes_written=written)


_ODT_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "xlink": "http://www.w3.org/1999/xlink",
    "dc": "http://purl.org/dc/elements/1.1/",
}
_ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"
_ODT_MANIFEST = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
    'manifest:version="1.2">\n'
    f'  <manifest:file-entry manifest:full-path="/" manifest:media-type="{_ODT_MIMETYPE}"/>\n'
    '  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>\n'
    '  <manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>\n'
    "</manifest:manifest>\n"
)


class OdtAdapter:
    """Stdlib-only OpenDocument Text (.odt) adapter for Linux office interoperability."""

    info = FormatInfo(
        key="odt",
        display_name="OpenDocument Text",
        extensions=(".odt",),
        mime_types=(_ODT_MIMETYPE,),
        supports_rich_text=True,
        supports_images=False,
    )

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]:
        if any(block.block_type == BlockType.IMAGE for block in document.blocks):
            return [
                AdapterWarning(
                    code="odt_image_placeholder",
                    message=(
                        "Embedded image packaging in .odt is not enabled in the Phase 1 spike; "
                        "image alt text is preserved as a paragraph placeholder."
                    ),
                )
            ]
        return []

    def load(self, path: Path) -> LoadResult:
        try:
            with zipfile.ZipFile(path, "r") as archive:
                content_xml = archive.read("content.xml")
                title = path.stem or "Untitled Document"
                if "meta.xml" in archive.namelist():
                    meta_root = ET.fromstring(archive.read("meta.xml"))
                    title_el = meta_root.find(".//dc:title", _ODT_NS)
                    if title_el is not None and title_el.text:
                        title = title_el.text
        except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
            raise AdapterError(f"Could not read ODT file {path}: {exc}") from exc

        try:
            root = ET.fromstring(content_xml)
        except ET.ParseError as exc:
            raise AdapterError(f"Malformed ODT content.xml in {path}: {exc}") from exc

        style_map: dict[str, TextStyle] = {}
        for style_el in root.findall(".//style:style", _ODT_NS):
            name = style_el.attrib.get(f"{{{_ODT_NS['style']}}}name")
            props = style_el.find("style:text-properties", _ODT_NS)
            if name and props is not None:
                bold = props.attrib.get(f"{{{_ODT_NS['fo']}}}font-weight") == "bold"
                italic = props.attrib.get(f"{{{_ODT_NS['fo']}}}font-style") == "italic"
                underline = (
                    props.attrib.get(f"{{{_ODT_NS['style']}}}text-underline-style", "none")
                    != "none"
                )
                color = _sanitize_css_color(props.attrib.get(f"{{{_ODT_NS['fo']}}}color"))
                size_raw = props.attrib.get(f"{{{_ODT_NS['fo']}}}font-size", "")
                font_size = int(size_raw[:-2]) if size_raw.endswith("pt") and size_raw[:-2].isdigit() else None
                style_map[name] = TextStyle(
                    bold=bold,
                    italic=italic,
                    underline=underline,
                    font_size=font_size,
                    color=color,
                )

        def extract_runs(element: ET.Element) -> list[TextRun]:
            runs: list[TextRun] = []
            if element.text:
                runs.append(TextRun(element.text))
            for child in element:
                local = child.tag.rsplit("}", 1)[-1]
                if local == "span":
                    sname = child.attrib.get(f"{{{_ODT_NS['text']}}}style-name", "")
                    runs.append(TextRun("".join(child.itertext()), style_map.get(sname, TextStyle())))
                elif local == "a":
                    href = _sanitize_link(child.attrib.get(f"{{{_ODT_NS['xlink']}}}href"))
                    runs.append(TextRun("".join(child.itertext()), TextStyle(link=href)))
                else:
                    text_val = "".join(child.itertext())
                    if text_val:
                        runs.append(TextRun(text_val))
                if child.tail:
                    runs.append(TextRun(child.tail))
            return runs or [TextRun("")]

        text_body = root.find(".//office:text", _ODT_NS)
        blocks: list[DocumentBlock] = []
        if text_body is not None:
            for child in text_body:
                local = child.tag.rsplit("}", 1)[-1]
                if local == "h":
                    level = child.attrib.get(f"{{{_ODT_NS['text']}}}outline-level", "1")
                    btype = {
                        "1": BlockType.HEADING_1,
                        "2": BlockType.HEADING_2,
                        "3": BlockType.HEADING_3,
                    }.get(level, BlockType.HEADING_1)
                    blocks.append(DocumentBlock(btype, extract_runs(child)))
                elif local == "p":
                    blocks.append(DocumentBlock(BlockType.PARAGRAPH, extract_runs(child)))
                elif local == "list":
                    list_style = child.attrib.get(f"{{{_ODT_NS['text']}}}style-name", "")
                    btype = (
                        BlockType.NUMBERED_LIST
                        if "Numbered" in list_style
                        else BlockType.BULLET_LIST
                    )
                    for item in child.findall("text:list-item", _ODT_NS):
                        p = item.find("text:p", _ODT_NS)
                        if p is not None:
                            blocks.append(DocumentBlock(btype, extract_runs(p)))
                elif local == "table":
                    rows: list[list[str]] = []
                    for tr in child.findall("table:table-row", _ODT_NS):
                        row_cells: list[str] = []
                        for tc in tr.findall("table:table-cell", _ODT_NS):
                            cell_text = " ".join(
                                "".join(p.itertext()) for p in tc.findall("text:p", _ODT_NS)
                            ).strip()
                            row_cells.append(cell_text)
                        if row_cells:
                            rows.append(row_cells)
                    if rows:
                        blocks.append(DocumentBlock(BlockType.TABLE, table_rows=rows))

        if not blocks:
            blocks = [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
        return LoadResult(
            document=WriterDocument(blocks=blocks, metadata=DocumentMetadata(title=title)),
            format_key=self.info.key,
        )

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        warnings = self.check_export_warnings(document)
        for prefix, uri in _ODT_NS.items():
            ET.register_namespace(prefix, uri)

        doc_content = ET.Element(
            f"{{{_ODT_NS['office']}}}document-content",
            {f"{{{_ODT_NS['office']}}}version": "1.2"},
        )
        auto_styles = ET.SubElement(doc_content, f"{{{_ODT_NS['office']}}}automatic-styles")
        body = ET.SubElement(doc_content, f"{{{_ODT_NS['office']}}}body")
        office_text = ET.SubElement(body, f"{{{_ODT_NS['office']}}}text")

        style_ids: dict[TextStyle, str] = {}

        def get_style_name(style: TextStyle) -> str:
            if style in style_ids:
                return style_ids[style]
            name = f"T{len(style_ids) + 1}"
            style_ids[style] = name
            style_el = ET.SubElement(
                auto_styles,
                f"{{{_ODT_NS['style']}}}style",
                {
                    f"{{{_ODT_NS['style']}}}name": name,
                    f"{{{_ODT_NS['style']}}}family": "text",
                },
            )
            props: dict[str, str] = {}
            if style.bold:
                props[f"{{{_ODT_NS['fo']}}}font-weight"] = "bold"
            if style.italic:
                props[f"{{{_ODT_NS['fo']}}}font-style"] = "italic"
            if style.underline:
                props[f"{{{_ODT_NS['style']}}}text-underline-style"] = "solid"
            if style.font_size is not None:
                props[f"{{{_ODT_NS['fo']}}}font-size"] = f"{int(style.font_size)}pt"
            safe_color = _sanitize_css_color(style.color)
            if safe_color:
                props[f"{{{_ODT_NS['fo']}}}color"] = safe_color
            ET.SubElement(style_el, f"{{{_ODT_NS['style']}}}text-properties", props)
            return name

        def append_runs(parent: ET.Element, runs: list[TextRun]) -> None:
            for run in runs:
                if not run.text:
                    continue
                if run.style.link:
                    a = ET.SubElement(
                        parent,
                        f"{{{_ODT_NS['text']}}}a",
                        {f"{{{_ODT_NS['xlink']}}}href": run.style.link},
                    )
                    a.text = run.text
                elif not run.style.is_plain():
                    span = ET.SubElement(
                        parent,
                        f"{{{_ODT_NS['text']}}}span",
                        {f"{{{_ODT_NS['text']}}}style-name": get_style_name(run.style)},
                    )
                    span.text = run.text
                else:
                    if len(parent) == 0:
                        parent.text = (parent.text or "") + run.text
                    else:
                        parent[-1].tail = (parent[-1].tail or "") + run.text

        active_list_el: ET.Element | None = None
        active_list_type: BlockType | None = None

        for block in document.blocks:
            if block.block_type in {BlockType.BULLET_LIST, BlockType.NUMBERED_LIST}:
                if active_list_type != block.block_type:
                    style_name = (
                        "NumberedList"
                        if block.block_type == BlockType.NUMBERED_LIST
                        else "BulletList"
                    )
                    active_list_el = ET.SubElement(
                        office_text,
                        f"{{{_ODT_NS['text']}}}list",
                        {f"{{{_ODT_NS['text']}}}style-name": style_name},
                    )
                    active_list_type = block.block_type
                assert active_list_el is not None
                li = ET.SubElement(active_list_el, f"{{{_ODT_NS['text']}}}list-item")
                p = ET.SubElement(li, f"{{{_ODT_NS['text']}}}p")
                append_runs(p, block.runs)
                continue

            active_list_el = None
            active_list_type = None
            if block.block_type in {BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3}:
                level = {
                    BlockType.HEADING_1: "1",
                    BlockType.HEADING_2: "2",
                    BlockType.HEADING_3: "3",
                }[block.block_type]
                h = ET.SubElement(
                    office_text,
                    f"{{{_ODT_NS['text']}}}h",
                    {f"{{{_ODT_NS['text']}}}outline-level": level},
                )
                append_runs(h, block.runs)
            elif block.block_type == BlockType.IMAGE:
                p = ET.SubElement(office_text, f"{{{_ODT_NS['text']}}}p")
                p.text = f"[Image: {block.image_alt or block.image_path or ''}]"
            elif block.block_type == BlockType.TABLE and block.table_rows:
                tbl = ET.SubElement(office_text, f"{{{_ODT_NS['table']}}}table")
                for row in block.table_rows:
                    tr = ET.SubElement(tbl, f"{{{_ODT_NS['table']}}}table-row")
                    for cell in row:
                        tc = ET.SubElement(tr, f"{{{_ODT_NS['table']}}}table-cell")
                        p = ET.SubElement(tc, f"{{{_ODT_NS['text']}}}p")
                        p.text = cell
            elif block.block_type == BlockType.PAGE_BREAK:
                ET.SubElement(office_text, f"{{{_ODT_NS['text']}}}p")
            else:
                p = ET.SubElement(office_text, f"{{{_ODT_NS['text']}}}p")
                append_runs(p, block.runs)

        meta_root = ET.Element(
            f"{{{_ODT_NS['office']}}}document-meta",
            {f"{{{_ODT_NS['office']}}}version": "1.2"},
        )
        meta_el = ET.SubElement(meta_root, f"{{{_ODT_NS['office']}}}meta")
        title_el = ET.SubElement(meta_el, f"{{{_ODT_NS['dc']}}}title")
        title_el.text = document.metadata.title or "Untitled Document"

        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temp_path = Path(temp_name)
        try:
            os.close(fd)
            with zipfile.ZipFile(temp_path, "w") as archive:
                archive.writestr("mimetype", _ODT_MIMETYPE, compress_type=zipfile.ZIP_STORED)
                archive.writestr(
                    "META-INF/manifest.xml",
                    _ODT_MANIFEST,
                    compress_type=zipfile.ZIP_DEFLATED,
                )
                archive.writestr(
                    "meta.xml",
                    ET.tostring(meta_root, encoding="utf-8", xml_declaration=True),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
                archive.writestr(
                    "content.xml",
                    ET.tostring(doc_content, encoding="utf-8", xml_declaration=True),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
            written = temp_path.stat().st_size
            temp_path.replace(path)
        except Exception as exc:
            temp_path.unlink(missing_ok=True)
            raise AdapterError(f"Could not save ODT file {path}: {exc}") from exc

        return SaveResult(
            path=path,
            format_key=self.info.key,
            bytes_written=written,
            warnings=warnings,
        )


class FormatRegistry:
    """Registry mapping extensions and format keys to isolated adapters."""

    def __init__(self, adapters: tuple[DocumentFormatAdapter, ...] | None = None) -> None:
        self._by_key: dict[str, DocumentFormatAdapter] = {}
        self._by_ext: dict[str, DocumentFormatAdapter] = {}
        if adapters is None:
            from kali_ux.features.writer.docx_adapter import DocxAdapter
            from kali_ux.features.writer.rtf_adapter import RtfAdapter

            default_adapters: tuple[DocumentFormatAdapter, ...] = (
                DocxAdapter(),
                OdtAdapter(),
                HtmlAdapter(),
                RtfAdapter(),
                MarkdownAdapter(),
                PlainTextAdapter(),
            )
        else:
            default_adapters = adapters
        for adapter in default_adapters:
            self.register(adapter)

    def register(self, adapter: DocumentFormatAdapter) -> None:
        self._by_key[adapter.info.key] = adapter
        for ext in adapter.info.extensions:
            self._by_ext[ext.lower()] = adapter

    def list_formats(self) -> tuple[FormatInfo, ...]:
        return tuple(adapter.info for adapter in self._by_key.values())

    def for_key(self, key: str) -> DocumentFormatAdapter:
        if key not in self._by_key:
            raise AdapterError(f"Unsupported document format key: '{key}'")
        return self._by_key[key]

    def for_path(self, path: Path) -> DocumentFormatAdapter:
        ext = path.suffix.lower()
        if ext not in self._by_ext:
            raise AdapterError(f"Unsupported document file extension: '{ext or '(none)'}'")
        return self._by_ext[ext]

    def load(self, path: Path) -> LoadResult:
        return self.for_path(path).load(path)

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        return self.for_path(path).save(document, path)
