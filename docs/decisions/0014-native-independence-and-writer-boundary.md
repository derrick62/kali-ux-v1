# ADR 0014 — Native independence rule and Kali UX Writer boundary

**Status:** Accepted for design
**Date:** 2027-01-02

## Context

Kali UX aims to build on what Kali Linux and XFCE already provide rather than reinventing core desktop infrastructure. At the same time, Kali UX features must stand on their own as cohesive, self-sufficient applications—not hollow wrappers that break or disappear if a third-party desktop application is missing or changed.

As Kali UX prepares to implement Writer (`kali-ux writer`), there are two opposing risks:

1. **Over-dependence (thin shell):** Relying on LibreOffice to provide the primary editing experience makes Writer dependent on an external application's presence and UX.
2. **Overreach (office-suite rebuild):** Attempting to replicate Microsoft Word's full layout engine and complete DOCX fidelity from scratch pulls Kali UX away from its focused, maintainable desktop-experience scope.

## Decision

Establish a project-wide **native independence rule** and apply it to Kali UX Writer:

> **Kali UX features depend on Kali/Linux system libraries and protocols (GTK3, GIO/GVfs, Cairo/Pango, X11/EWMH, `libinput`, XDG, `GtkPrint`, Enchant/Hunspell), never on another desktop application (such as Thunar or LibreOffice) to function.**

Applied to **Kali UX Writer**:

1. **Self-sufficient core:** `kali-ux writer` is an on-demand GTK3 application that works completely even when LibreOffice is not installed. It owns its window, start screen, toolbar, shortcuts, autosave/recovery, and a focused internal document model covering everyday writing (headings, paragraphs, inline formatting, lists, alignment, links, images, basic tables, word count, printing, and PDF export).
2. **Native OS foundation:** Writer relies on standard Linux/Kali system libraries and desktop services for UI rendering, printing, spell checking, recent documents, and file persistence.
3. **Isolated format adapters:** Interoperability with external document formats (such as `.docx`, `.odt`, `.rtf`, Markdown, and HTML) lives behind isolated adapters with clear preservation rules and non-destructive warnings on lossy features.
4. **Optional advanced-editor handoff:** Complex office features (such as tracked changes, macros, mail merge, or intricate floating multi-column DOCX layouts) remain outside Writer's core scope. Where LibreOffice is installed, Writer provides an explicit, optional "Open in LibreOffice" handoff without requiring it as a dependency or altering existing LibreOffice defaults.

## Rationale

This mirrors the proven boundary used by Kali UX Files ([ADR 0013](0013-files-experience-boundary.md)), which owns its GTK3 interface and navigation state while building on GIO/GVfs and treating Thunar strictly as an optional fallback. It keeps Kali UX genuinely independent and useful on its own while respecting Kali's native libraries and keeping implementation scope maintainable.

## Consequences

Positive:

- Kali UX Writer functions out of the box on a minimal Kali XFCE installation with no office suite installed.
- Writer stays aligned with Kali UX's "integrate, never replace" principle by reusing native OS libraries and keeping LibreOffice untouched.
- Scope stays focused on calm, reliable everyday writing rather than chasing feature-for-feature parity with Microsoft Word.
- Format compatibility can evolve incrementally behind adapters without coupling the editor to one external application.

Costs and constraints:

- Writer must own and maintain a clean internal document model and GTK3 editing surface.
- Lossy or unsupported features in complex external documents must be detected and communicated honestly to the user.
- Advanced office workflows still require an optional external suite when users need them.
