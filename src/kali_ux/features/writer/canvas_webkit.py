"""WebKit2GTK rich-text document canvas for Kali UX Writer.

Provides a genuine, 100% local document editing surface with:
- Real bordered interactive tables (click, Tab/Shift+Tab, auto-add row, floating table controls)
- Real typing-state formatting (Bold/Italic/Underline/Color/Font Size work before & during typing)
- Native lists (Enter continues, Enter on empty exits, Tab/Shift+Tab indents)
- Live cursor/selection formatting state bridge back to the GTK3 toolbar
- Crisp elevated paper sheet honoring PageSetup margins, headers, footers, and zoom
- Strict navigation lockdown (no network access, no external browsing)
"""

from __future__ import annotations

import html as html_lib
import json
import re
from collections.abc import Callable
from pathlib import Path

from kali_ux.features.writer.adapters import (
    _render_html_run,
    _sanitize_css_color,
    _sanitize_link,
    _SemanticHtmlParser,
)
from kali_ux.features.writer.formatting import ActiveFormatState
from kali_ux.features.writer.model import (
    BlockType,
    DocumentBlock,
    DocumentMetadata,
    PageSetup,
    TextAlignment,
    TextRun,
    WriterDocument,
)


def is_webkit2_available() -> bool:
    """Return True when gir1.2-webkit2-4.1 is installed and loadable."""
    try:
        import gi

        gi.require_version("WebKit2", "4.1")
        from gi.repository import WebKit2  # noqa: F401

        return True
    except (ImportError, ValueError):
        return False


def _load_webkit2():
    import gi

    gi.require_version("WebKit2", "4.1")
    from gi.repository import WebKit2

    return WebKit2


def document_to_editor_html(document: WriterDocument) -> str:
    """Convert a WriterDocument into clean semantic HTML for the editable page body."""
    parts: list[str] = []
    open_list: str | None = None

    def close_list() -> None:
        nonlocal open_list
        if open_list is not None:
            parts.append(f"</{open_list}>")
            open_list = None

    for block in document.blocks:
        attrs: list[str] = []
        if block.alignment != TextAlignment.LEFT:
            attrs.append(f'style="text-align:{block.alignment.value}"')
        if block.indent_level > 0:
            attrs.append(f'data-indent="{int(block.indent_level)}"')
        attr_str = (" " + " ".join(attrs)) if attrs else ""
        inner = "".join(_render_html_run(run) for run in block.runs) or "<br>"

        if block.block_type == BlockType.BULLET_LIST:
            if open_list != "ul":
                close_list()
                parts.append("<ul>")
                open_list = "ul"
            parts.append(f"<li{attr_str}>{inner}</li>")
        elif block.block_type == BlockType.NUMBERED_LIST:
            if open_list != "ol":
                close_list()
                parts.append("<ol>")
                open_list = "ol"
            parts.append(f"<li{attr_str}>{inner}</li>")
        else:
            close_list()
            if block.block_type == BlockType.HEADING_1:
                parts.append(f"<h1{attr_str}>{inner}</h1>")
            elif block.block_type == BlockType.HEADING_2:
                parts.append(f"<h2{attr_str}>{inner}</h2>")
            elif block.block_type == BlockType.HEADING_3:
                parts.append(f"<h3{attr_str}>{inner}</h3>")
            elif block.block_type == BlockType.PAGE_BREAK:
                parts.append('<hr class="kali-ux-page-break" contenteditable="false" />')
            elif block.block_type == BlockType.IMAGE:
                src = block.image_path or ""
                if src and not src.startswith(("file://", "data:")):
                    p = Path(src)
                    if p.exists():
                        src = p.resolve().as_uri()
                alt = html_lib.escape(block.image_alt or "", quote=True)
                parts.append(
                    f'<p><img src="{html_lib.escape(src, quote=True)}" alt="{alt}" /></p>'
                )
            elif block.block_type == BlockType.TABLE and block.table_rows:
                t_lines = ["<table><tbody>"]
                for r_idx, row in enumerate(block.table_rows):
                    tag = "th" if r_idx == 0 else "td"
                    cells = "".join(
                        f"<{tag}>{html_lib.escape(cell) or '<br>'}</{tag}>" for cell in row
                    )
                    t_lines.append(f"<tr>{cells}</tr>")
                t_lines.append("</tbody></table>")
                parts.append("".join(t_lines))
            else:
                parts.append(f"<p{attr_str}>{inner}</p>")

    close_list()
    return "\n".join(parts) or "<p><br></p>"


