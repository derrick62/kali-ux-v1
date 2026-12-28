# Changelog

All notable project changes are recorded here. This file begins with the foundation scaffold; it does not imply that the planned features are implemented.

## [0.1.0] - 2026-11-19

### Added
- Initial Kali UX product and engineering foundation.
- Product specification, roadmap, architecture, feature inventory and design principles.
- Testing, development, research, security/privacy and packaging guidance.
- Initial Python package, CLI version command and smoke test.
- Architecture Decision Records for project scope, modular architecture, platform baseline, gesture arbitration, UI toolkit and packaging direction.

### Status
- No desktop enhancement feature is claimed as complete by this scaffold.
- SwipeSwitch integration remains subject to the dedicated audit.

## 0.3.0-alpha.1 — Interactive prototype

- Added GTK3 Control Center with Overview, Windows, Clipboard, Applications, Productivity and Settings pages.
- Added user-triggered window activation, Task View, eight snap presets, session-only clipboard capture/search/copy/clear, application search/launch, XFCE settings shortcuts, focus-mode controls and named layout snapshots.
- Added `kali-ux gui` / `kali-ux-gui` launch commands and a desktop-entry template.
- Preserved the original SwipeSwitch documentation under `docs/swipeswitch/`.
- Added installation and prototype-operation guides.
- Explicitly retained the known SwipeSwitch acceptance failures and platform validation requirements.


## 0.3.0-alpha.2 — Engineering remediation

- Consolidated live gesture events into `events.py` and removed the unused legacy state machine.
- Corrected reversal semantics and added cancellation for finger-count changes and interrupted gesture begins.
- Added detached process launching for graphical applications so Control Center actions do not block or time out their child apps.
- Hardened focus-mode restoration and layout snapshot validation, privacy and atomic writes.
- Improved active-monitor work-area selection for Snap Assist.
- Reformatted the Python codebase, resolved Ruff lint findings and expanded service/gesture tests.
- Updated implementation, verification and development documentation to match the current source.


## 0.3.0-alpha.3 — Baseline review corrections

- Centralized GTK namespace loading and explicitly pinned GDK 3 alongside GTK 3, libwnck 3 and Pango 1.0 to prevent accidental GTK4/GDK4 selection.
- Removed the unused legacy gesture state machine and its stale expected-failure tests; the live recognizer is the only gesture lifecycle implementation.
- Added a regression test for the GTK namespace selection order.
- Corrected release documentation and verification counts to match the source and actual test run.
- Updated package metadata to use the SPDX `MIT` license identifier and a current setuptools build requirement.
- Kept desktop integration limitations explicit; no live touchpad, compositor, multi-monitor or Debian package lifecycle acceptance is claimed.


## 0.3.0-alpha.4 — Control Center foundation

- Connected the GTK Control Center to `ControlCenterModel` for feature preference management.
- Added capability-aware feature availability, separating implementation maturity, availability and enabled preference.
- Prevented enabling planned or unavailable features while always allowing users to disable a saved preference.
- Added atomic, owner-only configuration writes and strict boolean validation for feature enabled settings.
- Replaced notebook tabs with GTK stack/sidebar navigation and added Features, Appearance, Gestures, Privacy, Diagnostics and About sections.
- Gated feature controls using saved preferences and runtime availability; toggles do not start services or change system settings.
- Added model/configuration regression tests and updated the development roadmap to put Control Center before SwipeSwitch integration.

## 0.3.0-beta.1 — Focused suite, modernized Control Center, and portable Debian package

