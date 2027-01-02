# Kali UX Writer — Phase 1 Technical Spike Report

**Date:** 2027-01-02
**Status:** Exit gate passed
**Related ADR:** [ADR 0015](decisions/0015-writer-editor-and-format-architecture.md)

## 1. Feature boundary and CLI contract

Implemented in `src/kali_ux/features/writer/`:

- `model.py`: GTK-independent `WriterDocument`, `DocumentBlock`, `TextRun`, `TextStyle`, `DocumentMetadata`, and deterministic `UndoRedoStack`.
- `state.py`: `DocumentState` (`new`, `clean`, `dirty`, `saving`, `saved`, `failed`, `recovering`) and `DocumentStateMachine` with validated transitions.
- `adapters.py`: `DocumentFormatAdapter` protocol, `FormatRegistry`, `atomic_write_bytes`, and four stdlib-only adapters (`HtmlAdapter`, `OdtAdapter`, `MarkdownAdapter`, `PlainTextAdapter`).
- `spike_view.py`: GTK3 `TextView` / `TextBuffer` spike proving headings, bold/italic/underline, lists, selection-aware tag toggling, undo/redo, `GdkPixbuf` image insertion, and a page-like centered canvas.
- CLI & registry: `kali-ux writer [documents...]` and `kali-ux writer --check` wired in `src/kali_ux/cli.py`, registered in `src/kali_ux/core/registry.py` and `src/kali_ux/core/config.py`.

## 2. GTK3 editing surface evaluation

| Option | Pre-installed on Kali XFCE | Memory footprint | Verdict |
|---|---|---|---|
| `Gtk.TextView` + `Gtk.TextBuffer` + `Gtk.TextTag` | Yes (`Gtk-3.0`, `Pango-1.0`, `GdkPixbuf-2.0`) | ~55 MB RSS | **Selected** — native IME, ATK accessibility, HiDPI, zero new deps |
| `GtkSourceView` (`GtkSource-4` / `3.0`) | No | Moderate | Rejected for core — not installed by default; code-editor oriented |
| `WebKit2` (`WebKit2-4.1` / `4.0`) | No | ~200+ MB RSS | Rejected — heavy browser engine, security surface, not pre-installed |
| LibreOfficeKit | No (depends on external suite) | Heavy | Rejected — violates [ADR 0014](decisions/0014-native-independence-and-writer-boundary.md) |

## 3. Performance baseline (measured on Kali Linux / GTK 3.24 / Python 3.14)

Fixture: 1,198 words across 52 rich blocks (headings, styled paragraphs with bold/italic/underline runs, bullet lists).

| Metric | Measured result | Notes |
|---|---|---|
| Cold CLI startup (`kali-ux writer --check`, 3-run avg) | **475.3 ms** | Includes Python + PyGObject + GTK3 import |
| `Gtk.TextBuffer` document load | **12.94 ms** | Full tag application across 52 blocks |
| Typing latency (1,000 sequential inserts) | **16.32 µs / keystroke** | 16.32 ms total for 1,000 inserts |
| Naive per-character buffer extraction | **101.49 ms** | See Phase 2 optimization finding below |
| Peak process RSS | **55.4 MB** | Python + GTK3 + Pango + GdkPixbuf |
| `.html` adapter save / load | **1.61 ms / 7.05 ms** | 11,272 bytes, 52/52 blocks |
| `.odt` adapter save / load | **5.00 ms / 1.79 ms** | 1,570 bytes (ZIP), 52/52 blocks |
| `.md` adapter save / load | **0.67 ms / 1.10 ms** | 9,681 bytes, 52/52 blocks |
| `.txt` adapter save / load | **0.49 ms / 0.54 ms** | 9,416 bytes, 52/52 blocks |

**Key spike finding for Phase 2:** Calling full per-character buffer extraction on every keystroke (`changed` signal) takes ~101 ms on a 1,200-word document and would cause visible lag on longer files. In Phase 2, undo/redo will record incremental `insert-text` / `delete-range` deltas and buffer serialization will use `Gtk.TextIter.forward_to_tag_toggle()` on save/debounced autosave only.

## 4. Dependency review

- **New runtime dependencies added:** **0**
- Core relies exclusively on Python 3.10+ stdlib (`html.parser`, `xml.etree.ElementTree`, `zipfile`, `tempfile`, `pathlib`) and the GTK3 stack already required by Kali UX (`python3-gi`, `gir1.2-gtk-3.0`).
- Optional future enhancements (Phase 4 spell-check via `enchant`/`Gspell`, Phase 5 DOCX edge cases) will degrade gracefully when absent.

## 5. Security and privacy review

- **Atomic persistence:** `atomic_write_bytes` writes to a sibling temporary file, flushes + `fsync`s, and atomically replaces the target; failures unlink the temp file and never clobber the original document.
- **Input sanitization:**
  - HTML/ODT link hrefs are restricted to `http://`, `https://`, `mailto:`, and `#` (rejecting `javascript:` and `data:` URIs).
  - CSS colors are validated against hex patterns (`#RGB`–`#RRGGBBAA`).
  - HTML parser ignores `<script>` / `<style>` execution; XML parsing uses stdlib `xml.etree.ElementTree` without external entity expansion.
- **Privacy:** Local-only, unprivileged, zero telemetry, zero network access.

## 6. Exit gate verdict

**Passed.** Native `Gtk.TextView` + pure-Python `WriterDocument` + stdlib format adapters meet latency, memory, safety, and zero-dependency goals for the MVP. Ready to proceed to Phase 2 (Application shell and safe document lifecycle).