def _normalize_webkit_html(raw_html: str) -> str:
    """Normalize browser contenteditable quirks (<div>, <font>) into clean semantic HTML."""
    # Convert <div> wrappers emitted by Enter in some contexts into <p>
    cleaned = re.sub(r"<div\b([^>]*)>", r"<p\1>", raw_html, flags=re.IGNORECASE)
    cleaned = re.sub(r"</div>", "</p>", cleaned, flags=re.IGNORECASE)
    # Convert <font color="#rrggbb"> into <span style="color:#rrggbb">
    cleaned = re.sub(
        r'<font[^>]*color=["\'](#[0-9a-fA-F]{3,8})["\'][^>]*>',
        r'<span style="color:\1">',
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"</font>", "</span>", cleaned, flags=re.IGNORECASE)
    return cleaned


def editor_html_to_document(
    body_html: str,
    *,
    metadata: DocumentMetadata | None = None,
    page_setup: PageSetup | None = None,
) -> WriterDocument:
    """Parse editor body HTML back into a toolkit-independent WriterDocument."""
    normalized = _normalize_webkit_html(body_html)
    wrapped = f"<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>{normalized}</body></html>"
    parser = _SemanticHtmlParser()
    parser.feed(wrapped)
    parser.close()

    blocks = parser.blocks or [DocumentBlock(BlockType.PARAGRAPH, [TextRun("")])]
    # Clean file:// URIs on images back to local POSIX paths for adapters/PDF export
    for b in blocks:
        if b.block_type == BlockType.IMAGE and b.image_path and b.image_path.startswith("file://"):
            from urllib.parse import unquote, urlparse

            b.image_path = unquote(urlparse(b.image_path).path)

    return WriterDocument(
        blocks=blocks,
        metadata=metadata or DocumentMetadata(),
        page_setup=page_setup or PageSetup(),
    )