- **Focused scope:** Removed Clipboard History, Application Launcher, Layout Memory, Quick Panel, and Focus Tools to keep the suite tightly focused on **SwipeSwitch + Task View + Window Peek + Snap Assist + Modernized Control Center**.
- **Core architecture:** Added GTK-free `WindowService` (`services/windows.py`), 5-state `FeatureLifecycleManager` (`core/lifecycle.py`), `EventBus` (`core/events.py`), `ShortcutRegistry` (`services/shortcuts.py`), `NotificationService` (`services/notifications.py`), `DesignTokens` (`design/tokens.py`), and `ControlCenterController` (`control_center/controller.py`), documented in ADRs `0010`–`0012`.
- **SwipeSwitch (`v0.3.7` UI, X11 fixes & login autostart):** Ported `ThemeManager`, `AnimationMixer`, `LayoutEngine`, cached `Card` strip, and `BACKDROP_DOWNSCALE = 4` blurred desktop backdrop; fixed X11 timestamps via `GdkX11.x11_get_server_time`; added `workspace_wrap`, live config save/`SIGHUP` reload, PID tracking, and opt-in XDG login autostart (`kali-ux swipeswitch --autostart on|off|status`).
- **Windows 11-style Snap Assist:** Added 6 screen-adaptive multi-pane Snap Layout templates (`layouts.py`), visual layout diagrams (`diagrams.py`), `SnapLayoutPicker` (`Super+Z`), top-center `TopDragBarTracker` (`24px` band, `150ms` dwell, window-move guard, drop-on-pane), `SnapEdgeWatcher` (`kali-ux snap --watch`) with `Button1` drop detection, `seed_missing()` baseline tracking, and `resize_only` guard, `SnapAssistOverlay` (MRU ordering, lazy thumbnails, uniform `16:9` framing, `1–9` quick-pick hotkeys, sub-zone reflow, quarter chaining), `_NET_FRAME_EXTENTS` + `_GTK_FRAME_EXTENTS` alignment, native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart.
- **Thumbnails & Window Peek:** Upgraded `thumbs.py` with `HYPER` scaling, X11 error trapping (`error_trap_push`/`pop_ignored`), `is_viewable()` + solid-black/transparent frame rejection, and a short-lived in-memory LRU cache.
- **Modernized Control Center & Packaging:** Refocused to **SwipeSwitch + Snap Assist + Diagnostics + About** (`Gtk.Application` `org.kali.KaliUX`) with an icon navigation rail, inset preference groups, semantic status pills, developer/maintainer About card, custom `kali-ux.svg` logo, and cross-distro Debian `.deb` packaging (`debian/`, `python3-tomli` fallback, optional `xfconf` `Recommends:`, `./scripts/build-deb.sh`).
- **Automated verification:** **106 passed, 0 failed** (`pytest` and `compileall`).

### Remaining acceptance

Live physical touchpad input/permissions, multi-monitor geometry, compositor edge cases, and `apt install`/`remove` lifecycle still require final manual acceptance on the target Kali XFCE/X11 desktop. No APT repository or systemd user unit is shipped; user login autostart is strictly opt-in via `~/.config/autostart/`.

## 0.4.0 — Kali UX Files, Control Center Integration & Desktop Polish

**Release Date:** 2026-12-27 · **Package:** `dist/kali-ux_0.4.0_all.deb` · **Automated tests:** `171 passed`

### Highlights

- **Kali UX Files (`kali-ux files`):** A Windows 11-inspired, native GTK3/GIO file explorer built specifically for Kali Linux XFCE that coexists cleanly with Thunar and native desktop services.
- **Navigation & Tab Experience:**
  - Multi-tab window with scrollable tab strip, drag-to-reorder (stable tab IDs), `Ctrl+T` (opens **Home**), `Ctrl+W` (permanent close; closing the last tab closes the window), `Ctrl+Tab` / `Ctrl+Shift+Tab`, and `Ctrl+1..9` tab jump.
  - New windows always open fresh on **Home** while restoring your saved window geometry and UI preferences.
  - Interactive breadcrumb address bar with `Ctrl+L` editable path entry, `Alt+Left`/`Alt+Right` + mouse thumb buttons (8 & 9), `Alt+Up`/`Backspace`, per-folder scroll-position memory, and automatic selection + scroll-into-view of the folder you just exited.
  - Per-tab folder-scoped live search (`Ctrl+F`) with explicit empty-match state and type-ahead quick jump.
- **Views, Icons & Selection:**
  - **Detailed List** (default, with clickable `Name | Date Modified | Type | Size` sort headers) and compact **Icons Grid** (`Ctrl+MouseWheel` Small/Medium/Large zoom), both using real themed `Gio.content_type_get_icon()` MIME icons and async thumbnails.
  - Standard mouse interaction: single-click select, double-click open, `Ctrl+Click` toggle, `Shift+Click` range select, full-canvas rubber-band (marquee) selection in both List and Icon views, and drag-and-drop (`text/uri-list`) onto folders, breadcrumbs, sidebar places, tabs, and external apps.
