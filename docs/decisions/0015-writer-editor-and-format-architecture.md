# ADR 0015 — Kali UX Writer editor engine and format adapter architecture

**Status:** Accepted
**Date:** 2027-01-02
**Related:** [ADR 0014](0014-native-independence-and-writer-boundary.md), [WRITER_PHASE1_SPIKE.md](../WRITER_PHASE1_SPIKE.md)

## Context

Phase 1 of Kali UX Writer evaluated GTK3 editing surfaces, document models, and persistence formats on a target Kali Linux XFCE/X11 system. Environment probing confirmed that standard Kali XFCE ships `python3-gi`, `Gtk-3.0`, `Pango-1.0`, `PangoCairo-1.0`, and `GdkPixbuf-2.0`, while `WebKit2`, `GtkSourceView`, `Gspell`, `python-docx`, and `odfpy` are not installed by default.

## Decision

1. **Editor widget:** Use native **`Gtk.TextView` + `Gtk.TextBuffer` + `Gtk.TextTag`** inside a styled, centered page-like container, with `GdkPixbuf` for inline images and `Gtk.PrintOperation` / Cairo for printing and PDF export. Do not depend on WebKit2 or GtkSourceView.
2. **Toolkit-independent document model:** Maintain a pure-Python `WriterDocument` model (`BlockType`, `DocumentBlock`, `TextRun`, `TextStyle`, `DocumentMetadata`) decoupled from GTK widgets so formatting, persistence, and tests run cleanly without a display server.
3. **Explicit document lifecycle:** Track document state through `DocumentStateMachine` with seven explicit states: `new`, `clean`, `dirty`, `saving`, `saved`, `failed`, and `recovering`.
4. **Stdlib-first format adapters:** Isolate all file I/O behind `DocumentFormatAdapter` and `FormatRegistry` using atomic temporary-file writes (`mkstemp` + `fsync` + `replace`). Support four zero-dependency formats in the core baseline:
   - Semantic HTML5 subset (`.html`, `.htm`) — lossless for MVP rich text.
   - OpenDocument Text (`.odt`) — standard Linux office interoperability via `zipfile` + `xml.etree.ElementTree`.
   - Markdown (`.md`, `.markdown`) — structured plain-text workflows with explicit lossy-style warnings.
   - Plain Text (`.txt`) — simple text workflows with explicit lossy-formatting warnings.
   - DOCX (`.docx`) remains isolated for Phase 5 behind the same adapter contract.
5. **Undo/redo strategy:** Own undo/redo in Python (`UndoRedoStack`) rather than depending on `GtkSourceView`. For Phase 2+, record incremental `insert-text` / `delete-range` operations and use `Gtk.TextIter.forward_to_tag_toggle()` when syncing buffers so typing latency remains sub-millisecond on large documents.

## Rationale

This architecture requires **zero new runtime dependencies**, keeps peak memory around ~55 MB (versus 200+ MB for an embedded browser engine), satisfies [ADR 0014](0014-native-independence-and-writer-boundary.md) by functioning completely without LibreOffice, and isolates format complexity behind testable, atomic adapters.

## Consequences

Positive:

- Runs out of the box on Kali XFCE with no extra apt or PyPI packages.
- Document model, state transitions, and format adapters are 100% unit-testable headlessly.
- Atomic writes protect user documents against partial saves and conversion errors.

Costs and constraints:

- `Gtk.TextView` does not provide built-in multi-column or floating-frame page layout; complex office layouts remain explicitly out of scope and are served via the optional LibreOffice handoff.
- Buffer-to-model synchronization must use tag-toggle iteration rather than per-character scans to stay fast on multi-thousand-word documents.

## Addendum (2027-01-02) — Upgrade primary canvas to WebKit2GTK (`gir1.2-webkit2-4.1`)

Live usability review showed that raw `Gtk.TextView` is fundamentally too constrained for a Word-like writing experience (no native interactive tables, awkward typing-state toggles, manual list prefixes, and no visual page flow).

Writer now uses **WebKit2GTK (`gir1.2-webkit2-4.1`)** as its primary, 100% local document canvas (`canvas_webkit.py`), with strict navigation lockdown (no external web browsing) and a clean HTML bridge into the existing `WriterDocument` model and adapters. `gir1.2-webkit2-4.1` is a standard Debian/Kali system library (satisfying [ADR 0014](0014-native-independence-and-writer-boundary.md) with zero dependency on LibreOffice), and the GTK3 `TextView` remains as a non-crashing fallback if WebKit2GTK is not yet installed.
