# Kali UX Writer — Product and Delivery Plan

**Status:** Implemented (Release Candidate — Phases 1–8 verified)
**Initial platform:** Kali Linux / XFCE / X11 / GTK3
**Primary audience:** Windows users who are new to Kali or Linux

## 1. Purpose

Kali UX Writer is intended to provide a familiar, calm, and polished document-writing experience inside Kali UX. It is not intended to turn Kali into Windows or reproduce every part of Microsoft Word. It should bring the best of familiar Windows document workflows to Kali while preserving Linux conventions, user control, privacy, and the existing Kali UX architecture.

The goal is an experience that feels immediately understandable: a user should be able to create, open, edit, save, print, and export a document without first learning Linux-specific workflows or navigating an intimidating office suite.

## 2. The problem

LibreOffice provides broad office compatibility, but its default Writer experience does not always feel as clean, focused, or intuitive as Microsoft Word. Simply launching LibreOffice therefore solves application availability, not the Kali UX product problem.

Kali UX Writer must own the primary interaction design: layout, toolbar hierarchy, document start screen, dialogs, defaults, shortcuts, visual language, and integration with Kali UX Files. Compatibility engines may be used behind that experience, but they must not define it.

## 3. Desired end state

The end state is a polished, native-feeling Kali UX writing application with:

- A focused Word-like document workspace and a restrained ribbon-style toolbar.
- Familiar New, Open, Save, Save As, Print, Undo, Redo, Find, and Export actions.
- Recent documents, templates, recovery, autosave, and clear unsaved-change handling.
- Page layout, headings, lists, tables, images, links, headers, footers, and basic styles.
- Spell checking, keyboard accessibility, sensible shortcuts, and good touchpad/mouse behaviour.
- Reliable support for `.docx`, `.odt`, `.rtf`, `.txt`, Markdown, and PDF export, with clear format limitations.
- Tight integration with Kali UX Files, XDG recent documents, desktop file associations, and the Control Center.
- Consistent Kali UX design tokens, notifications, window management, and privacy expectations.
- A simple default experience for new users and an explicit path to advanced editing when needed.

This is a product direction, not a promise that every Word feature will be implemented. Feature depth should follow user value and compatibility risk.

## 4. What we are starting with

The first implementation is a **Kali UX Writer shell and focused editor prototype**, not a full office suite and not a LibreOffice re-theme.

The first milestone should establish:

1. A new `kali-ux writer` application entry point.
2. A clean GTK3 document window with a title bar, document canvas, status bar, and focused formatting toolbar.
3. New, Open, Save, Save As, Close, Undo, Redo, Find, and Print/Export actions.
4. Plain text and basic rich-text editing with headings, bold, italic, underline, lists, alignment, and font size.
5. Local document loading and saving with safe temporary files and unsaved-change prompts.
6. Recent-document handling and integration with Kali UX Files’ Open With flow.
7. A documented compatibility boundary: initial files may be `.odt`, `.html`, `.rtf`, or another deliberately selected format while DOCX support is validated.

The first milestone is successful when the writing flow feels coherent and polished, even before advanced document compatibility is complete.

## 5. Delivery phases

### Phase 0 — Product and interaction foundation

- Define the visual language, toolbar hierarchy, document start screen, empty states, dialogs, and keyboard map.
- Confirm the first supported document model and persistence format.
- Produce representative workflows for a Windows-to-Kali user: create, open, edit, save, reopen, and export.
- Establish accessibility, performance, privacy, and failure-handling requirements.

### Phase 1 — Focused writing MVP

- Deliver the first implementation described in “What we are starting with”.
- Keep the editor focused on writing rather than attempting to reproduce Word’s entire ribbon.
- Add automated tests for document state, file operations, dirty-state prompts, and format failures.
- Integrate the application with the existing Kali UX Files and Control Center boundaries.

### Phase 2 — Practical documents

- Add page-oriented layout, styles, tables, images, hyperlinks, headers, footers, and page numbering.
- Add templates, document recovery, autosave controls, spell checking, and improved print preview.
- Add robust `.docx` import/export through a replaceable compatibility adapter.
- Show non-destructive warnings when a format cannot preserve a document feature exactly.

### Phase 3 — Kali UX desktop integration

- Add file associations and “New document” actions through XDG desktop integration.
- Add recent documents and templates to Kali UX Files and the Control Center.
- Support consistent snapping, window state, notifications, theme behaviour, and multi-monitor use.
- Provide an optional advanced-editor action for users who need LibreOffice’s full feature set.