- **File Operations & Transfer Card:**
  - Fully asynchronous, cancellable GIO operations off the GTK thread: **Create Folder**, **New Empty File**, **Rename** (with filename-stem pre-selection), **Copy / Cut / Paste** (same-folder Copy+Paste auto-duplicates without a conflict prompt), **Duplicate**, **Move to Trash**, **Trash view (`trash:///`)** with **Restore** & **Empty Trash**, confirmed **Permanent Delete (`Shift+Delete`)**, **Undo (`Ctrl+Z`)**, and **Make Link** (symlinks).
  - Real X11 desktop clipboard interoperability (`x-special/gnome-copied-files` + `text/uri-list`) with Thunar and multiple Kali UX Files windows.
  - Built-in **Transfer Card** with percentage, bytes transferred, live transfer speed, ETA, Cancel button, and active-transfer window-close guard.
- **Native Archives, Open With & Properties:**
  - Native **Compress…** (`.zip`, `.tar.gz`, `.tar.xz`), **Extract Here**, and **Extract To…** with zip-slip path-traversal protection and automatic tarbomb subfolder wrapping.
  - Cursor-anchored context menus with side-opening **Open With ▸**, **New ▸**, and **Send To ▸** (Desktop link, Quick Access, mounted USB drives) displaying real full-color `Gio.AppInfo` icons.
  - Searchable **Choose Another Application / Set Default App** dialog (`set_as_default_for_type`) for setting defaults like `.mp4`, `.mkv`, or `.pdf`, wired into **Open With ▸**, **Properties → General (`Opens with: [Change…]`)**, and automatic fallback when a file has no default app.
  - 3-tab **Properties (`Alt+Enter`)** dialog (**General**, **Permissions** with live **`chmod +x`** toggle, and async **SHA-256 / MD5 Checksums**), plus **Open Terminal Here (`F4`)** and **Run in Terminal** for executables.
- **Home, Details Pane & Popover Polish:**
  - User-curated **Quick Access** synced with `~/.config/gtk-3.0/bookmarks`, toggleable **Hide Recent Files on Home** (in both Files and Control Center), ejectable removable volumes, toggleable **Details** pane (`Alt+P`, off by default) with async metadata, thumbnails, symlink targets, and bounded UTF-8 text snippets, plus grouped checkboxes in the **More Options (`⋯`)** and **Sort** popovers.
- **Control Center & Resilient `Super+E` Integration:**
  - Registered `files` in the feature registry and added a dedicated **Files** page to `kali-ux gui` (Launch, opt-in reversible **Default File Manager** toggle, opt-in **`Super+E`** shortcut, and **Show recent files on Home**).
  - Resilient `Super+E` binding opens **Kali UX Files** when installed and set as default, and seamlessly falls back to **Thunar** otherwise with zero errors.
  - Hardened window size and position persistence across both **Kali UX Files** and **Kali UX Control Center** on `xfwm4`.

### Verification & Artifacts

- **Automated tests:** `171 passed` (`python3 -m compileall -q src tests && PYTHONPATH=src python3 -m pytest -q`) and full Debian package build test pass.
- **Packages in `dist/`:** `kali-ux_0.4.0_all.deb` (new baseline; `kali-ux_0.3.0~b1_all.deb` preserved) with verified `dist/SHA256SUMS.txt`.

## 0.4.1 — Architecture Refactor & Resizable Kali UX Files

**Release Date:** 2026-12-28 · **Package:** `dist/kali-ux_0.4.1_all.deb` · **Automated tests:** `173 passed`

### Highlights

- **System-wide Modular Refactor:** Decomposed oversized modules across **Files** (`views.py`, `gio_backend.py`, `operations.py`), **App Shell & UI** (`ui/app.py`), and **Snap Assist** (`snap_assist/overlay.py`) into focused, cohesive submodules while preserving all public APIs, lazy GTK loading, and runtime behavior.
- **Resizable Kali UX Files Window:** Enabled free window resizing down to `480×360` by explicitly enabling resizability, wrapping breadcrumbs and the command bar in shrinkable `Gtk.ScrolledWindow` (`PolicyType.EXTERNAL`) containers, disabling homogeneous `Gtk.Stack` sizing, enabling `Gtk.Paned` shrinking, and ellipsizing sidebar, Home, status, error, and transfer labels.

### Verification & Artifacts

- **Automated tests:** `173 passed` (`python3 -m compileall -q src tests && PYTHONPATH=src python3 -m pytest -q`) and full Debian package build pass.
- **Packages in `dist/`:** `kali-ux_0.4.1_all.deb` built with updated `dist/SHA256SUMS.txt`.
