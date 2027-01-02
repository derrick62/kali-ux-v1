"""Isolated stdlib-only Rich Text Format (.rtf) adapter for Kali UX Writer."""

from __future__ import annotations

import re
from pathlib import Path

from kali_ux.features.writer.adapters import (
    AdapterError,
    AdapterWarning,
    FormatInfo,
    LoadResult,
    SaveResult,
    atomic_write_bytes,
)
from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
)

_SKIP_DESTINATIONS = frozenset(
    {
        "fonttbl",
        "colortbl",
        "stylesheet",
        "info",
        "pict",
        "header",
        "footer",
        "listtable",
        "listoverridetable",
        "revtbl",
    }
)


def _escape_rtf_text(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch in ("\\", "{", "}"):
            out.append("\\" + ch)
        elif ch == "\t":
            out.append("\\tab ")
        elif 32 <= code <= 126:
            out.append(ch)
        elif code < 65536:
            signed = code if code < 32768 else code - 65536
            out.append(f"\\u{signed}?")
        else:
            out.append("?")
    return "".join(out)


def _parse_rtf_document(raw: str, title: str) -> WriterDocument:
    if not raw.lstrip().startswith("{\\rtf"):
        raise AdapterError("File does not start with a valid RTF header ({\\rtf).")

    blocks: list[DocumentBlock] = []
    cur_runs: list[TextRun] = []
    cur_align = TextAlignment.LEFT
    cur_style = TextStyle()
    style_stack: list[TextStyle] = [cur_style]
    skip_depth: int | None = None
    depth = 0

    def flush_paragraph() -> None:
        nonlocal cur_runs, cur_align
        blocks.append(
            DocumentBlock(
                block_type=BlockType.PARAGRAPH,
                runs=cur_runs or [TextRun("")],
                alignment=cur_align,
            )
        )
        cur_runs = []
        cur_align = TextAlignment.LEFT

    def append_text(txt: str) -> None:
        if not txt or skip_depth is not None:
            return
        if cur_runs and cur_runs[-1].style == cur_style:
            cur_runs[-1].text += txt
        else:
            cur_runs.append(TextRun(txt, cur_style))

    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "{":
            depth += 1
            style_stack.append(cur_style)
            i += 1
            continue
        if ch == "}":
            if skip_depth is not None and depth <= skip_depth:
                skip_depth = None
            depth = max(0, depth - 1)
            if len(style_stack) > 1:
                cur_style = style_stack.pop()
            i += 1
            continue
        if ch in ("\r", "\n"):
            i += 1
            continue
        if ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = raw[i]
            if nxt in ("\\", "{", "}"):
                append_text(nxt)
                i += 1
                continue
            if nxt == "*":
                if skip_depth is None:
                    skip_depth = depth
                i += 1
                continue
            if nxt == "'" and i + 2 < n:
                hex_val = raw[i + 1 : i + 3]
                try:
                    append_text(bytes([int(hex_val, 16)]).decode("cp1252", errors="replace"))
                except ValueError:
                    pass
                i += 3
                continue
            m = re.match(r"([a-zA-Z]+)(-?\d+)? ?", raw[i:])
            if m:
                word = m.group(1)
                param = int(m.group(2)) if m.group(2) is not None else None
                i += len(m.group(0))
                if word in _SKIP_DESTINATIONS and skip_depth is None:
                    skip_depth = depth
                    continue
                if skip_depth is not None:
                    continue
                if word == "par":
                    flush_paragraph()
                elif word == "page":
                    if cur_runs:
                        flush_paragraph()
                    blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
                elif word == "tab":
                    append_text("\t")
                elif word == "u" and param is not None:
                    code = param if param >= 0 else param + 65536
                    append_text(chr(code))
                    # Skip the single fallback character after \uN
                    if i < n and raw[i] not in ("\\", "{", "}"):
                        i += 1
                elif word == "b":
                    cur_style = TextStyle(
                        bold=(param != 0),
                        italic=cur_style.italic,
                        underline=cur_style.underline,
                        font_size=cur_style.font_size,
                    )
                elif word == "i":
                    cur_style = TextStyle(
                        bold=cur_style.bold,
                        italic=(param != 0),
                        underline=cur_style.underline,
                        font_size=cur_style.font_size,
                    )
                elif word == "ul":
                    cur_style = TextStyle(
                        bold=cur_style.bold,
                        italic=cur_style.italic,
                        underline=(param != 0),
                        font_size=cur_style.font_size,
                    )
                elif word == "ulnone":
                    cur_style = TextStyle(
                        bold=cur_style.bold,
                        italic=cur_style.italic,
                        underline=False,
                        font_size=cur_style.font_size,
                    )
                elif word == "fs" and param is not None and param > 0:
                    cur_style = TextStyle(
                        bold=cur_style.bold,
                        italic=cur_style.italic,
                        underline=cur_style.underline,
                        font_size=max(8, param // 2),
                    )
                elif word == "qc":
                    cur_align = TextAlignment.CENTER
                elif word == "qr":
                    cur_align = TextAlignment.RIGHT
                elif word == "qj":
                    cur_align = TextAlignment.JUSTIFY
                elif word == "ql":
                    cur_align = TextAlignment.LEFT
                continue
            i += 1
            continue

        append_text(ch)
        i += 1

    if cur_runs or not blocks:
        flush_paragraph()
    return WriterDocument(blocks=blocks, metadata=DocumentMetadata(title=title))


class RtfAdapter:
    """Isolated stdlib-only Rich Text Format (.rtf) adapter."""

    info = FormatInfo(
        key="rtf",
        display_name="Rich Text Format",
        extensions=(".rtf",),
        mime_types=("application/rtf", "text/rtf"),
        supports_rich_text=True,
        supports_images=False,
    )

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]:
        warnings: list[AdapterWarning] = []
        if any(b.block_type in {BlockType.IMAGE, BlockType.TABLE} for b in document.blocks):
            warnings.append(
                AdapterWarning(
                    code="lossy_rtf_layout",
                    message=(
                        "RTF (.rtf) exports tables as tab-separated lines and images as text "
                        "placeholders."
                    ),
                )
            )
        return warnings

    def load(self, path: Path) -> LoadResult:
        try:
            raw = path.read_text(encoding="latin-1")
        except OSError as exc:
            raise AdapterError(f"Could not read RTF file {path}: {exc}") from exc
        doc = _parse_rtf_document(raw, title=path.stem or "Untitled Document")
        return LoadResult(document=doc, format_key=self.info.key)

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        warnings = self.check_export_warnings(document)
        parts: list[str] = [
            "{\\rtf1\\ansi\\deff0",
            "{\\fonttbl{\\f0 Sans;}}",
            "\\fs22 ",
        ]
        numbered_idx = 1
        for idx, block in enumerate(document.blocks):
            if block.block_type != BlockType.NUMBERED_LIST:
                numbered_idx = 1
            if block.block_type == BlockType.PAGE_BREAK:
                parts.append("\\page ")
                continue
            if idx > 0:
                parts.append("\\par ")

            align_ctrl = {
                TextAlignment.LEFT: "\\ql ",
                TextAlignment.CENTER: "\\qc ",
                TextAlignment.RIGHT: "\\qr ",
                TextAlignment.JUSTIFY: "\\qj ",
            }[block.alignment]
            parts.append("\\pard" + align_ctrl)

            if block.block_type == BlockType.TABLE and block.table_rows:
                for r_i, row in enumerate(block.table_rows):
                    if r_i > 0:
                        parts.append("\\par ")
                    parts.append("\\tab ".join(_escape_rtf_text(c) for c in row))
                continue

            if block.block_type == BlockType.IMAGE:
                parts.append(_escape_rtf_text(f"[Image: {block.image_alt or block.image_path or ''}]"))
                continue

            prefix = ""
            if block.block_type == BlockType.BULLET_LIST:
                prefix = "\\u8226? "
            elif block.block_type == BlockType.NUMBERED_LIST:
                prefix = f"{numbered_idx}. "
                numbered_idx += 1
            if prefix:
                parts.append(prefix)

            heading_fs = {
                BlockType.HEADING_1: 40,
                BlockType.HEADING_2: 32,
                BlockType.HEADING_3: 26,
            }.get(block.block_type)

            for run in block.runs:
                if not run.text:
                    continue
                open_ctrl: list[str] = []
                if run.style.bold or heading_fs is not None:
                    open_ctrl.append("\\b")
                if run.style.italic:
                    open_ctrl.append("\\i")
                if run.style.underline or run.style.link:
                    open_ctrl.append("\\ul")
                fs_val = (run.style.font_size * 2) if run.style.font_size else heading_fs
                if fs_val:
                    open_ctrl.append(f"\\fs{fs_val}")
                escaped = _escape_rtf_text(run.text)
                if open_ctrl:
                    parts.append("{" + "".join(open_ctrl) + " " + escaped + "}")
                else:
                    parts.append(escaped)

        parts.append("}")
        payload = "".join(parts).encode("ascii", errors="replace")
        try:
            written = atomic_write_bytes(path, payload)
        except OSError as exc:
            raise AdapterError(f"Could not save RTF file {path}: {exc}") from exc
        return SaveResult(
            path=path,
            format_key=self.info.key,
            bytes_written=written,
            warnings=warnings,
        )
