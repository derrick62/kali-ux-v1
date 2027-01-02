# Kali UX Writer — Complete Implementation Plan

**Status:** Planned
**Related product document:** [WRITER_EXPERIENCE.md](WRITER_EXPERIENCE.md)

This document is the delivery plan for taking Kali UX Writer from an approved idea to a stable product. The product document defines the experience and boundaries; this document defines the work, milestones, dependencies, and release gates.

## Delivery principles

- Build the polished Kali UX experience first; do not make LibreOffice’s interface the product surface.
- Deliver a small, reliable writing workflow before adding office-suite breadth.
- Treat document safety and compatibility as release-blocking concerns.
- Keep editing, file browsing, and format conversion behind separate boundaries.
- Validate every phase on Kali XFCE/X11, with keyboard, mouse, touchpad, HiDPI, and multi-monitor use.

## Phase 0 — Product definition and research

### Goal

Turn the vision into an implementation-ready specification.

### Milestones

- Define create, open, edit, save, reopen, export, print, recover, and advanced-editor workflows.
- Prioritize features into essential, important, later, and out of scope.
- Define the MVP format policy and the compatibility promise for each format.
- Produce layouts for the start screen, editor, toolbar, dialogs, status bar, and error states.
- Define shortcuts, accessibility requirements, theme behaviour, touchpad behaviour, and HiDPI rules.
- Test the proposed workflow with representative Windows-to-Linux users.

### Deliverables

Approved product specification, interaction map, initial designs, format policy, risk register, and MVP scope.

### Exit gate

Implementation can begin without unresolved major product or interaction decisions.

## Phase 1 — Technical spike and architecture

### Goal

Prove the editor and document technology choices before building the product.

### Milestones

- Create the `features/writer/` boundary and `kali-ux writer` command contract.
- Evaluate GTK3 editing and rendering approaches.
- Prototype rich text, headings, lists, selection, undo/redo, images, and page-like rendering.
- Test candidate persistence formats with representative documents.
- Define a format-adapter interface independent of GTK widgets.
- Define document states: new, clean, dirty, saving, saved, failed, and recovering.
- Measure startup, typing latency, memory, and rendering performance.

### Deliverables

Architecture decision record, technical spike, adapter contract, performance baseline, dependency review, and security review.

### Exit gate

The selected approach supports the MVP without unacceptable latency, data-loss risk, or dependency complexity.

## Phase 2 — Application shell and safe document lifecycle

### Goal

Build a dependable application around the editor.

### Milestones

- Add GTK3 startup, window lifecycle, title updates, menus, and close handling.
- Implement New, Open, Save, Save As, Close, and Quit.
- Implement dirty-state tracking and unsaved-change prompts.
- Add atomic saves, temporary files, backups, and recovery handling.
- Add recent documents through XDG/GTK mechanisms.
- Add actionable error dialogs.
- Test lifecycle transitions and file-operation failures.

### Exit gate

Normal create/edit/save/reopen flows do not lose data, and expected failures have clear user responses.

## Phase 3 — Focused writing MVP

### Goal

Deliver the first coherent, polished writing experience.

### Milestones

- Build the document canvas with comfortable typography, cursor, focus, and selection behaviour.
- Add style, font size, bold, italic, underline, text colour, alignment, lists, indent, undo, redo, and find.
- Ensure primary actions work from the keyboard.
- Add headings, paragraphs, basic styles, links, and page breaks.
- Add New Document, Open, Recent Documents, and template-ready start screen states.
- Add reliable status information such as word count.
- Add initial print and PDF-export entry points.
- Apply Kali UX design tokens and shared interaction patterns.

### Exit gate

A new user can complete the primary writing journey without instruction, and the interface matches the approved design.

## Phase 4 — Practical documents

### Goal

Make Writer suitable for everyday letters, reports, and school/work documents.

### Milestones

- Add margins, paper size, orientation, page numbering, and page-oriented layout.
- Add tables, images, hyperlinks, headers, footers, and metadata.
- Add reusable styles and a small set of templates.
- Add spell checking and language selection.
- Add print preview and improve PDF fidelity.
- Add autosave, crash recovery, and a recovery screen.

### Exit gate

