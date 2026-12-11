# Kali UX — Feature inventory (0.3.0-alpha.6)

| Feature | Implemented behavior | Dependencies and known limits |
|---|---|---|
| SwipeSwitch | 3-finger horizontal MRU switching; 3-finger up Task View; 3-finger down Show Desktop; 4-finger horizontal workspace movement; cancellation, reversal, timeout and configurable unaccelerated deltas. Control Center Start/Stop supervises its child process and private log | GTK3, libwnck, X11, libinput-tools and readable touchpad device. The provider uses `libinput debug-events`; real device coexistence and permission behavior still need live validation |
| Gesture infrastructure | Single input listener service with normalized event subscribers, one-handler action routing and conflict inspection | Shared implementation, not a separately toggled feature; SwipeSwitch currently owns the active gesture subscription. No competing service is automatically stopped |
| Task View | Window grid with type-to-filter search, workspace filter pills, arrow-key + Enter selection, Escape dismissal, live-XID activation, lazy idle-tick previews and icon fallback | Requires X11/GTK3/libwnck. Focus and keyboard behavior require manual XFCE testing |
| Window Peek | Aspect-preserving GDK foreign-window snapshots, lazy one-per-idle capture, structured fallback card metadata | Requires GdkX11; obscured/unmapped/minimized/protected windows may not yield full previews. Nothing is stored |
| Snap Assist | 8 half/quarter presets, 6 screen-adaptive multi-pane Snap Layouts (`kali-ux snap` / `Super+Z`), maximize-button hover flyout + top-center drag bar + `xfwm4` edge-tile watcher (`kali-ux snap --watch`), live `SnapPreviewOutline`, sequential `SnapAssistOverlay` chaining, and `_NET_FRAME_EXTENTS` side-by-side alignment | Uses shared `WindowService` / `wmctrl`; `xfwm4` remains authoritative |
| Clipboard History | Opt-in clipboard-owner watcher, bounded in-memory text history, pinning, `WM_CLASS` exclusions, search, copy-back, `Clear unpinned`, and `Win+V`-style `kali-ux clipboard` popup | Session-only; no disk persistence |
| Quick Panel | Floating Action Center-style `kali-ux panel` popup (`Super+A`) and inline controls for volume/mute, Wi-Fi, Bluetooth, brightness, Presentation Mode, Power Profile, 25m Focus Mode, and XFCE settings launchers | Controls whose backend tool is absent are disabled cleanly |
| Focus Tools | Timed notification do-not-disturb sessions (`kali-ux focus [minutes]`), crash-safe `$XDG_DATA_HOME/kali-ux/focus_recovery.json` marker, live Control Center countdown, and clean exit restoration | Requires `xfconf-query` and `xfce4-notifyd-config` |
| Application Launcher | XDG desktop-entry scan, localization (`Name[lang]`/`Comment[lang]`), `Terminal=true` fallback, local frecency ranking, and Spotlight-style `kali-ux launcher` popup (`Super+Space`) with app icons | No Wayland-specific backend |
| Layout Memory | Named window geometry and workspace snapshots, monitor-topology resolution scaling, multi-instance disambiguation, Snap Groups (`capture_snap_group()`), clickable restore/delete cards | Does not persist titles; monitor topology changes beyond single-display scaling are best-effort |
| Control Center | Single-instance `Gtk.Application` (`org.kali.KaliUX`) with custom `kali-ux.svg` logo, `Ctrl+Q` quit, `InfoBar` feedback, Home onboarding checklist, friendly status badges, direct Configure links, and opt-in XFCE shortcut binders | Enabling a preference does not silently start a daemon |
| Diagnostics | X11/GTK/tool capability checks and read-only process/autostart scan for known gesture tools | No automatic remediation and no collection of clipboard text or raw input |

## Feature-state vocabulary

- **Prototype:** implementation exists and automated/component tests cover its non-desktop logic, but it has not completed all target-desktop acceptance.
- **Available:** required platform capabilities were detected.
- **Unavailable:** one or more required capabilities are missing.
- **Enabled:** user preference is enabled. This does not imply that a background process is running.

No feature is labelled production-ready in this baseline.