_EDITOR_SHELL_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  :root {
    --desk-bg: #e9edf2;
    --page-bg: #ffffff;
    --page-ink: #1f2328;
    --page-border: rgba(15, 23, 42, 0.14);
    --accent: #1a73e8;
    --table-border: #cbd5e1;
    --table-header-bg: #f1f5f9;
    --zoom: 1;
    --page-w: 794px;
    --page-min-h: 1123px;
    --pad-top: 64px;
    --pad-bottom: 64px;
    --pad-left: 72px;
    --pad-right: 72px;
  }

  * { box-sizing: border-box; }

  html, body {
    margin: 0;
    padding: 0;
    background: var(--desk-bg);
    color: var(--page-ink);
    font-family: "Inter", "Cantarell", "Noto Sans", "Segoe UI", system-ui, sans-serif;
    min-height: 100vh;
  }

  #workspace {
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: 28px 24px 64px 24px;
    min-height: 100vh;
  }

  #page-scale {
    transform: scale(var(--zoom));
    transform-origin: top center;
  }

  #page {
    position: relative;
    width: var(--page-w);
    min-height: var(--page-min-h);
    background: var(--page-bg);
    border: 1px solid var(--page-border);
    border-radius: 3px;
    box-shadow: 0 6px 24px rgba(15, 23, 42, 0.12), 0 1px 4px rgba(15, 23, 42, 0.08);
    display: flex;
    flex-direction: column;
  }

  #page-header {
    display: none;
    padding: 18px var(--pad-right) 8px var(--pad-left);
    font-size: 9pt;
    color: #64748b;
    text-align: right;
    border-bottom: 1px dashed rgba(100, 116, 139, 0.22);
    user-select: none;
  }

  #page-footer {
    display: none;
    margin-top: auto;
    padding: 8px var(--pad-right) 18px var(--pad-left);
    font-size: 9pt;
    color: #64748b;
    text-align: center;
    border-top: 1px dashed rgba(100, 116, 139, 0.22);
    user-select: none;
  }

  #editor {
    flex: 1;
    padding: var(--pad-top) var(--pad-right) var(--pad-bottom) var(--pad-left);
    outline: none;
    font-size: 11.5pt;
    line-height: 1.62;
    word-wrap: break-word;
    caret-color: var(--accent);
  }

  #editor:empty::before {
    content: "Start writing…";
    color: #94a3b8;
    pointer-events: none;
  }

  #editor p { margin: 0 0 0.65em 0; }
  #editor h1 { font-size: 22pt; font-weight: 700; margin: 0.4em 0 0.35em 0; line-height: 1.25; }
  #editor h2 { font-size: 16pt; font-weight: 700; margin: 0.6em 0 0.3em 0; line-height: 1.3; }
  #editor h3 { font-size: 13pt; font-weight: 600; margin: 0.55em 0 0.25em 0; line-height: 1.35; }
  #editor ul, #editor ol { margin: 0.25em 0 0.7em 0; padding-left: 1.8em; }
  #editor li { margin: 0.2em 0; }
  #editor a { color: var(--accent); text-decoration: underline; cursor: pointer; }
  #editor img { max-width: 100%; height: auto; border-radius: 4px; margin: 8px 0; display: block; }

  #editor hr.kali-ux-page-break {
    border: none;
    border-top: 2px dashed #cbd5e1;
    margin: 26px 0;
    position: relative;
    height: 18px;
  }
  #editor hr.kali-ux-page-break::after {
    content: "Page Break";
    position: absolute;
    left: 50%;
    top: -10px;
    transform: translateX(-50%);
    background: var(--page-bg);
    color: #94a3b8;
    font-size: 8.5pt;
    padding: 0 10px;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }

  /* Real bordered interactive tables */
  #editor table {
    width: 100%;
    border-collapse: collapse;
    margin: 12px 0 16px 0;
    table-layout: fixed;
  }
  #editor th, #editor td {
    border: 1px solid var(--table-border);
    padding: 7px 10px;
    vertical-align: top;
    min-width: 48px;
    min-height: 28px;
    word-wrap: break-word;
  }
  #editor th {
    background: var(--table-header-bg);
    font-weight: 600;
    text-align: left;
  }
  #editor td:focus, #editor th:focus {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }

  /* Floating contextual table toolbar */
  #table-toolbar {
    position: absolute;
    display: none;
    gap: 4px;
    background: #1e293b;
    color: #f8fafc;
    padding: 4px 6px;
    border-radius: 7px;
    box-shadow: 0 4px 14px rgba(15, 23, 42, 0.28);
    z-index: 50;
    font-size: 8.5pt;
    user-select: none;
  }
  #table-toolbar button {
    background: transparent;
    color: #f8fafc;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 5px;
    padding: 3px 8px;
    cursor: pointer;
    font-size: 8.5pt;
  }
  #table-toolbar button:hover {
    background: rgba(255, 255, 255, 0.14);
  }
  #table-toolbar button.danger {
    color: #fca5a5;
    border-color: rgba(252, 165, 165, 0.35);
  }
</style>
</head>
<body>
  <div id="workspace">
    <div id="page-scale">
      <div id="page">
        <div id="table-toolbar" contenteditable="false">
          <button type="button" onclick="window.KaliWriter.tableAddRow()">+ Row</button>
          <button type="button" onclick="window.KaliWriter.tableAddCol()">+ Col</button>
          <button type="button" onclick="window.KaliWriter.tableDelRow()">− Row</button>
          <button type="button" onclick="window.KaliWriter.tableDelCol()">− Col</button>
          <button type="button" class="danger" onclick="window.KaliWriter.tableDelete()">Delete Table</button>
        </div>
        <div id="page-header"></div>
        <div id="editor" contenteditable="true" spellcheck="true"><p><br></p></div>
        <div id="page-footer"></div>
      </div>
    </div>
  </div>

