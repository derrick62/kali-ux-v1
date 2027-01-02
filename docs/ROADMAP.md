# Kali UX — Development Roadmap

**Current baseline:** `0.4.0`  
**Product direction:** a cohesive desktop experience for Kali XFCE/X11 focused on window navigation, tiling, and file browsing—not a Control Center full of unrelated utilities.

## Product principles

- Integrate with XFCE, `xfwm4`, Thunar, and GIO; do not replace the desktop environment.
- Share platform services and keep feature responsibilities separate.
- Make gestures, shortcuts, overlays, and file operations predictable, cancellable, and keyboard-accessible.
- Respect user configuration, XDG paths, privacy, and system ownership.
- Keep documentation strictly aligned with available features.

## Completed milestones

- **Phase A — Product and architecture foundation:** Core configuration, XDG paths, five-state lifecycle contract, shared `WindowService`, design tokens, and read-only diagnostics.
- **Phase B — Core desktop suite (`0.3.0-beta.1`):** SwipeSwitch, shared Gesture Control & conflict scanning, Task View, Window Peek, Snap Assist (top-center Snap Bar, edge-drop watcher, `Super+Z` Snap Layouts, `Super+Arrow` native tiling), modernized GTK3 Control Center, and reproducible Debian `.deb` packaging.
- **Phase C — Kali UX Files (`0.4.0`):** Standalone Windows 11-inspired GTK3/GIO file explorer (`kali-ux files`) with tabs, breadcrumbs, live search, Detailed List & Icons Grid views, rubber-band multi-selection, drag-and-drop, X11 clipboard interop with Thunar, built-in async Transfer Card, native archive compress/extract, side-opening Open With & Set Default App, 3-tab Properties (`chmod +x`, checksums), Details pane, Control Center integration, and resilient `Super+E` Thunar fallback.

## Current & upcoming priorities

### Planned product direction — Kali UX Writer

Kali UX Writer is a planned polished document-writing experience for Windows users moving to Kali. The objective is not merely to launch LibreOffice: Kali UX should own a focused, familiar writing workflow while using isolated compatibility adapters and retaining LibreOffice as an optional advanced path. The staged plan, first milestone, architecture boundary, and definition of done are documented in [WRITER_EXPERIENCE.md](WRITER_EXPERIENCE.md).

- **Phase 0:** interaction design, document model, persistence format, and compatibility boundaries.
- **Phase 1:** focused GTK3 writing MVP with basic rich text, local files, recent documents, and Kali UX Files integration.
- **Phase 2:** practical documents, DOCX adapter, spell checking, templates, recovery, and page layout.
- **Phase 3:** desktop integration and advanced-editor handoff.
- **Phase 4:** user validation, performance, accessibility, and selective expansion.

### Target-desktop stabilization & acceptance

- Continue live Kali XFCE/X11 validation across multi-monitor and HiDPI (125% / 150%) setups.
- Validate Kali UX Files against large directories, removable USB volumes, GVfs/SFTP/SMB mounts, copy conflicts, and transfer cancellation.
- Validate SwipeSwitch physical touchpad feel, rapid reversals, and coexistence with existing gesture handlers.
- Validate Snap Assist across CSD/non-CSD windows, panels/work areas, and multi-monitor layouts.

### Engineering hardening & packaging maturity

- Add automated X11/XFCE integration tests in a controlled session.
- Evaluate long-term gesture input provider alternatives beyond `libinput debug-events`.
- Test clean `apt install`, upgrade (`0.3.0~b1` -> `0.4.0`), reinstall, and `apt remove`/`purge` lifecycles on a clean Kali VM.
- Consider a signed APT repository once package lifecycle tests are automated.

### Compatibility expansion (future)

- Investigate additional X11 desktops and Wayland through separate platform adapters (Wayland requires compositor-specific window and input APIs).

## Definition of done

A feature is complete only when its specification, implementation, automated tests, target-desktop checks, failure handling, documentation, and packaging impact have been reviewed.