### Phase 4 — Polish and expansion

- Validate the complete experience with new-to-Linux users and experienced Kali users.
- Improve startup time, rendering quality, HiDPI behaviour, keyboard navigation, and recovery.
- Add only high-value features justified by feedback and maintainability.
- Consider a broader office family only after Writer is stable and coherent.

## 6. Architecture direction

Writer should be a separate feature boundary, not logic embedded in the Control Center or Files feature:

```text
Kali UX Writer GTK3 window
        |
Writer presentation and commands
        |
Document model + editor state
        |
Document format adapters / persistence
        |
XDG, GTK, printing, spell-check, and Kali UX services
```

The document model should be independent from the GTK widgets where practical. File formats should be implemented behind adapters so that the initial editor can evolve without locking the whole application to one compatibility library.

Kali UX Files remains responsible for browsing and file operations. Writer owns editing and document state. The two features communicate through normal Open With, recent-document, and desktop-integration contracts.

## 7. Compatibility strategy

Compatibility is important, but it must not force the first release to copy LibreOffice’s interface or become a full Word clone.

- Prefer an open, well-defined internal document representation.
- Start with a format that can be saved reliably and tested thoroughly.
- Add DOCX through an isolated import/export adapter once basic editing is stable.
- Preserve content where possible and warn clearly where a format cannot preserve layout or features.
- Keep LibreOffice available as an optional advanced compatibility path rather than making it the default experience.

## 8. Explicit non-goals

The initial project will not attempt to:

- Replace Microsoft Word feature-for-feature.
- Implement a complete office suite before Writer is proven.
- Rebuild every DOCX layout rule immediately.
- Hide or modify the user’s existing LibreOffice installation.
- Change default file associations without explicit user consent.
- Become a background service, telemetry system, or privileged component.

## 9. Success criteria

The feature is progressing successfully when:

- A Windows user can create and save a document without instruction.
- The primary interface feels calmer and more focused than the default LibreOffice Writer experience.
- Common documents open, edit, save, and reopen without data loss.
- The application integrates naturally with Kali UX Files and the desktop.
- Unsupported or lossy operations are explained before they cause surprises.
- The editor remains responsive with normal documents and behaves correctly on GTK3/XFCE/X11.

## 10. Definition of done for the first release

The first Writer release requires a reviewed specification, implemented application boundary, automated document and file-operation tests, target-desktop validation, recovery and failure handling, user-facing documentation, and Debian packaging updates. It must be installable and removable without silently changing unrelated desktop defaults.

## 11. Implementation plan

The complete phase-by-phase delivery plan is maintained separately in [WRITER_IMPLEMENTATION_PLAN.md](WRITER_IMPLEMENTATION_PLAN.md). This document remains the product and experience definition; the implementation plan is the execution baseline.

<!--

This plan takes Writer from an idea to a stable, maintainable product. Each phase has a concrete exit gate. Work should not move to the next phase merely because code exists; the user workflow, failure behaviour, compatibility, and packaging must also be ready.

### Phase 0 — Product definition and research

**Objective:** Turn the product direction into an implementation-ready specification.

**Milestones:**

- Define the primary user journeys: create, open, edit, save, reopen, export, print, recover, and hand off to an advanced editor.
- Document the Windows-to-Kali transition assumptions without copying Windows branding or proprietary UI elements.
- Create a feature priority matrix: essential, important, later, and explicitly out of scope.
- Define the supported document formats for the MVP and the compatibility promise for each format.
- Produce low-fidelity layouts for the start screen, editor window, toolbar, dialogs, status bar, and error states.
- Define keyboard shortcuts, accessibility expectations, touchpad behaviour, theme rules, and HiDPI requirements.
- Interview or test the workflows with representative Windows-to-Linux users before implementation.

**Deliverables:** Approved product specification, interaction map, initial screen designs, format policy, risk register, and release scope.

**Exit gate:** A developer can implement the MVP without making major product or interaction decisions during coding.

### Phase 1 — Technical spike and architecture baseline

**Objective:** Prove the document and UI technology choices before committing to a large implementation.

**Milestones:**

- Create the `features/writer/` feature boundary and `kali-ux writer` command contract.
- Evaluate GTK3 text/document capabilities and select the initial editor model.
- Build small prototypes for rich text, headings, lists, selection, undo/redo, images, and page-like rendering.
- Test candidate persistence formats and document libraries with representative documents.
- Establish a format-adapter interface independent of GTK widgets.
- Define document state transitions: new, clean, dirty, saving, saved, failed, and recovering.
- Measure startup, typing latency, memory use, and rendering behaviour on the target Kali environment.