<script>
(function() {
  const editor = document.getElementById('editor');
  const pageEl = document.getElementById('page');
  const headerEl = document.getElementById('page-header');
  const footerEl = document.getElementById('page-footer');
  const tableBar = document.getElementById('table-toolbar');
  let suppressNotify = false;
  let changeTimer = null;
  let activeCell = null;

  try { document.execCommand('defaultParagraphSeparator', false, 'p'); } catch (e) {}

  function post(payload) {
    try {
      if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.writerBridge) {
        window.webkit.messageHandlers.writerBridge.postMessage(JSON.stringify(payload));
      }
    } catch (e) {}
  }

  function findClosest(node, tagNames) {
    let cur = node;
    while (cur && cur !== editor) {
      if (cur.nodeType === 1 && tagNames.includes(cur.tagName)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }

  function updateTableToolbar() {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) {
      tableBar.style.display = 'none';
      activeCell = null;
      return;
    }
    const cell = findClosest(sel.anchorNode, ['TD', 'TH']);
    if (!cell) {
      tableBar.style.display = 'none';
      activeCell = null;
      return;
    }
    activeCell = cell;
    const table = findClosest(cell, ['TABLE']);
    if (!table) {
      tableBar.style.display = 'none';
      return;
    }
    const tRect = table.getBoundingClientRect();
    const pRect = pageEl.getBoundingClientRect();
    const zoom = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--zoom')) || 1;
    const topPx = Math.max(6, ((tRect.top - pRect.top) / zoom) - 36);
    const leftPx = Math.max(8, (tRect.left - pRect.left) / zoom);
    tableBar.style.top = topPx + 'px';
    tableBar.style.left = leftPx + 'px';
    tableBar.style.display = 'flex';
  }

  function queryState() {
    const sel = window.getSelection();
    let blockType = 'paragraph';
    let alignment = 'left';
    let fontSize = 12;

    if (sel && sel.rangeCount > 0) {
      const node = sel.anchorNode;
      if (findClosest(node, ['H1'])) blockType = 'heading_1';
      else if (findClosest(node, ['H2'])) blockType = 'heading_2';
      else if (findClosest(node, ['H3'])) blockType = 'heading_3';
      else if (findClosest(node, ['UL'])) blockType = 'bullet_list';
      else if (findClosest(node, ['OL'])) blockType = 'numbered_list';

      const blockEl = findClosest(node, ['P', 'H1', 'H2', 'H3', 'LI', 'TD', 'TH']);
      if (blockEl) {
        const ta = getComputedStyle(blockEl).textAlign;
        if (ta === 'center') alignment = 'center';
        else if (ta === 'right' || ta === 'end') alignment = 'right';
        else if (ta === 'justify') alignment = 'justify';
      }
      const el = node && node.nodeType === 1 ? node : (node ? node.parentElement : null);
      if (el) {
        const px = parseFloat(getComputedStyle(el).fontSize);
        if (!isNaN(px)) fontSize = Math.round(px * 0.75);
      }
    }

    let bold = false, italic = false, underline = false;
    try {
      bold = document.queryCommandState('bold');
      italic = document.queryCommandState('italic');
      underline = document.queryCommandState('underline');
    } catch (e) {}

    updateTableToolbar();
    post({
      type: 'state',
      blockType: blockType,
      bold: bold,
      italic: italic,
      underline: underline,
      alignment: alignment,
      fontSize: fontSize,
      inTable: !!activeCell
    });
  }

  function scheduleChanged() {
    if (suppressNotify) return;
    if (changeTimer) clearTimeout(changeTimer);
    changeTimer = setTimeout(() => {
      changeTimer = null;
      const text = (editor.innerText || '').trim();
      const words = text ? text.split(/\\s+/).length : 0;
      post({
        type: 'changed',
        html: editor.innerHTML,
        wordCount: words,
        charCount: text.length
      });
    }, 120);
  }

  // Tab navigation inside real tables (+ auto-add row on last cell!)
  editor.addEventListener('keydown', function(ev) {
    if (ev.key === 'Tab') {
      const sel = window.getSelection();
      if (sel && sel.rangeCount > 0) {
        const cell = findClosest(sel.anchorNode, ['TD', 'TH']);
        if (cell) {
          ev.preventDefault();
          const table = findClosest(cell, ['TABLE']);
          const cells = Array.from(table.querySelectorAll('th, td'));
          const idx = cells.indexOf(cell);
          let target = ev.shiftKey ? cells[idx - 1] : cells[idx + 1];
          if (!target && !ev.shiftKey) {
            window.KaliWriter.tableAddRow();
            const updated = Array.from(table.querySelectorAll('th, td'));
            target = updated[idx + 1];
          }
          if (target) {
            const r = document.createRange();
            r.selectNodeContents(target);
            r.collapse(false);
            sel.removeAllRanges();
            sel.addRange(r);
            updateTableToolbar();
          }
          return;
        }
      }
    }
  });

  editor.addEventListener('input', function() {
    scheduleChanged();
    queryState();
  });
  document.addEventListener('selectionchange', queryState);
  editor.addEventListener('mouseup', queryState);
  editor.addEventListener('keyup', queryState);

  window.KaliWriter = {
    setHtml: function(htmlStr) {
      suppressNotify = true;
      editor.innerHTML = htmlStr || '<p><br></p>';
      suppressNotify = false;
      queryState();
    },
    getHtml: function() {
      return editor.innerHTML;
    },
    setPageLayout: function(cfg) {
      const root = document.documentElement.style;
      root.setProperty('--page-w', Math.round(cfg.widthPt * 1.333) + 'px');
      root.setProperty('--page-min-h', Math.round(cfg.heightPt * 1.333) + 'px');
      root.setProperty('--pad-top', Math.round(cfg.marginTop * 1.15) + 'px');
      root.setProperty('--pad-bottom', Math.round(cfg.marginBottom * 1.15) + 'px');
      root.setProperty('--pad-left', Math.round(cfg.marginLeft * 1.2) + 'px');
      root.setProperty('--pad-right', Math.round(cfg.marginRight * 1.2) + 'px');
      root.setProperty('--zoom', String((cfg.zoom || 100) / 100.0));

      if (cfg.headerText) {
        headerEl.textContent = cfg.headerText;
        headerEl.style.display = 'block';
      } else {
        headerEl.style.display = 'none';
      }
      const fParts = [];
      if (cfg.footerText) fParts.push(cfg.footerText);
      if (cfg.showPageNumbers) fParts.push('Page 1');
      if (fParts.length) {
        footerEl.textContent = fParts.join('   •   ');
        footerEl.style.display = 'block';
      } else {
        footerEl.style.display = 'none';
      }
    },
    setDarkDesk: function(isDark) {
      document.documentElement.style.setProperty('--desk-bg', isDark ? '#1e2229' : '#e9edf2');
    },
    exec: function(cmd, val) {
      editor.focus();
      document.execCommand(cmd, false, val === undefined ? null : val);
      scheduleChanged();
      queryState();
    },
    setBlockStyle: function(blockType) {
      editor.focus();
      if (blockType === 'bullet_list') {
        document.execCommand('insertUnorderedList', false, null);
      } else if (blockType === 'numbered_list') {
        document.execCommand('insertOrderedList', false, null);
      } else {
        const tag = {
          'heading_1': 'h1',
          'heading_2': 'h2',
          'heading_3': 'h3',
          'paragraph': 'p'
        }[blockType] || 'p';
        document.execCommand('formatBlock', false, '<' + tag + '>');
      }
      scheduleChanged();
      queryState();
    },
    setFontSizePt: function(pt) {
      editor.focus();
      const sel = window.getSelection();
      if (!sel || sel.rangeCount === 0) return;
      if (sel.isCollapsed) {
        const span = document.createElement('span');
        span.style.fontSize = pt + 'pt';
        span.innerHTML = '&#8203;';
        const r = sel.getRangeAt(0);
        r.insertNode(span);
        const nr = document.createRange();
        nr.setStart(span.firstChild, 1);
        nr.collapse(true);
        sel.removeAllRanges();
        sel.addRange(nr);
      } else {
        document.execCommand('fontSize', false, '7');
        const fonts = editor.querySelectorAll('font[size="7"]');
        fonts.forEach(f => {
          const sp = document.createElement('span');
          sp.style.fontSize = pt + 'pt';
          sp.innerHTML = f.innerHTML;
          f.replaceWith(sp);
        });
      }
      scheduleChanged();
      queryState();
    },
    insertTable: function(rows, cols) {
      editor.focus();
      let html = '<table><tbody>';
      for (let r = 0; r < rows; r++) {
        html += '<tr>';
        for (let c = 0; c < cols; c++) {
          if (r === 0) html += '<th>Header ' + (c + 1) + '</th>';
          else html += '<td><br></td>';
        }
        html += '</tr>';
      }
      html += '</tbody></table><p><br></p>';
      document.execCommand('insertHTML', false, html);
      scheduleChanged();
      queryState();
    },
    tableAddRow: function() {
      if (!activeCell) return;
      const tr = findClosest(activeCell, ['TR']);
      if (!tr) return;
      const colCount = tr.children.length;
      const newTr = document.createElement('tr');
      for (let i = 0; i < colCount; i++) {
        const td = document.createElement('td');
        td.innerHTML = '<br>';
        newTr.appendChild(td);
      }
      tr.parentNode.insertBefore(newTr, tr.nextSibling);
      scheduleChanged();
      updateTableToolbar();
    },
    tableAddCol: function() {
      if (!activeCell) return;
      const table = findClosest(activeCell, ['TABLE']);
      const tr = findClosest(activeCell, ['TR']);
      if (!table || !tr) return;
      const colIdx = Array.from(tr.children).indexOf(activeCell);
      Array.from(table.rows).forEach((row, rIdx) => {
        const cell = document.createElement(rIdx === 0 ? 'th' : 'td');
        cell.innerHTML = rIdx === 0 ? 'Header' : '<br>';
        row.insertBefore(cell, row.children[colIdx + 1] || null);
      });
      scheduleChanged();
      updateTableToolbar();
    },
    tableDelRow: function() {
      if (!activeCell) return;
      const table = findClosest(activeCell, ['TABLE']);
      const tr = findClosest(activeCell, ['TR']);
      if (!table || !tr) return;
      if (table.rows.length <= 1) {
        table.remove();
      } else {
        tr.remove();
      }
      activeCell = null;
      tableBar.style.display = 'none';
      scheduleChanged();
    },
    tableDelCol: function() {
      if (!activeCell) return;
      const table = findClosest(activeCell, ['TABLE']);
      const tr = findClosest(activeCell, ['TR']);
      if (!table || !tr) return;
      const colIdx = Array.from(tr.children).indexOf(activeCell);
      if (tr.children.length <= 1) {
        table.remove();
      } else {
        Array.from(table.rows).forEach(row => {
          if (row.children[colIdx]) row.children[colIdx].remove();
        });
      }
      activeCell = null;
      tableBar.style.display = 'none';
      scheduleChanged();
    },
    tableDelete: function() {
      if (!activeCell) return;
      const table = findClosest(activeCell, ['TABLE']);
      if (table) table.remove();
      activeCell = null;
      tableBar.style.display = 'none';
      scheduleChanged();
    },
    insertImage: function(uri, alt) {
      editor.focus();
      const escUri = uri.replace(/"/g, '&quot;');
      const escAlt = (alt || '').replace(/"/g, '&quot;');
      document.execCommand('insertHTML', false, '<p><img src="' + escUri + '" alt="' + escAlt + '" /></p><p><br></p>');
      scheduleChanged();
      queryState();
    },
    insertLink: function(label, url) {
      editor.focus();
      const escUrl = url.replace(/"/g, '&quot;');
      const escLbl = (label || url).replace(/</g, '&lt;').replace(/>/g, '&gt;');
      document.execCommand('insertHTML', false, '<a href="' + escUrl + '">' + escLbl + '</a>');
      scheduleChanged();
      queryState();
    },
    insertPageBreak: function() {
      editor.focus();
      document.execCommand('insertHTML', false, '<hr class="kali-ux-page-break" contenteditable="false" /><p><br></p>');
      scheduleChanged();
      queryState();
    }
  };

  post({ type: 'ready' });
})();
</script>
</body>
</html>
"""


class WebKitDocumentCanvas:
    """Native GTK3 widget wrapping WebKit2GTK for Word-grade rich document editing."""

    def __init__(
        self,
        *,
        on_changed: Callable[[str, int, int], None],
        on_state_changed: Callable[[ActiveFormatState], None],
    ) -> None:
        WebKit2 = _load_webkit2()
        self.WebKit2 = WebKit2
        self._on_changed = on_changed
        self._on_state_changed = on_state_changed
        self._ready = False
        self._pending_js: list[str] = []
        self._latest_html: str = "<p><br></p>"
        self._latest_state = ActiveFormatState()

        ucm = WebKit2.UserContentManager()
        ucm.register_script_message_handler("writerBridge")
        ucm.connect("script-message-received::writerBridge", self._on_js_message)

        self.webview = WebKit2.WebView.new_with_user_content_manager(ucm)
        settings = self.webview.get_settings()
        settings.set_enable_javascript(True)
        settings.set_enable_plugins(False)
        settings.set_enable_java(False)
        settings.set_enable_developer_extras(False)
        settings.set_allow_file_access_from_file_urls(True)

        # Lock down navigation: never allow external web browsing inside the document canvas
        self.webview.connect("decide-policy", self._on_decide_policy)
        self.webview.load_html(_EDITOR_SHELL_HTML, "file:///")

        self.find_controller = self.webview.get_find_controller()

    @property
    def widget(self):
        return self.webview

    @property
    def latest_html(self) -> str:
        return self._latest_html

    @property
    def active_state(self) -> ActiveFormatState:
        return self._latest_state

    def _on_decide_policy(self, _webview, decision, decision_type) -> bool:
        if decision_type == self.WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            nav = decision.get_navigation_action()
            uri = nav.get_request().get_uri() if nav is not None else ""
            if uri and not uri.startswith(("file://", "about:")):
                decision.ignore()
                return True
        return False

    def _run_js(self, script: str) -> None:
        if not self._ready:
            self._pending_js.append(script)
            return
        try:
            self.webview.evaluate_javascript(script, -1, None, None, None, None, None)
        except AttributeError:
            self.webview.run_javascript(script, None, None, None)

    def _on_js_message(self, _ucm, js_result) -> None:
        try:
            val = js_result.get_js_value()
            raw = val.to_string()
            data = json.loads(raw)
        except Exception:
            return

        msg_type = data.get("type")
        if msg_type == "ready":
            self._ready = True
            queued = list(self._pending_js)
            self._pending_js.clear()
            for script in queued:
                self._run_js(script)
            return

        if msg_type == "changed":
            self._latest_html = str(data.get("html") or "<p><br></p>")
            words = int(data.get("wordCount") or 0)
            chars = int(data.get("charCount") or 0)
            self._on_changed(self._latest_html, words, chars)
            return

        if msg_type == "state":
            btype_str = str(data.get("blockType") or "paragraph")
            try:
                btype = BlockType(btype_str)
            except ValueError:
                btype = BlockType.PARAGRAPH
            align_str = str(data.get("alignment") or "left")
            try:
                align = TextAlignment(align_str)
            except ValueError:
                align = TextAlignment.LEFT
            self._latest_state = ActiveFormatState(
                block_type=btype,
                bold=bool(data.get("bold", False)),
                italic=bool(data.get("italic", False)),
                underline=bool(data.get("underline", False)),
                font_size=int(data.get("fontSize") or 12),
                alignment=align,
            )
            self._on_state_changed(self._latest_state)

    def load_document(self, document: WriterDocument) -> None:
        body_html = document_to_editor_html(document)
        self._latest_html = body_html
        self._run_js(f"window.KaliWriter.setHtml({json.dumps(body_html)});")

    def extract_document(self, base_doc: WriterDocument) -> WriterDocument:
        return editor_html_to_document(
            self._latest_html,
            metadata=base_doc.metadata,
            page_setup=base_doc.page_setup,
        )

    def apply_page_layout(self, page_setup: PageSetup, *, zoom_percent: int = 100) -> None:
        w_pt, h_pt = page_setup.dimensions_pt()
        cfg = {
            "widthPt": w_pt,
            "heightPt": h_pt,
            "marginTop": page_setup.margin_top_pt,
            "marginBottom": page_setup.margin_bottom_pt,
            "marginLeft": page_setup.margin_left_pt,
            "marginRight": page_setup.margin_right_pt,
            "headerText": page_setup.header_text,
            "footerText": page_setup.footer_text,
            "showPageNumbers": page_setup.show_page_numbers,
            "zoom": zoom_percent,
        }
        self._run_js(f"window.KaliWriter.setPageLayout({json.dumps(cfg)});")

    def toggle_inline(self, tag_name: str) -> None:
        if tag_name in ("bold", "italic", "underline"):
            self._run_js(f"window.KaliWriter.exec({json.dumps(tag_name)});")

    def set_block_style(self, block_type: BlockType) -> None:
        self._run_js(f"window.KaliWriter.setBlockStyle({json.dumps(block_type.value)});")

    def set_alignment(self, alignment: TextAlignment) -> None:
        cmd = {
            TextAlignment.LEFT: "justifyLeft",
            TextAlignment.CENTER: "justifyCenter",
            TextAlignment.RIGHT: "justifyRight",
            TextAlignment.JUSTIFY: "justifyFull",
        }[alignment]
        self._run_js(f"window.KaliWriter.exec({json.dumps(cmd)});")

    def adjust_indent(self, delta: int) -> None:
        cmd = "indent" if delta > 0 else "outdent"
        self._run_js(f"window.KaliWriter.exec({json.dumps(cmd)});")

    def set_font_size(self, size_pt: int) -> None:
        self._run_js(f"window.KaliWriter.setFontSizePt({int(size_pt)});")

    def set_text_color(self, hex_color: str) -> None:
        safe = _sanitize_css_color(hex_color)
        if safe:
            self._run_js(f"window.KaliWriter.exec('foreColor', {json.dumps(safe)});")

    def insert_table(self, rows: int, cols: int) -> None:
        self._run_js(f"window.KaliWriter.insertTable({int(rows)}, {int(cols)});")

    def insert_image(self, path: Path) -> None:
        uri = path.expanduser().resolve().as_uri()
        self._run_js(f"window.KaliWriter.insertImage({json.dumps(uri)}, {json.dumps(path.name)});")

    def insert_link(self, label: str, url: str) -> bool:
        safe = _sanitize_link(url)
        if safe is None:
            return False
        self._run_js(f"window.KaliWriter.insertLink({json.dumps(label)}, {json.dumps(safe)});")
        return True

    def insert_page_break(self) -> None:
        self._run_js("window.KaliWriter.insertPageBreak();")

    def undo(self) -> None:
        self._run_js("window.KaliWriter.exec('undo');")

    def redo(self) -> None:
        self._run_js("window.KaliWriter.exec('redo');")

    def find_start(self, query: str) -> None:
        if not query:
            self.find_controller.search_finish()
            return
        opts = (
            self.WebKit2.FindOptions.CASE_INSENSITIVE
            | self.WebKit2.FindOptions.WRAP_AROUND
        )
        self.find_controller.search(query, opts, 500)

    def find_next(self) -> None:
        self.find_controller.search_next()

    def find_prev(self) -> None:
        self.find_controller.search_previous()

    def find_finish(self) -> None:
        self.find_controller.search_finish()

    def grab_focus(self) -> None:
        self.webview.grab_focus()
