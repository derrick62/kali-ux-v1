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

## 0.3.0-alpha.6 — Focused suite, modernized Control Center, and Debian package

- **Core architecture:** Added GTK-free `WindowService` (`services/windows.py`), 5-state `FeatureLifecycleManager` (`core/lifecycle.py`), `EventBus` (`core/events.py`), `ShortcutRegistry` (`services/shortcuts.py`), `NotificationService` (`services/notifications.py`), `DesignTokens` (`design/tokens.py`), and `ControlCenterController` (`control_center/controller.py`), documented in ADRs `0010`–`0012`.
- **SwipeSwitch (`v0.3.7` UI, X11 fixes & login autostart):** Ported `ThemeManager`, `AnimationMixer`, `LayoutEngine`, cached `Card` strip, and `BACKDROP_DOWNSCALE = 4` blurred desktop backdrop; fixed X11 timestamps via `GdkX11.x11_get_server_time`; added `workspace_wrap`, live config save/`SIGHUP` reload, PID tracking, and opt-in XDG login autostart (`kali-ux swipeswitch --autostart on|off|status`).
- **Windows 11-style Snap Assist:** Added 6 screen-adaptive multi-pane Snap Layout templates (`layouts.py`), visual layout diagrams (`diagrams.py`), `SnapLayoutPicker` (`Super+Z`), top-center `TopDragBarTracker` (`drag_bar.py`) with window-move guard and drop-on-pane snapping, `SnapEdgeWatcher` (`kali-ux snap --watch`) with `Button1` drop detection, `_NET_FRAME_EXTENTS` + `_GTK_FRAME_EXTENTS` alignment, native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart.
- **Task View, Quick Panel & Focus Tools:**
  - Upgraded `TaskView` with live search filtering, workspace filter pills, arrow-key navigation, and lazy idle-tick thumbnails.
  - Modernized `kali-ux panel` (`Super+A`) to match the Control Center theme with icon tiles, Focus timer pills (`15m | 25m | 45m | ∞`), live countdown, volume/brightness sliders, and added the Kali panel tray icon (`kali-ux panel --tray` + login autostart).
  - Upgraded `kali-ux focus` with per-session `session_id` timer tokens, crash recovery, completion notifications, and Control Center state sync.
- **Modernized Control Center & Packaging:** Refocused to **SwipeSwitch + Snap Assist + Quick Panel & Focus + Diagnostics + About** (`Gtk.Application` `org.kali.KaliUX`) with an icon sidebar, inset preference groups, status pills, developer/maintainer About card, custom `kali-ux.svg` logo, and Debian `.deb` packaging (`debian/`, `./scripts/build-deb.sh`).
- **Automated verification:** **109 passed, 0 failed** (`pytest` and `compileall`).

### Remaining acceptance

Live physical touchpad input/permissions, multi-monitor geometry, compositor edge cases, and `apt install`/`remove` lifecycle still require final manual acceptance on the target Kali XFCE/X11 desktop. No APT repository or systemd user unit is shipped; user login autostart is strictly opt-in via `~/.config/autostart/`.
