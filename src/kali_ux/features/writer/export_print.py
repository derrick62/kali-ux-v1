"""Native PDF export (Cairo + PangoCairo) and GTK3 print/preview for Kali UX Writer."""

from __future__ import annotations

import html
import os
import tempfile
from pathlib import Path

from kali_ux.features.writer.adapters import AdapterError
from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    PageSetup,
    TextAlignment,
    WriterDocument,
)

A4_WIDTH_PT = 595.28
A4_HEIGHT_PT = 841.89
DEFAULT_MARGIN_PT = 56.0


def _load_pango_cairo():
    try:
        import cairo
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo
    except (ImportError, ValueError) as exc:
        raise AdapterError(
            "PDF export and printing require pycairo, Pango, and PangoCairo."
        ) from exc
    return cairo, Pango, PangoCairo


def _block_to_pango_markup(block: DocumentBlock, *, numbered_index: int = 1) -> str:
    prefix = ""
    if block.block_type == BlockType.BULLET_LIST:
        prefix = "• "
    elif block.block_type == BlockType.NUMBERED_LIST:
        prefix = f"{numbered_index}. "

    parts: list[str] = [html.escape(prefix)] if prefix else []
    for run in block.runs:
        text = html.escape(run.text)
        if not text:
            continue
        attrs: list[str] = []
        if run.style.bold:
            attrs.append('weight="bold"')
        if run.style.italic:
            attrs.append('style="italic"')
        if run.style.underline or run.style.link:
            attrs.append('underline="single"')
        if run.style.color:
            attrs.append(f'foreground="{html.escape(run.style.color, quote=True)}"')
        elif run.style.link:
            attrs.append('foreground="#1a73e8"')
        if run.style.font_size is not None:
            attrs.append(f'size="{int(run.style.font_size) * 1024}"')
        if attrs:
            parts.append(f'<span {" ".join(attrs)}>{text}</span>')
        else:
            parts.append(text)
    return "".join(parts) or " "


def _draw_header_and_footer(
    cr,
    *,
    page_num: int,
    width_pt: float,
    height_pt: float,
    page_setup: PageSetup,
    Pango,
    PangoCairo,
) -> None:
    usable_width = max(72.0, width_pt - page_setup.margin_left_pt - page_setup.margin_right_pt)
    small_font = Pango.FontDescription("Sans 8.5")

    if page_setup.header_text:
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(small_font)
        layout.set_width(int(usable_width * Pango.SCALE))
        layout.set_alignment(Pango.Alignment.RIGHT)
        layout.set_text(page_setup.header_text, -1)
        cr.set_source_rgb(0.45, 0.45, 0.45)
        cr.move_to(page_setup.margin_left_pt, max(16.0, page_setup.margin_top_pt * 0.45))
        PangoCairo.show_layout(cr, layout)

    footer_parts: list[str] = []
    if page_setup.footer_text:
        footer_parts.append(page_setup.footer_text)
    if page_setup.show_page_numbers:
        footer_parts.append(f"Page {page_num}")
    if footer_parts:
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(small_font)
        layout.set_width(int(usable_width * Pango.SCALE))
        layout.set_alignment(Pango.Alignment.CENTER)
        layout.set_text("   •   ".join(footer_parts), -1)
        cr.set_source_rgb(0.45, 0.45, 0.45)
        cr.move_to(
            page_setup.margin_left_pt,
            height_pt - max(24.0, page_setup.margin_bottom_pt * 0.55),
        )
        PangoCairo.show_layout(cr, layout)