Common documents can be created, saved, reopened, printed, and exported without obvious defects.

## Phase 5 — Format compatibility

### Goal

Provide responsible interoperability with users’ existing documents.

### Milestones

- Implement DOCX import/export behind an isolated adapter.
- Build fixtures for text, styles, lists, tables, images, links, headers, footers, and page breaks.
- Test round trips across Writer, LibreOffice, and Microsoft Word-generated documents.
- Classify features as exact, acceptable, lossy-with-warning, or unsupported.
- Warn before saving when content may be lost or altered.
- Ensure failed imports never overwrite originals.
- Add the approved ODT, RTF, plain-text, Markdown, and HTML workflows.

### Exit gate

Common supported DOCX documents round-trip acceptably, and known lossy cases are tested and clearly communicated.

## Phase 6 — Kali UX desktop integration

### Goal

Make Writer feel native to the Kali UX desktop.

### Milestones

- Add Writer to the Control Center.
- Add Open With and New Document actions to Kali UX Files.
- Add explicit, reversible file-association controls.
- Add XDG desktop entries, MIME declarations, icons, and recent-document integration.
- Integrate snapping, remembered geometry, notifications, themes, and multi-monitor behaviour.
- Ensure coexistence with Thunar and LibreOffice without silently changing defaults.
- Add a clearly labelled advanced-editor handoff where LibreOffice is installed.
- Document configuration, uninstall, and purge behaviour.

### Exit gate

Writer can be discovered, launched, opened from Files, and used beside existing applications without integration regressions.

## Phase 7 — Usability, accessibility, and polish

### Goal

Achieve the clean, intuitive quality that differentiates Writer from a raw editor or wrapped office application.

### Milestones

- Test with Windows-to-Kali and experienced Linux users.
- Fix confusing labels, hierarchy, defaults, focus order, and destructive-action wording.
- Validate keyboard-only use, screen-reader exposure where supported, high contrast, and font scaling.
- Validate 100%, 125%, 150%, and 200% scaling and multi-monitor layouts.
- Tune startup, typing, scrolling, selection, image insertion, and large-document performance.
- Standardize empty, loading, warning, error, recovery, and success states.

### Exit gate

Users complete core tasks confidently, with no unresolved high-severity usability, accessibility, or performance issue.

## Phase 8 — Verification and release candidate

### Goal

Prove that Writer is safe to ship.

### Milestones

- Add unit tests for document state, formatting, adapters, recovery, and recent documents.
- Add GTK, file-dialog, Open With, association, and lifecycle integration tests.
- Test malformed files, permission errors, full disks, interrupted saves, missing dependencies, and missing dictionaries.
- Run static analysis, dependency/license review, packaging checks, and security review.
- Validate clean install, upgrade, reinstall, remove, and purge flows.
- Prepare release notes, user documentation, troubleshooting, known limitations, and rollback guidance.

### Exit gate

Release-blocking tests pass, packaging is reproducible, and all remaining limitations are documented and accepted.

## Phase 9 — Stable release and maintenance

### Goal

Release responsibly and maintain the product.

### Milestones

- Release with an explicit maturity label if needed.
- Prioritize data-loss, compatibility, crash, and integration issues.
- Maintain a regression corpus for every fixed format or rendering bug.
- Publish upgrade notes when document behaviour or file associations change.
- Review new features only after Writer is stable.
- Consider additional office applications only after the Writer workflow is proven.

### Exit gate

Writer has a repeatable maintenance process and no unresolved critical data-loss, security, or packaging issue.

## Cross-phase quality gates

- Failed saves or conversions never silently overwrite source documents.
- File associations, defaults, startup, and advanced-editor handoff are opt-in and reversible.
- Writer owns editing and document state; Kali UX Files owns browsing and file operations.
- Slow work never blocks the GTK main loop.
- The feature introduces no telemetry, cloud requirement, or privileged service.
- Every supported workflow and known limitation is documented.
- The Debian package installs, upgrades, removes, and purges cleanly.

## Final product gate

Kali UX Writer is complete when it is a coherent writing product: familiar to Windows users, respectful of Linux conventions, safe with documents, integrated with Kali UX, honest about compatibility, visually polished, tested on the target desktop, and maintainable after release.
