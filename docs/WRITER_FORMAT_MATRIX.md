# Kali UX Writer — Format Compatibility Matrix

**Status:** Phase 5 baseline
**Related:** [ADR 0014](decisions/0014-native-independence-and-writer-boundary.md), [ADR 0015](decisions/0015-writer-editor-and-format-architecture.md)

## Preservation levels

- **Exact:** Round-trips without alteration across Writer save/load cycles.
- **Acceptable:** Preserves semantic content and core formatting with minor visual/structural normalization.
- **Lossy with warning:** Writer explicitly warns the user before saving or upon import that specific formatting or elements will be simplified or dropped.
- **Unsupported:** Not natively editable in Writer; Writer preserves surrounding content safely, warns where detected, and recommends the optional LibreOffice handoff when installed.

## Feature preservation matrix

| Feature | HTML (`.html`) | ODT (`.odt`) | DOCX (`.docx`) | RTF (`.rtf`) | Markdown (`.md`) | Plain Text (`.txt`) |
|---|---|---|---|---|---|---|
| Plain text & paragraphs | Exact | Exact | Exact | Exact | Exact | Exact |
| Headings (H1–H3) | Exact | Exact | Exact | Acceptable (font size/bold) | Exact | Lossy with warning |
| Bold / Italic | Exact | Exact | Exact | Exact | Exact | Lossy with warning |
| Underline | Exact | Exact | Exact | Exact | Lossy with warning | Lossy with warning |
| Font size & text color | Exact | Exact | Exact | Acceptable (size) | Lossy with warning | Lossy with warning |
| Alignment & indentation | Exact | Acceptable | Exact | Acceptable (alignment) | Lossy with warning | Lossy with warning |
| Bullet & numbered lists | Exact | Exact | Acceptable | Acceptable | Exact | Lossy with warning |
| Hyperlinks | Exact | Exact | Exact | Acceptable | Exact | Lossy with warning |
| Tables (basic grid) | Exact | Exact | Exact | Lossy with warning | Acceptable (pipe table) | Lossy with warning |
| Page breaks | Exact | Acceptable | Exact | Exact | Exact (`---`) | Acceptable (`\f`) |
| Page setup, headers & footers | Exact | Acceptable | Exact | Unsupported | Lossy with warning | Lossy with warning |
| Inline images | Exact (path ref) | Lossy with warning | Lossy with warning | Lossy with warning | Exact (path ref) | Lossy with warning |
| Word tracked changes (`<w:ins>`/`<w:del>`) | N/A | Unsupported | Lossy with warning (on import) | Unsupported | N/A | N/A |
| Word comments, macros, floating drawings | N/A | Unsupported | Unsupported (warned on import) | Unsupported | N/A | N/A |

## Data safety guarantees

1. **Failed imports never modify or overwrite the source file.**
2. **All exports write to an atomic sibling temporary file** (`mkstemp` + `replace`) and create a private pre-overwrite `.bak` copy when replacing an existing document.
3. **Lossy saves always prompt before overwriting** via `check_export_warnings()`.
4. **Input sanitization:** External links are restricted to `http://`, `https://`, `mailto:`, and `#`; CSS colors are validated as hex values; XML/HTML parsing never executes scripts or expands external entities.