**Deliverables:** Architecture decision record, working technical spike, format adapter contract, performance baseline, and dependency/security review.

**Exit gate:** The chosen editor approach can support the MVP without unacceptable typing latency, data-loss risk, or dependency complexity.

### Phase 2 — Application shell and document lifecycle

**Objective:** Build a reliable application around the editor before adding extensive formatting.

**Milestones:**

- Add GTK3 application startup, window lifecycle, menus, title updates, and close handling.
- Implement New, Open, Save, Save As, Close, and Quit commands.
- Implement dirty-state tracking and unsaved-change prompts.
- Add atomic saves, temporary files, backup handling, and safe failure recovery.
- Add recent-document tracking using the appropriate XDG/GTK mechanisms.
- Add basic error dialogs that explain what happened and what the user can do next.
- Add unit tests for lifecycle transitions and file-operation failure cases.

**Deliverables:** A stable shell capable of creating, editing, saving, reopening, and safely closing documents.

**Exit gate:** No normal create/edit/save/reopen flow loses data, and all expected failure paths have a user-readable response.

### Phase 3 — Focused writing MVP

**Objective:** Deliver the first coherent, polished writing experience.

**Milestones:**

- Implement the document canvas with comfortable typography, spacing, focus, selection, and cursor behaviour.
- Add the primary toolbar: style, font size, bold, italic, underline, text colour, alignment, lists, indent, undo, redo, and find.
- Add keyboard shortcuts and ensure every primary action is usable without a mouse.
- Add headings, paragraphs, lists, basic styles, hyperlinks, and basic page breaks.
- Add a clean start screen with New Document, Open, Recent Documents, and Templates placeholders.
- Add status information such as page/word count where reliable.
- Add print and PDF-export entry points, even if the first implementation has limited layout support.
- Apply Kali UX design tokens and ensure the application remains visually consistent with the Control Center and Files.

**Deliverables:** A usable Writer MVP suitable for internal testing and demonstration.

**Exit gate:** A new user can complete the primary writing journey without documentation, and the interface meets the approved interaction specification.

### Phase 4 — Practical document features

**Objective:** Make Writer useful for everyday documents rather than only notes and simple text.

**Milestones:**

- Add page-oriented layout with margins, paper size, orientation, and page numbering.
- Add tables with insertion, resizing, text entry, and basic formatting.
- Add images with insertion, resizing, alignment, and predictable save/reopen behaviour.
- Add headers, footers, links, bookmarks, and basic document metadata.
- Add reusable styles and a small set of high-quality templates.
- Add spell checking with language selection and graceful handling when dictionaries are missing.
- Add print preview and improve PDF output fidelity.
- Add autosave, crash recovery, and a recovery screen for interrupted sessions.

**Deliverables:** A practical everyday document editor with reliable recovery and print/export behaviour.

**Exit gate:** Common letters, reports, and simple school/work documents can be created, saved, reopened, printed, and exported without obvious defects.

### Phase 5 — DOCX and format compatibility

**Objective:** Provide responsible interoperability with documents users already have.

**Milestones:**

- Implement DOCX import/export through an isolated adapter.
- Build a fixture corpus covering text, styles, headings, lists, tables, images, links, headers, footers, and page breaks.
- Compare round-trip results across Writer, LibreOffice, and representative Microsoft Word-generated files.
- Define preservation levels for each feature: exact, acceptable, lossy-with-warning, or unsupported.
- Show a warning before saving when content may be lost or altered.
- Ensure failed imports never overwrite the original file and provide an actionable error.
- Add support for the selected ODT, RTF, plain text, Markdown, and HTML workflows according to the approved format policy.

**Deliverables:** Compatibility adapter, fixture corpus, round-trip test suite, format support matrix, and user-facing compatibility warnings.

**Exit gate:** Supported common DOCX documents round-trip acceptably, and every known lossy case is tested and communicated clearly.

### Phase 6 — Kali UX integration

**Objective:** Make Writer feel like a native part of the Kali UX desktop experience.

**Milestones:**

