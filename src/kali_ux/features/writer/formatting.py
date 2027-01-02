"""Rich-text GTK3 TextBuffer formatting, Find, and fast document sync for Kali UX Writer."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    TextAlignment,
    TextRun,
    TextStyle,
    WriterDocument,
)

PAGE_BREAK_MARKER = "──────── Page Break ────────"
FONT_SIZES_PT = (10, 11, 12, 14, 16, 18, 24, 32)
MAX_INDENT_LEVEL = 4
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_NUMBERED_PREFIX_RE = re.compile(r"^(\d+)\.\s+")


@dataclass(frozen=True)
class ActiveFormatState:
    """Snapshot of active formatting at the current cursor or selection start."""

    block_type: BlockType = BlockType.PARAGRAPH
    bold: bool = False
    italic: bool = False
    underline: bool = False
    font_size: int = 12
    alignment: TextAlignment = TextAlignment.LEFT
    indent_level: int = 0
    color: str | None = None


def inspect_active_formatting(text_buffer) -> ActiveFormatState:
    """Inspect active inline and block formatting at the cursor or selection start."""
    bounds = text_buffer.get_selection_bounds()
    if bounds:
        probe = bounds[0].copy()
    else:
        probe = text_buffer.get_iter_at_mark(text_buffer.get_insert())
        # When cursor is right after styled text (not at line start), probe previous char
        if not probe.starts_line():
            prev = probe.copy()
            prev.backward_char()
            if prev.get_tags():
                probe = prev

    line_start = probe.copy()
    line_start.set_line_offset(0)
    line_end = line_start.copy()
    if not line_end.ends_line():
        line_end.forward_to_line_end()
    line_text = text_buffer.get_text(line_start, line_end, False)

    inline_tags = {
        t.get_property("name") for t in probe.get_tags() if t.get_property("name")
    }
    line_tags = {
        t.get_property("name") for t in line_start.get_tags() if t.get_property("name")
    }
    combined = inline_tags | line_tags

    block_type = BlockType.PARAGRAPH
    if "heading_1" in combined:
        block_type = BlockType.HEADING_1
    elif "heading_2" in combined:
        block_type = BlockType.HEADING_2
    elif "heading_3" in combined:
        block_type = BlockType.HEADING_3
    elif line_text.startswith("• "):
        block_type = BlockType.BULLET_LIST
    elif _NUMBERED_PREFIX_RE.match(line_text) and "list_item" in combined:
        block_type = BlockType.NUMBERED_LIST

    alignment = TextAlignment.LEFT
    for candidate in (TextAlignment.CENTER, TextAlignment.RIGHT, TextAlignment.JUSTIFY):
        if f"align_{candidate.value}" in combined:
            alignment = candidate
            break

    indent_level = 0
    font_size = 12
    color: str | None = None
    for name in combined:
        if name.startswith("indent_") and name[7:].isdigit():
            indent_level = max(indent_level, int(name[7:]))
        elif name.startswith("size_") and name[5:].isdigit():
            font_size = int(name[5:])
        elif name.startswith("color_"):
            color = name[6:]

    return ActiveFormatState(
        block_type=block_type,
        bold="bold" in inline_tags,
        italic="italic" in inline_tags,
        underline="underline" in inline_tags,
        font_size=font_size,
        alignment=alignment,
        indent_level=indent_level,
        color=color,
    )


def _sanitize_link(url: str) -> str | None:
    cleaned = url.strip()
    if cleaned.lower().startswith(("http://", "https://", "mailto:", "#")):
        return cleaned
    return None


def configure_writer_tags(text_buffer, Gtk, Pango) -> None:
    """Ensure all core block and inline TextTags exist on text_buffer."""
    table = text_buffer.get_tag_table()
    if table.lookup("bold") is None:
        text_buffer.create_tag("bold", weight=Pango.Weight.BOLD)
    if table.lookup("italic") is None:
        text_buffer.create_tag("italic", style=Pango.Style.ITALIC)
    if table.lookup("underline") is None:
        text_buffer.create_tag("underline", underline=Pango.Underline.SINGLE)

    if table.lookup("heading_1") is None:
        text_buffer.create_tag(
            "heading_1",
            weight=Pango.Weight.BOLD,
            scale=1.75,
            pixels_above_lines=14,
            pixels_below_lines=6,
        )
    if table.lookup("heading_2") is None:
        text_buffer.create_tag(
            "heading_2",
            weight=Pango.Weight.BOLD,
            scale=1.4,
            pixels_above_lines=12,
            pixels_below_lines=4,
        )
    if table.lookup("heading_3") is None:
        text_buffer.create_tag(
            "heading_3",
            weight=Pango.Weight.SEMIBOLD,
            scale=1.18,
            pixels_above_lines=8,
            pixels_below_lines=2,
        )
    if table.lookup("list_item") is None:
        text_buffer.create_tag("list_item", left_margin=24, indent=-12)

    align_map = {
        "align_left": Gtk.Justification.LEFT,
        "align_center": Gtk.Justification.CENTER,
        "align_right": Gtk.Justification.RIGHT,
        "align_justify": Gtk.Justification.FILL,
    }
    for name, justification in align_map.items():
        if table.lookup(name) is None:
            text_buffer.create_tag(name, justification=justification)

    for level in range(1, MAX_INDENT_LEVEL + 1):
        name = f"indent_{level}"
        if table.lookup(name) is None:
            text_buffer.create_tag(name, left_margin=level * 28)

    for pt in FONT_SIZES_PT:
        name = f"size_{pt}"
        if table.lookup(name) is None:
            text_buffer.create_tag(name, size_points=float(pt))


def _ensure_size_tag(text_buffer, pt: int) -> str:
    clamped = max(8, min(72, int(pt)))
    name = f"size_{clamped}"
    if text_buffer.get_tag_table().lookup(name) is None:
        text_buffer.create_tag(name, size_points=float(clamped))
    return name


def _ensure_color_tag(text_buffer, hex_color: str) -> str | None:
    cleaned = hex_color.strip().lower()
    if not _HEX_COLOR_RE.fullmatch(cleaned):
        return None
    name = f"color_{cleaned}"
    if text_buffer.get_tag_table().lookup(name) is None:
        text_buffer.create_tag(name, foreground=cleaned)
    return name


def _ensure_link_tag(text_buffer, url: str, Pango) -> str | None:
    safe = _sanitize_link(url)
    if safe is None:
        return None
    name = f"link:{safe}"
    if text_buffer.get_tag_table().lookup(name) is None:
        text_buffer.create_tag(
            name,
            foreground="#1a73e8",
            underline=Pango.Underline.SINGLE,
        )
    return name


def _line_bounds_for_selection(text_buffer):
    bounds = text_buffer.get_selection_bounds()
    if bounds:
        start, end = bounds
    else:
        cursor = text_buffer.get_iter_at_mark(text_buffer.get_insert())
        start, end = cursor.copy(), cursor.copy()
    start.set_line_offset(0)
    if not end.ends_line():
        end.forward_to_line_end()
    return start, end


def apply_block_style(text_buffer, block_type: BlockType, Gtk, Pango) -> None:
    """Apply a block-level style (paragraph, heading, or list) to the active line/selection."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    start, end = _line_bounds_for_selection(text_buffer)
    start_line = start.get_line()
    end_line = end.get_line()

    for offset_idx, line_idx in enumerate(range(start_line, end_line + 1), start=1):
        ls = text_buffer.get_iter_at_line(line_idx)
        le = ls.copy()
        if not le.ends_line():
            le.forward_to_line_end()

        for old_tag in ("heading_1", "heading_2", "heading_3", "list_item"):
            text_buffer.remove_tag_by_name(old_tag, ls, le)

        line_text = text_buffer.get_text(ls, le, False)
        # Strip existing list prefixes before applying new block style
        if line_text.startswith("• "):
            del_end = ls.copy()
            del_end.forward_chars(2)
            text_buffer.delete(ls, del_end)
            ls = text_buffer.get_iter_at_line(line_idx)
            le = ls.copy()
            if not le.ends_line():
                le.forward_to_line_end()
        else:
            m = _NUMBERED_PREFIX_RE.match(line_text)
            if m:
                del_end = ls.copy()
                del_end.forward_chars(len(m.group(0)))
                text_buffer.delete(ls, del_end)
                ls = text_buffer.get_iter_at_line(line_idx)
                le = ls.copy()
                if not le.ends_line():
                    le.forward_to_line_end()

        if block_type in {BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3}:
            text_buffer.apply_tag_by_name(block_type.value, ls, le)
        elif block_type == BlockType.BULLET_LIST:
            text_buffer.insert(ls, "• ")
            ls = text_buffer.get_iter_at_line(line_idx)
            le = ls.copy()
            if not le.ends_line():
                le.forward_to_line_end()
            text_buffer.apply_tag_by_name("list_item", ls, le)
        elif block_type == BlockType.NUMBERED_LIST:
            text_buffer.insert(ls, f"{offset_idx}. ")
            ls = text_buffer.get_iter_at_line(line_idx)
            le = ls.copy()
            if not le.ends_line():
                le.forward_to_line_end()
            text_buffer.apply_tag_by_name("list_item", ls, le)


