"""Isolated stdlib-only OOXML (.docx) format adapter for Kali UX Writer."""

from __future__ import annotations

import os
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from kali_ux.features.writer.adapters import (
    AdapterError,
    AdapterWarning,
    FormatInfo,
    LoadResult,
    SaveResult,
    _sanitize_css_color,
    _sanitize_link,
)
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

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"

_NS = {"w": W_NS, "r": R_NS, "dc": DC_NS}
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f'<Relationships xmlns="{REL_NS}">\n'
    '  <Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>\n'
    '  <Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
    'Target="docProps/core.xml"/>\n'
    "</Relationships>\n"
)


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _r(tag: str) -> str:
    return f"{{{R_NS}}}{tag}"


def _extract_run_style(rpr: ET.Element | None, link: str | None = None) -> TextStyle:
    if rpr is None:
        return TextStyle(link=link)
    bold = False
    b_el = rpr.find("w:b", _NS)
    if b_el is not None and b_el.attrib.get(_w("val"), "true").lower() not in ("0", "false"):
        bold = True
    italic = False
    i_el = rpr.find("w:i", _NS)
    if i_el is not None and i_el.attrib.get(_w("val"), "true").lower() not in ("0", "false"):
        italic = True
    underline = False
    u_el = rpr.find("w:u", _NS)
    if u_el is not None and u_el.attrib.get(_w("val"), "single").lower() != "none":
        underline = True

    font_size: int | None = None
    sz_el = rpr.find("w:sz", _NS)
    if sz_el is not None:
        raw_sz = sz_el.attrib.get(_w("val"), "")
        if raw_sz.isdigit():
            font_size = max(8, int(raw_sz) // 2)

    color: str | None = None
    color_el = rpr.find("w:color", _NS)
    if color_el is not None:
        raw_col = color_el.attrib.get(_w("val"), "")
        if raw_col and raw_col.lower() != "auto":
            color = _sanitize_css_color(f"#{raw_col.lstrip('#')}")

    return TextStyle(
        bold=bold,
        italic=italic,
        underline=underline and (link is None),
        font_size=font_size,
        color=color,
        link=link,
    )


def _parse_paragraph(
    p_el: ET.Element,
    rels: dict[str, str],
    warnings: list[AdapterWarning],
    seen_warn_codes: set[str],
) -> list[DocumentBlock]:
    """Parse a <w:p> element into one or more DocumentBlocks (splitting page breaks)."""
    ppr = p_el.find("w:pPr", _NS)
    block_type = BlockType.PARAGRAPH
    alignment = TextAlignment.LEFT
    indent_level = 0

    if ppr is not None:
        pstyle = ppr.find("w:pStyle", _NS)
        if pstyle is not None:
            val = (pstyle.attrib.get(_w("val")) or "").lower()
            if val in ("heading1", "heading 1", "title"):
                block_type = BlockType.HEADING_1
            elif val in ("heading2", "heading 2"):
                block_type = BlockType.HEADING_2
            elif val in ("heading3", "heading 3"):
                block_type = BlockType.HEADING_3
            elif "bullet" in val:
                block_type = BlockType.BULLET_LIST
            elif "number" in val:
                block_type = BlockType.NUMBERED_LIST

        numpr = ppr.find("w:numPr", _NS)
        if numpr is not None and block_type == BlockType.PARAGRAPH:
            num_id_el = numpr.find("w:numId", _NS)
            num_id = num_id_el.attrib.get(_w("val"), "1") if num_id_el is not None else "1"
            block_type = BlockType.NUMBERED_LIST if num_id == "2" else BlockType.BULLET_LIST

        jc = ppr.find("w:jc", _NS)
        if jc is not None:
            jval = (jc.attrib.get(_w("val")) or "").lower()
            if jval == "center":
                alignment = TextAlignment.CENTER
            elif jval == "right":
                alignment = TextAlignment.RIGHT
            elif jval == "both":
                alignment = TextAlignment.JUSTIFY

        ind = ppr.find("w:ind", _NS)
        if ind is not None:
            left_twips = ind.attrib.get(_w("left"), "")
            if left_twips.isdigit():
                indent_level = min(4, int(left_twips) // 720)

    runs: list[TextRun] = []
    has_page_break = False

    def _warn_once(code: str, msg: str) -> None:
        if code not in seen_warn_codes:
            seen_warn_codes.add(code)
            warnings.append(AdapterWarning(code=code, message=msg))

    def _consume_run(r_el: ET.Element, link: str | None = None) -> None:
        nonlocal has_page_break
        style = _extract_run_style(r_el.find("w:rPr", _NS), link=link)
        for child in r_el:
            local = child.tag.rsplit("}", 1)[-1]
            if local == "t" and child.text:
                runs.append(TextRun(child.text, style))
            elif local == "tab":
                runs.append(TextRun("\t", style))
            elif local == "br":
                if child.attrib.get(_w("type")) == "page":
                    has_page_break = True
                else:
                    runs.append(TextRun(" ", style))
            elif local == "drawing":
                _warn_once(
                    "docx_drawing_unsupported",
                    "Floating Word drawings/shapes were detected and are not editable natively; use LibreOffice for full layout fidelity.",
                )
            elif local == "commentReference":
                _warn_once(
                    "docx_comments_unsupported",
                    "Word comments were detected in this document and are not displayed in Writer.",
                )
            elif local == "fldChar":
                _warn_once(
                    "docx_fields_unsupported",
                    "Complex Word fields were detected and may not update automatically in Writer.",
                )

    for child in p_el:
        local = child.tag.rsplit("}", 1)[-1]
        if local == "r":
            _consume_run(child)
        elif local == "hyperlink":
            rid = child.attrib.get(_r("id"), "")
            href = _sanitize_link(rels.get(rid))
            for sub in child.findall("w:r", _NS):
                _consume_run(sub, link=href)
        elif local == "ins":
            _warn_once(
                "docx_tracked_changes",
                "Tracked changes (insertions/deletions) were detected; inserted text was kept as normal text.",
            )
            for sub in child.findall("w:r", _NS):
                _consume_run(sub)
        elif local == "del":
            _warn_once(
                "docx_tracked_changes",
                "Tracked changes (insertions/deletions) were detected; deleted text was omitted.",
            )
        elif local == "commentRangeStart":
            _warn_once(
                "docx_comments_unsupported",
                "Word comments were detected in this document and are not displayed in Writer.",
            )

    result: list[DocumentBlock] = []
    if runs or not has_page_break:
        result.append(
            DocumentBlock(
                block_type=block_type,
                runs=runs or [TextRun("")],
                alignment=alignment,
                indent_level=indent_level,
            )
        )
    if has_page_break:
        result.append(DocumentBlock(BlockType.PAGE_BREAK))
    return result


class DocxAdapter:
    """Isolated stdlib-only OpenXML (.docx) document adapter."""

    info = FormatInfo(
        key="docx",
        display_name="Word Document",
        extensions=(".docx",),
        mime_types=(_DOCX_MIME,),
        supports_rich_text=True,
        supports_images=False,
    )

    def check_export_warnings(self, document: WriterDocument) -> list[AdapterWarning]:
        warnings: list[AdapterWarning] = []
        if any(b.block_type == BlockType.IMAGE for b in document.blocks):
            warnings.append(
                AdapterWarning(
                    code="docx_image_placeholder",
                    message=(
                        "Inline images are exported as descriptive text placeholders in .docx "
                        "until binary media embedding is enabled."
                    ),
                )
            )
        return warnings

    def load(self, path: Path) -> LoadResult:
        warnings: list[AdapterWarning] = []
        seen_warn_codes: set[str] = set()
        try:
            with zipfile.ZipFile(path, "r") as archive:
                names = set(archive.namelist())
                if "word/document.xml" not in names:
                    raise AdapterError(f"'{path.name}' is missing word/document.xml.")
                doc_xml = archive.read("word/document.xml")

                rels: dict[str, str] = {}
                if "word/_rels/document.xml.rels" in names:
                    rel_root = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
                    for rel_el in rel_root:
                        rid = rel_el.attrib.get("Id")
                        target = rel_el.attrib.get("Target")
                        if rid and target:
                            rels[rid] = target

                metadata = DocumentMetadata(title=path.stem or "Untitled Document")
                if "docProps/core.xml" in names:
                    core_root = ET.fromstring(archive.read("docProps/core.xml"))
                    t_el = core_root.find(".//dc:title", _NS)
                    if t_el is not None and t_el.text:
                        metadata.title = t_el.text
                    a_el = core_root.find(".//dc:creator", _NS)
                    if a_el is not None and a_el.text:
                        metadata.author = a_el.text
                    s_el = core_root.find(".//dc:subject", _NS)
                    if s_el is not None and s_el.text:
                        metadata.subject = s_el.text

                page_setup = PageSetup()
                for h_name in sorted(n for n in names if n.startswith("word/header") and n.endswith(".xml")):
                    h_root = ET.fromstring(archive.read(h_name))
                    h_text = " ".join(t.text for t in h_root.findall(".//w:t", _NS) if t.text).strip()
                    if h_text:
                        page_setup.header_text = h_text
                        break
                for f_name in sorted(n for n in names if n.startswith("word/footer") and n.endswith(".xml")):
                    f_root = ET.fromstring(archive.read(f_name))
                    f_text = " ".join(t.text for t in f_root.findall(".//w:t", _NS) if t.text).strip()
                    if f_text:
                        page_setup.footer_text = f_text
                        break
        except AdapterError:
            raise
        except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
            raise AdapterError(f"Could not read DOCX file {path}: {exc}") from exc

        try:
            root = ET.fromstring(doc_xml)
        except ET.ParseError as exc:
            raise AdapterError(f"Malformed word/document.xml in {path}: {exc}") from exc

        body = root.find("w:body", _NS)
        blocks: list[DocumentBlock] = []
        if body is not None:
            for child in body:
                local = child.tag.rsplit("}", 1)[-1]
                if local == "p":
                    blocks.extend(_parse_paragraph(child, rels, warnings, seen_warn_codes))
                elif local == "tbl":
                    rows: list[list[str]] = []
                    for tr in child.findall("w:tr", _NS):
                        row_cells: list[str] = []
                        for tc in tr.findall("w:tc", _NS):
                            cell_text = " ".join(
                                t.text for t in tc.findall(".//w:t", _NS) if t.text
                            ).strip()
                            row_cells.append(cell_text)
                        if row_cells:
                            rows.append(row_cells)
                    if rows:
                        blocks.append(DocumentBlock(BlockType.TABLE, table_rows=rows))
                elif local == "sectPr":
                    pg_sz = child.find("w:pgSz", _NS)
                    if pg_sz is not None:
                        if pg_sz.attrib.get(_w("orient")) == "landscape":
                            page_setup.orientation = "landscape"
                        w_twips = pg_sz.attrib.get(_w("w"), "")
                        if w_twips.isdigit():
                            w_pt = int(w_twips) / 20.0
                            if abs(w_pt - 612.0) < 10.0 or abs(w_pt - 792.0) < 10.0:
                                page_setup.paper_size = "Letter"
                    pg_mar = child.find("w:pgMar", _NS)
                    if pg_mar is not None:
                        for attr, field_name in (
                            ("top", "margin_top_pt"),
                            ("bottom", "margin_bottom_pt"),
                            ("left", "margin_left_pt"),
                            ("right", "margin_right_pt"),
                        ):
                            raw_m = pg_mar.attrib.get(_w(attr), "")
                            if raw_m.isdigit():
                                setattr(page_setup, field_name, int(raw_m) / 20.0)

        if not blocks:
            blocks = [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
        doc = WriterDocument(blocks=blocks, metadata=metadata, page_setup=page_setup)
        return LoadResult(document=doc, format_key=self.info.key, warnings=warnings)

    def save(self, document: WriterDocument, path: Path) -> SaveResult:
        warnings = self.check_export_warnings(document)
        ET.register_namespace("w", W_NS)
        ET.register_namespace("r", R_NS)

        doc_el = ET.Element(_w("document"))
        body = ET.SubElement(doc_el, _w("body"))

        doc_rels: list[tuple[str, str, str, bool]] = []
        next_rid = 1

        def add_rel(rel_type: str, target: str, *, external: bool = False) -> str:
            nonlocal next_rid
            rid = f"rId{next_rid}"
            next_rid += 1
            doc_rels.append((rid, rel_type, target, external))
            return rid

        def append_styled_run(parent: ET.Element, text: str, style: TextStyle, *, heading_pt: int | None = None) -> None:
            r_el = ET.SubElement(parent, _w("r"))
            rpr = ET.SubElement(r_el, _w("rPr"))
            if style.bold or heading_pt is not None:
                ET.SubElement(rpr, _w("b"))
            if style.italic:
                ET.SubElement(rpr, _w("i"))
            if style.underline or style.link:
                ET.SubElement(rpr, _w("u"), {_w("val"): "single"})
            pt = style.font_size or heading_pt
            if pt is not None:
                ET.SubElement(rpr, _w("sz"), {_w("val"): str(int(pt) * 2)})
            safe_color = _sanitize_css_color(style.color)
            if safe_color:
                ET.SubElement(rpr, _w("color"), {_w("val"): safe_color.lstrip("#")})
            elif style.link:
                ET.SubElement(rpr, _w("color"), {_w("val"): "1a73e8"})
            t_el = ET.SubElement(r_el, _w("t"))
            if text.startswith(" ") or text.endswith(" "):
                t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t_el.text = text

        for block in document.blocks:
            if block.block_type == BlockType.PAGE_BREAK:
                p_el = ET.SubElement(body, _w("p"))
                r_el = ET.SubElement(p_el, _w("r"))
                ET.SubElement(r_el, _w("br"), {_w("type"): "page"})
                continue

            if block.block_type == BlockType.TABLE and block.table_rows:
                tbl = ET.SubElement(body, _w("tbl"))
                for row in block.table_rows:
                    tr = ET.SubElement(tbl, _w("tr"))
                    for cell in row:
                        tc = ET.SubElement(tr, _w("tc"))
                        p_cell = ET.SubElement(tc, _w("p"))
                        append_styled_run(p_cell, cell, TextStyle())
                continue

            p_el = ET.SubElement(body, _w("p"))
            ppr = ET.SubElement(p_el, _w("pPr"))

            heading_pt: int | None = None
            if block.block_type == BlockType.HEADING_1:
                ET.SubElement(ppr, _w("pStyle"), {_w("val"): "Heading1"})
                heading_pt = 20
            elif block.block_type == BlockType.HEADING_2:
                ET.SubElement(ppr, _w("pStyle"), {_w("val"): "Heading2"})
                heading_pt = 16
            elif block.block_type == BlockType.HEADING_3:
                ET.SubElement(ppr, _w("pStyle"), {_w("val"): "Heading3"})
                heading_pt = 13
            elif block.block_type == BlockType.BULLET_LIST:
                ET.SubElement(ppr, _w("pStyle"), {_w("val"): "ListBullet"})
            elif block.block_type == BlockType.NUMBERED_LIST:
                ET.SubElement(ppr, _w("pStyle"), {_w("val"): "ListNumber"})

            if block.alignment != TextAlignment.LEFT:
                jc_val = "both" if block.alignment == TextAlignment.JUSTIFY else block.alignment.value
                ET.SubElement(ppr, _w("jc"), {_w("val"): jc_val})
            if block.indent_level > 0:
                ET.SubElement(ppr, _w("ind"), {_w("left"): str(block.indent_level * 720)})

            if block.block_type == BlockType.IMAGE:
                append_styled_run(
                    p_el,
                    f"[Image: {block.image_alt or block.image_path or ''}]",
                    TextStyle(italic=True),
                )
                continue

            for run in block.runs:
                if not run.text:
                    continue
                safe_link = _sanitize_link(run.style.link)
                if safe_link:
                    rid = add_rel(
                        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                        safe_link,
                        external=True,
                    )
                    hl = ET.SubElement(p_el, _w("hyperlink"), {_r("id"): rid})
                    append_styled_run(hl, run.text, run.style, heading_pt=heading_pt)
                else:
                    append_styled_run(p_el, run.text, run.style, heading_pt=heading_pt)

        # Section properties (page size, orientation, margins, optional header/footer)
        sect_pr = ET.SubElement(body, _w("sectPr"))
        ps = document.page_setup
        w_pt, h_pt = ps.dimensions_pt()
        pg_sz_attrs = {_w("w"): str(int(round(w_pt * 20))), _w("h"): str(int(round(h_pt * 20)))}
        if ps.orientation == "landscape":
            pg_sz_attrs[_w("orient")] = "landscape"
        ET.SubElement(sect_pr, _w("pgSz"), pg_sz_attrs)
        ET.SubElement(
            sect_pr,
            _w("pgMar"),
            {
                _w("top"): str(int(round(ps.margin_top_pt * 20))),
                _w("bottom"): str(int(round(ps.margin_bottom_pt * 20))),
                _w("left"): str(int(round(ps.margin_left_pt * 20))),
                _w("right"): str(int(round(ps.margin_right_pt * 20))),
            },
        )

        extra_xml_parts: dict[str, bytes] = {}
        extra_ct_overrides: list[tuple[str, str]] = []
        if ps.header_text:
            h_rid = add_rel(
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
                "header1.xml",
            )
            ET.SubElement(sect_pr, _w("headerReference"), {_w("type"): "default", _r("id"): h_rid})
            hdr = ET.Element(_w("hdr"))
            hp = ET.SubElement(hdr, _w("p"))
            append_styled_run(hp, ps.header_text, TextStyle())
            extra_xml_parts["word/header1.xml"] = ET.tostring(
                hdr, encoding="utf-8", xml_declaration=True
            )
            extra_ct_overrides.append(
                (
                    "/word/header1.xml",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
                )
            )
        if ps.footer_text:
            f_rid = add_rel(
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer",
                "footer1.xml",
            )
            ET.SubElement(sect_pr, _w("footerReference"), {_w("type"): "default", _r("id"): f_rid})
            ftr = ET.Element(_w("ftr"))
            fp = ET.SubElement(ftr, _w("p"))
            append_styled_run(fp, ps.footer_text, TextStyle())
            extra_xml_parts["word/footer1.xml"] = ET.tostring(
                ftr, encoding="utf-8", xml_declaration=True
            )
            extra_ct_overrides.append(
                (
                    "/word/footer1.xml",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml",
                )
            )

        # Build [Content_Types].xml
        ct_root = ET.Element(f"{{{CT_NS}}}Types")
        ET.SubElement(
            ct_root,
            f"{{{CT_NS}}}Default",
            {"Extension": "rels", "ContentType": "application/vnd.openxmlformats-package.relationships+xml"},
        )
        ET.SubElement(
            ct_root,
            f"{{{CT_NS}}}Default",
            {"Extension": "xml", "ContentType": "application/xml"},
        )
        ET.SubElement(
            ct_root,
            f"{{{CT_NS}}}Override",
            {
                "PartName": "/word/document.xml",
                "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
            },
        )
        ET.SubElement(
            ct_root,
            f"{{{CT_NS}}}Override",
            {
                "PartName": "/docProps/core.xml",
                "ContentType": "application/vnd.openxmlformats-package.core-properties+xml",
            },
        )
        for part_name, ctype in extra_ct_overrides:
            ET.SubElement(ct_root, f"{{{CT_NS}}}Override", {"PartName": part_name, "ContentType": ctype})

        # Build word/_rels/document.xml.rels
        doc_rels_root = ET.Element(f"{{{REL_NS}}}Relationships")
        for rid, rtype, target, external in doc_rels:
            attrs = {"Id": rid, "Type": rtype, "Target": target}
            if external:
                attrs["TargetMode"] = "External"
            ET.SubElement(doc_rels_root, f"{{{REL_NS}}}Relationship", attrs)

        # Build docProps/core.xml
        ET.register_namespace("cp", CP_NS)
        ET.register_namespace("dc", DC_NS)
        core_root = ET.Element(f"{{{CP_NS}}}coreProperties")
        t_el = ET.SubElement(core_root, f"{{{DC_NS}}}title")
        t_el.text = document.metadata.title or "Untitled Document"
        if document.metadata.author:
            a_el = ET.SubElement(core_root, f"{{{DC_NS}}}creator")
            a_el.text = document.metadata.author
        if document.metadata.subject:
            s_el = ET.SubElement(core_root, f"{{{DC_NS}}}subject")
            s_el.text = document.metadata.subject

        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temp_path = Path(temp_name)
        try:
            os.close(fd)
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(
                    "[Content_Types].xml",
                    ET.tostring(ct_root, encoding="utf-8", xml_declaration=True),
                )
                archive.writestr("_rels/.rels", _ROOT_RELS.encode("utf-8"))
                archive.writestr(
                    "docProps/core.xml",
                    ET.tostring(core_root, encoding="utf-8", xml_declaration=True),
                )
                archive.writestr(
                    "word/_rels/document.xml.rels",
                    ET.tostring(doc_rels_root, encoding="utf-8", xml_declaration=True),
                )
                archive.writestr(
                    "word/document.xml",
                    ET.tostring(doc_el, encoding="utf-8", xml_declaration=True),
                )
                for part_path, part_bytes in extra_xml_parts.items():
                    archive.writestr(part_path, part_bytes)
            written = temp_path.stat().st_size
            temp_path.replace(path)
        except Exception as exc:
            temp_path.unlink(missing_ok=True)
            raise AdapterError(f"Could not save DOCX file {path}: {exc}") from exc

        return SaveResult(
            path=path,
            format_key=self.info.key,
            bytes_written=written,
            warnings=warnings,
        )