- Add Writer to the Control Center with status, launch, and preference controls.
- Add Open With and New Document actions to Kali UX Files.
- Add explicit, reversible file-association controls for supported formats.
- Add XDG desktop entries, MIME declarations, icons, and recent-document integration.
- Integrate window snapping, remembered geometry, notifications, theme changes, and multi-monitor behaviour.
- Ensure Writer coexists with Thunar and LibreOffice without changing defaults silently.
- Add a clearly labelled “Open in advanced editor” path where LibreOffice is installed.
- Document uninstall and purge behaviour for all Writer configuration and caches.

**Deliverables:** A complete desktop-integrated Writer experience with reversible user choices.

**Exit gate:** Writer can be discovered, launched, opened from Files, and used alongside existing applications without desktop integration regressions.

### Phase 7 — Usability, accessibility, and visual polish

**Objective:** Achieve the polish that distinguishes the feature from a raw editor or wrapped office application.

**Milestones:**

- Run structured usability tests with Windows-to-Kali users and experienced Linux users.
- Fix confusing labels, hierarchy, defaults, dialogs, focus order, and destructive-action wording.
- Validate keyboard-only operation, screen-reader exposure where supported, high contrast, font scaling, and colour contrast.
- Validate 100%, 125%, 150%, and 200% display scaling and multiple monitor arrangements.
- Tune startup, typing, scrolling, selection, image insertion, and large-document performance.
- Establish consistent empty, loading, warning, error, recovery, and success states.
- Review visual consistency against the rest of Kali UX and remove accidental complexity.

**Deliverables:** Usability findings, resolved polish backlog, accessibility review, performance report, and final interaction approval.

**Exit gate:** Test users can complete core tasks confidently, and no known high-severity usability, accessibility, or performance issue remains.

### Phase 8 — Verification, packaging, and release candidate

**Objective:** Prove that Writer is safe to ship as part of Kali UX.

**Milestones:**

- Add unit tests for document state, formatting commands, adapters, recovery, and recent documents.
- Add integration tests for GTK actions, file dialogs, Open With, associations, and desktop lifecycle.
- Run target-desktop checks on Kali XFCE/X11, including clean installs and upgrades.
- Test malformed files, permission errors, full disks, interrupted saves, missing dependencies, and absent dictionaries.
- Run static analysis, dependency/license review, packaging checks, and security review.
- Build and install the Debian package in a clean environment.
- Verify install, upgrade, reinstall, remove, and purge behaviour.
- Prepare release notes, user documentation, troubleshooting guidance, and known limitations.

**Deliverables:** Release-candidate package, test report, compatibility report, security review, documentation, and rollback plan.

**Exit gate:** All release-blocking tests pass, packaging is reproducible, and unresolved limitations are documented and acceptable.

### Phase 9 — Stable release and post-release maintenance

**Objective:** Release responsibly and improve based on real usage.

**Milestones:**

- Release behind an explicit feature maturity label if the broader Kali UX release requires it.
- Monitor user-reported data-loss, compatibility, crash, and integration issues with priority on document safety.
- Triage issues into urgent fixes, compatibility improvements, usability improvements, and future features.
- Maintain a regression document corpus for every fixed format or rendering bug.
- Publish upgrade notes when document behaviour or file associations change.
- Review whether additional office applications or advanced features are justified only after Writer is stable.

**Deliverables:** Stable release, issue triage process, regression corpus, maintenance schedule, and next-version roadmap.

**Exit gate:** Writer has a repeatable maintenance process and no unresolved critical data-loss, security, or packaging issue.

## 12. Cross-phase quality gates

These requirements apply throughout the project:

- **Data safety:** Never overwrite a source document during a failed conversion or save. Prefer recovery and explicit confirmation.
- **User control:** File associations, default applications, startup behaviour, and advanced-editor handoff are opt-in and reversible.
- **Architecture:** Writer owns editing and document state; Kali UX Files owns browsing and file operations; compatibility is adapter-based.
- **Accessibility:** Primary workflows remain keyboard-accessible and usable with standard GTK accessibility tools.
- **Performance:** Typing and selection must remain responsive; slow operations must not block the GTK main loop.
- **Privacy:** No telemetry, cloud requirement, or privileged service is introduced.
- **Documentation:** Every supported workflow and known limitation is documented before release.
- **Packaging:** The feature must install, upgrade, remove, and purge cleanly with the rest of Kali UX.

## 13. Final product definition

The implementation is complete when Kali UX Writer is more than an editor that happens to run on Kali. It must be a coherent, familiar writing product: approachable for a Windows user, respectful of Linux conventions, safe with documents, integrated with the Kali UX desktop, honest about compatibility, and maintainable by the project after release.
-->