def apply_alignment(text_buffer, alignment: TextAlignment, Gtk, Pango) -> None:
    """Set paragraph alignment on the current line or selected lines."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    start, end = _line_bounds_for_selection(text_buffer)
    for name in ("align_left", "align_center", "align_right", "align_justify"):
        text_buffer.remove_tag_by_name(name, start, end)
    text_buffer.apply_tag_by_name(f"align_{alignment.value}", start, end)


def adjust_indent(text_buffer, delta: int, Gtk, Pango) -> int:
    """Increase or decrease paragraph indentation level (clamped 0..MAX_INDENT_LEVEL)."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    start, end = _line_bounds_for_selection(text_buffer)
    current = 0
    for tag in start.get_tags():
        name = tag.get_property("name") or ""
        if name.startswith("indent_") and name[7:].isdigit():
            current = max(current, int(name[7:]))
    target = max(0, min(MAX_INDENT_LEVEL, current + delta))
    for lvl in range(1, MAX_INDENT_LEVEL + 1):
        text_buffer.remove_tag_by_name(f"indent_{lvl}", start, end)
    if target > 0:
        text_buffer.apply_tag_by_name(f"indent_{target}", start, end)
    return target


def apply_font_size(text_buffer, size_pt: int, Gtk, Pango) -> bool:
    """Apply a font size in points to the active selection."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    bounds = text_buffer.get_selection_bounds()
    if not bounds:
        return False
    start, end = bounds
    # Remove any existing size_* tags on the selection
    table = text_buffer.get_tag_table()
    existing_size_tags: list[str] = []

    def _collect(tag, _data=None):
        name = tag.get_property("name") or ""
        if name.startswith("size_"):
            existing_size_tags.append(name)

    table.foreach(_collect, None)
    for name in existing_size_tags:
        text_buffer.remove_tag_by_name(name, start, end)

    tag_name = _ensure_size_tag(text_buffer, size_pt)
    text_buffer.apply_tag_by_name(tag_name, start, end)
    return True


def apply_text_color(text_buffer, hex_color: str, Gtk, Pango) -> bool:
    """Apply a hex foreground color (#rrggbb) to the active selection."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    bounds = text_buffer.get_selection_bounds()
    if not bounds:
        return False
    tag_name = _ensure_color_tag(text_buffer, hex_color)
    if tag_name is None:
        return False
    start, end = bounds
    table = text_buffer.get_tag_table()
    existing_color_tags: list[str] = []

    def _collect(tag, _data=None):
        name = tag.get_property("name") or ""
        if name.startswith("color_"):
            existing_color_tags.append(name)

    table.foreach(_collect, None)
    for name in existing_color_tags:
        text_buffer.remove_tag_by_name(name, start, end)

    text_buffer.apply_tag_by_name(tag_name, start, end)
    return True


def insert_hyperlink(text_buffer, label: str, url: str, Gtk, Pango) -> bool:
    """Insert or wrap selected text with a sanitized hyperlink."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    tag_name = _ensure_link_tag(text_buffer, url, Pango)
    if tag_name is None:
        return False
    display = label.strip() or url.strip()
    bounds = text_buffer.get_selection_bounds()
    if bounds:
        start, end = bounds
        start_off = start.get_offset()
        text_buffer.delete(start, end)
        ins = text_buffer.get_iter_at_offset(start_off)
    else:
        ins = text_buffer.get_iter_at_mark(text_buffer.get_insert())
        start_off = ins.get_offset()
    text_buffer.insert(ins, display)
    s_it = text_buffer.get_iter_at_offset(start_off)
    e_it = text_buffer.get_iter_at_offset(start_off + len(display))
    text_buffer.apply_tag_by_name(tag_name, s_it, e_it)
    return True


def insert_page_break(text_buffer) -> None:
    """Insert a page break block at the current cursor position."""
    ins = text_buffer.get_iter_at_mark(text_buffer.get_insert())
    prefix = "" if ins.starts_line() else "\n"
    text_buffer.insert(ins, f"{prefix}{PAGE_BREAK_MARKER}\n")


def insert_table(text_buffer, rows: int = 3, cols: int = 3) -> None:
    """Insert an editable pipe-delimited table block at the cursor."""
    r = max(1, min(20, int(rows)))
    c = max(1, min(10, int(cols)))
    header = "| " + " | ".join(f"Column {i + 1}" for i in range(c)) + " |"
    body = ["| " + " | ".join("" for _ in range(c)) + " |" for _ in range(r - 1)]
    table_text = "\n".join([header, *body])
    ins = text_buffer.get_iter_at_mark(text_buffer.get_insert())
    prefix = "" if ins.starts_line() else "\n"
    text_buffer.insert(ins, f"{prefix}{table_text}\n")


def find_matches(
    text_buffer,
    query: str,
    *,
    case_sensitive: bool = False,
) -> list[tuple[int, int]]:
    """Return all (start_offset, end_offset) occurrences of query in text_buffer."""
    if not query:
        return []
    start, end = text_buffer.get_bounds()
    haystack = text_buffer.get_text(start, end, False)
    needle = query if case_sensitive else query.lower()
    source = haystack if case_sensitive else haystack.lower()
    matches: list[tuple[int, int]] = []
    pos = 0
    step = len(needle)
    while True:
        idx = source.find(needle, pos)
        if idx == -1:
            break
        matches.append((idx, idx + step))
        pos = idx + step
    return matches


def load_rich_document_into_buffer(
    document: WriterDocument,
    text_buffer,
    Gtk,
    Pango,
    GdkPixbuf,
) -> None:
    """Render a full WriterDocument (including alignment, indent, colors, sizes, links) into Gtk.TextBuffer."""
    configure_writer_tags(text_buffer, Gtk, Pango)
    text_buffer.set_text("")
    end_iter = text_buffer.get_end_iter()

    numbered_idx = 1
    for idx, block in enumerate(document.blocks):
        if idx > 0:
            text_buffer.insert(end_iter, "\n")
            end_iter = text_buffer.get_end_iter()

        if block.block_type != BlockType.NUMBERED_LIST:
            numbered_idx = 1

        line_start_offset = end_iter.get_offset()
        if block.block_type == BlockType.PAGE_BREAK:
            text_buffer.insert(end_iter, PAGE_BREAK_MARKER)
            end_iter = text_buffer.get_end_iter()
            continue

        if block.block_type == BlockType.TABLE and block.table_rows:
            table_lines = ["| " + " | ".join(row) + " |" for row in block.table_rows]
            text_buffer.insert(end_iter, "\n".join(table_lines))
            end_iter = text_buffer.get_end_iter()
            continue

        if block.block_type == BlockType.IMAGE and block.image_path:
            img_path = Path(block.image_path)
            if img_path.is_file():
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(img_path), 480, 320, True)
                    text_buffer.insert_pixbuf(end_iter, pixbuf)
                    end_iter = text_buffer.get_end_iter()
                    continue
                except Exception:
                    pass
            text_buffer.insert(end_iter, f"[Image: {block.image_alt or block.image_path}]")
            end_iter = text_buffer.get_end_iter()
            continue

        if block.block_type == BlockType.BULLET_LIST:
            text_buffer.insert(end_iter, "• ")
            end_iter = text_buffer.get_end_iter()
        elif block.block_type == BlockType.NUMBERED_LIST:
            text_buffer.insert(end_iter, f"{numbered_idx}. ")
            numbered_idx += 1
            end_iter = text_buffer.get_end_iter()

        for run in block.runs:
            run_start_offset = end_iter.get_offset()
            text_buffer.insert(end_iter, run.text)
            end_iter = text_buffer.get_end_iter()
            run_start = text_buffer.get_iter_at_offset(run_start_offset)
            if run.style.bold:
                text_buffer.apply_tag_by_name("bold", run_start, end_iter)
            if run.style.italic:
                text_buffer.apply_tag_by_name("italic", run_start, end_iter)
            if run.style.underline:
                text_buffer.apply_tag_by_name("underline", run_start, end_iter)
            if run.style.font_size is not None:
                size_tag = _ensure_size_tag(text_buffer, run.style.font_size)
                text_buffer.apply_tag_by_name(size_tag, run_start, end_iter)
            if run.style.color is not None:
                color_tag = _ensure_color_tag(text_buffer, run.style.color)
                if color_tag is not None:
                    text_buffer.apply_tag_by_name(color_tag, run_start, end_iter)
            if run.style.link is not None:
                link_tag = _ensure_link_tag(text_buffer, run.style.link, Pango)
                if link_tag is not None:
                    text_buffer.apply_tag_by_name(link_tag, run_start, end_iter)

        line_start = text_buffer.get_iter_at_offset(line_start_offset)
        if block.block_type in {BlockType.HEADING_1, BlockType.HEADING_2, BlockType.HEADING_3}:
            text_buffer.apply_tag_by_name(block.block_type.value, line_start, end_iter)
        elif block.block_type in {BlockType.BULLET_LIST, BlockType.NUMBERED_LIST}:
            text_buffer.apply_tag_by_name("list_item", line_start, end_iter)

        if block.alignment != TextAlignment.LEFT:
            text_buffer.apply_tag_by_name(f"align_{block.alignment.value}", line_start, end_iter)
        if block.indent_level > 0:
            lvl = min(MAX_INDENT_LEVEL, int(block.indent_level))
            text_buffer.apply_tag_by_name(f"indent_{lvl}", line_start, end_iter)


def extract_rich_document_from_buffer(
    text_buffer,
    title: str = "Untitled Document",
) -> WriterDocument:
    """Fast Gtk.TextBuffer -> WriterDocument extraction preserving full MVP formatting."""
    blocks: list[DocumentBlock] = []
    line_count = text_buffer.get_line_count()

    for line_idx in range(line_count):
        line_start = text_buffer.get_iter_at_line(line_idx)
        line_end = line_start.copy()
        if not line_end.ends_line():
            line_end.forward_to_line_end()

        line_text = text_buffer.get_text(line_start, line_end, False)
        start_tags = {
            tag.get_property("name")
            for tag in line_start.get_tags()
            if tag.get_property("name")
        }

        if line_text == PAGE_BREAK_MARKER:
            blocks.append(DocumentBlock(BlockType.PAGE_BREAK))
            continue

        if line_text.startswith("|") and line_text.endswith("|") and line_text.count("|") >= 2:
            cells = [cell.strip() for cell in line_text.strip("|").split("|")]
            if blocks and blocks[-1].block_type == BlockType.TABLE:
                blocks[-1].table_rows.append(cells)
            else:
                blocks.append(DocumentBlock(BlockType.TABLE, table_rows=[cells]))
            continue

        alignment = TextAlignment.LEFT
        for candidate in (TextAlignment.CENTER, TextAlignment.RIGHT, TextAlignment.JUSTIFY):
            if f"align_{candidate.value}" in start_tags:
                alignment = candidate
                break

        indent_level = 0
        for tname in start_tags:
            if tname.startswith("indent_") and tname[7:].isdigit():
                indent_level = max(indent_level, int(tname[7:]))

        block_type = BlockType.PARAGRAPH
        iter_pos = line_start.copy()
        if "heading_1" in start_tags:
            block_type = BlockType.HEADING_1
        elif "heading_2" in start_tags:
            block_type = BlockType.HEADING_2
        elif "heading_3" in start_tags:
            block_type = BlockType.HEADING_3
        elif line_text.startswith("• "):
            block_type = BlockType.BULLET_LIST
            iter_pos.forward_chars(2)
        else:
            num_match = _NUMBERED_PREFIX_RE.match(line_text)
            if num_match and "list_item" in start_tags:
                block_type = BlockType.NUMBERED_LIST
                iter_pos.forward_chars(len(num_match.group(0)))

        runs: list[TextRun] = []
        if iter_pos.compare(line_end) >= 0:
            runs.append(TextRun(""))
        else:
            while iter_pos.compare(line_end) < 0:
                next_pos = iter_pos.copy()
                if not next_pos.forward_to_tag_toggle(None) or next_pos.compare(line_end) > 0:
                    next_pos = line_end.copy()
                if next_pos.compare(iter_pos) <= 0:
                    break
                segment = text_buffer.get_text(iter_pos, next_pos, False)
                seg_tags = {
                    t.get_property("name")
                    for t in iter_pos.get_tags()
                    if t.get_property("name")
                }
                font_size: int | None = None
                color: str | None = None
                link: str | None = None
                for tn in seg_tags:
                    if tn.startswith("size_") and tn[5:].isdigit():
                        font_size = int(tn[5:])
                    elif tn.startswith("color_"):
                        color = tn[6:]
                    elif tn.startswith("link:"):
                        link = tn[5:]
                style = TextStyle(
                    bold="bold" in seg_tags,
                    italic="italic" in seg_tags,
                    underline=("underline" in seg_tags) and (link is None),
                    font_size=font_size,
                    color=color,
                    link=link,
                )
                if runs and runs[-1].style == style:
                    runs[-1].text += segment
                else:
                    runs.append(TextRun(segment, style))
                iter_pos = next_pos

        blocks.append(
            DocumentBlock(
                block_type=block_type,
                runs=runs or [TextRun("")],
                alignment=alignment,
                indent_level=indent_level,
            )
        )

    doc = WriterDocument(blocks=blocks or [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])])
    doc.metadata.title = title
    return doc