def _draw_table_block(
    cr,
    rows: list[list[str]],
    *,
    x: float,
    y: float,
    usable_width: float,
    Pango,
    PangoCairo,
) -> float:
    """Draw a bordered table and return its total rendered height."""
    if not rows:
        return 0.0
    col_count = max(1, max(len(r) for r in rows))
    col_width = usable_width / col_count
    cell_pad = 5.0
    cur_y = y

    for r_idx, row in enumerate(rows):
        padded = list(row) + [""] * (col_count - len(row))
        layouts = []
        row_h = 18.0
        for cell in padded[:col_count]:
            layout = PangoCairo.create_layout(cr)
            layout.set_width(int(max(24.0, col_width - 2 * cell_pad) * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_font_description(
                Pango.FontDescription("Sans Bold 10" if r_idx == 0 else "Sans 10")
            )
            layout.set_text(cell, -1)
            _, logical = layout.get_pixel_extents()
            row_h = max(row_h, float(logical.height) + 2 * cell_pad)
            layouts.append(layout)

        if r_idx == 0:
            cr.set_source_rgb(0.93, 0.94, 0.96)
            cr.rectangle(x, cur_y, usable_width, row_h)
            cr.fill()

        cr.set_line_width(0.6)
        for c_idx, layout in enumerate(layouts):
            cx = x + c_idx * col_width
            cr.set_source_rgb(0.75, 0.77, 0.80)
            cr.rectangle(cx, cur_y, col_width, row_h)
            cr.stroke()
            cr.set_source_rgb(0.1, 0.1, 0.1)
            cr.move_to(cx + cell_pad, cur_y + cell_pad)
            PangoCairo.show_layout(cr, layout)

        cur_y += row_h
    return cur_y - y


def _render_document_pages(
    document: WriterDocument,
    *,
    width_pt: float,
    height_pt: float,
    page_setup: PageSetup,
    Pango,
    PangoCairo,
    cr,
) -> int:
    """Paginate and draw a WriterDocument onto a Cairo context; returns page count."""
    left_m = page_setup.margin_left_pt
    right_m = page_setup.margin_right_pt
    top_m = page_setup.margin_top_pt
    bottom_m = page_setup.margin_bottom_pt

    usable_width = max(72.0, width_pt - left_m - right_m)
    bottom_y = height_pt - bottom_m
    cursor_y = top_m
    page_count = 1
    numbered_idx = 1

    _draw_header_and_footer(
        cr,
        page_num=page_count,
        width_pt=width_pt,
        height_pt=height_pt,
        page_setup=page_setup,
        Pango=Pango,
        PangoCairo=PangoCairo,
    )

    def new_page() -> None:
        nonlocal cursor_y, page_count
        cr.show_page()
        cursor_y = top_m
        page_count += 1
        _draw_header_and_footer(
            cr,
            page_num=page_count,
            width_pt=width_pt,
            height_pt=height_pt,
            page_setup=page_setup,
            Pango=Pango,
            PangoCairo=PangoCairo,
        )

    for block in document.blocks:
        if block.block_type != BlockType.NUMBERED_LIST:
            numbered_idx = 1

        if block.block_type == BlockType.PAGE_BREAK:
            new_page()
            continue

        if block.block_type == BlockType.TABLE and block.table_rows:
            est_h = max(24.0, len(block.table_rows) * 22.0)
            if cursor_y + est_h > bottom_y and cursor_y > top_m:
                new_page()
            rendered_h = _draw_table_block(
                cr,
                block.table_rows,
                x=left_m,
                y=cursor_y + 4.0,
                usable_width=usable_width,
                Pango=Pango,
                PangoCairo=PangoCairo,
            )
            cursor_y += rendered_h + 10.0
            continue

        if block.block_type == BlockType.IMAGE and block.image_path:
            img_path = Path(block.image_path)
            if img_path.is_file():
                try:
                    import gi

                    gi.require_version("Gdk", "3.0")
                    gi.require_version("GdkPixbuf", "2.0")
                    from gi.repository import Gdk, GdkPixbuf

                    max_w = int(min(usable_width, block.image_width_px or usable_width))
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        str(img_path), max_w, int(bottom_y - top_m), True
                    )
                    img_h = float(pixbuf.get_height())
                    if cursor_y + img_h > bottom_y and cursor_y > top_m:
                        new_page()
                    cr.save()
                    Gdk.cairo_set_source_pixbuf(cr, pixbuf, left_m, cursor_y)
                    cr.paint()
                    cr.restore()
                    cursor_y += img_h + 10.0
                    continue
                except Exception:
                    pass

        layout = PangoCairo.create_layout(cr)
        indent_px = block.indent_level * 22.0 + (
            14.0 if block.block_type in {BlockType.BULLET_LIST, BlockType.NUMBERED_LIST} else 0.0
        )
        layout.set_width(int(max(72.0, usable_width - indent_px) * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)

        if block.alignment == TextAlignment.CENTER:
            layout.set_alignment(Pango.Alignment.CENTER)
        elif block.alignment == TextAlignment.RIGHT:
            layout.set_alignment(Pango.Alignment.RIGHT)
        else:
            layout.set_alignment(Pango.Alignment.LEFT)
            layout.set_justify(block.alignment == TextAlignment.JUSTIFY)

        font_desc = Pango.FontDescription("Sans 11")
        space_before = 2.0
        space_after = 6.0
        if block.block_type == BlockType.HEADING_1:
            font_desc = Pango.FontDescription("Sans Bold 20")
            space_before, space_after = 10.0, 8.0
        elif block.block_type == BlockType.HEADING_2:
            font_desc = Pango.FontDescription("Sans Bold 16")
            space_before, space_after = 8.0, 6.0
        elif block.block_type == BlockType.HEADING_3:
            font_desc = Pango.FontDescription("Sans Bold 13")
            space_before, space_after = 6.0, 4.0
        layout.set_font_description(font_desc)

        if block.block_type == BlockType.IMAGE:
            markup = html.escape(f"[Image: {block.image_alt or block.image_path or ''}]")
        else:
            markup = _block_to_pango_markup(block, numbered_index=numbered_idx)
            if block.block_type == BlockType.NUMBERED_LIST:
                numbered_idx += 1

        layout.set_markup(markup, -1)
        _, logical = layout.get_pixel_extents()
        block_height = float(logical.height)

        if cursor_y + space_before + block_height > bottom_y and cursor_y > top_m:
            new_page()

        cursor_y += space_before
        cr.set_source_rgb(0.1, 0.1, 0.1)
        cr.move_to(left_m + indent_px, cursor_y)
        PangoCairo.show_layout(cr, layout)
        cursor_y += block_height + space_after

    cr.show_page()
    return page_count


def export_document_to_pdf(
    document: WriterDocument,
    target_path: Path,
    *,
    width_pt: float | None = None,
    height_pt: float | None = None,
    margin_pt: float | None = None,
) -> tuple[int, int]:
    """Atomically render document to a PDF file; returns (bytes_written, page_count)."""
    cairo, Pango, PangoCairo = _load_pango_cairo()
    page_setup = document.page_setup
    ps_w, ps_h = page_setup.dimensions_pt()
    final_w = width_pt if width_pt is not None else ps_w
    final_h = height_pt if height_pt is not None else ps_h
    if margin_pt is not None:
        effective_setup = PageSetup(
            paper_size=page_setup.paper_size,
            orientation=page_setup.orientation,
            margin_top_pt=margin_pt,
            margin_bottom_pt=margin_pt,
            margin_left_pt=margin_pt,
            margin_right_pt=margin_pt,
            header_text=page_setup.header_text,
            footer_text=page_setup.footer_text,
            show_page_numbers=page_setup.show_page_numbers,
        )
    else:
        effective_setup = page_setup

    target = target_path.expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".pdf.tmp", dir=target.parent
    )
    temp_path = Path(temp_name)
    try:
        os.close(fd)
        surface = cairo.PDFSurface(str(temp_path), final_w, final_h)
        try:
            cr = cairo.Context(surface)
            pages = _render_document_pages(
                document,
                width_pt=final_w,
                height_pt=final_h,
                page_setup=effective_setup,
                Pango=Pango,
                PangoCairo=PangoCairo,
                cr=cr,
            )
        finally:
            surface.finish()
        size = temp_path.stat().st_size
        temp_path.replace(target)
        return size, pages
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        raise AdapterError(f"Could not export PDF to {target}: {exc}") from exc


def _run_gtk_print_operation(document: WriterDocument, parent_window, *, preview: bool) -> bool:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    _, Pango, PangoCairo = _load_pango_cairo()
    op = Gtk.PrintOperation()
    op.set_job_name(document.metadata.title or "Kali UX Writer Document")
    op.set_n_pages(1)

    def _on_draw_page(_operation, context, _page_nr):
        cr = context.get_cairo_context()
        _render_document_pages(
            document,
            width_pt=context.get_width(),
            height_pt=context.get_height(),
            page_setup=document.page_setup,
            Pango=Pango,
            PangoCairo=PangoCairo,
            cr=cr,
        )

    op.connect("draw-page", _on_draw_page)
    action = (
        Gtk.PrintOperationAction.PREVIEW
        if preview
        else Gtk.PrintOperationAction.PRINT_DIALOG
    )
    result = op.run(action, parent_window)
    return result == Gtk.PrintOperationResult.APPLY


def run_print_dialog(document: WriterDocument, parent_window) -> bool:
    """Open the native GTK3 print dialog and print document using PangoCairo."""
    return _run_gtk_print_operation(document, parent_window, preview=False)


def run_print_preview(document: WriterDocument, parent_window) -> bool:
    """Open the native GTK3 print preview for the document."""
    return _run_gtk_print_operation(document, parent_window, preview=True)
