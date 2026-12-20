# Kali UX — Feature inventory (0.3.0-alpha.6)

| Feature | Implemented behavior | Dependencies and known limits |
|---|---|---|
| SwipeSwitch | 3-finger horizontal MRU switching; 3-finger up Task View; 3-finger down Show Desktop; 4-finger horizontal workspace movement; cancellation, reversal, timeout, configurable unaccelerated deltas, PID tracking, and opt-in login autostart (`--autostart`) | GTK3, `libwnck`, X11, `libinput-tools`, and readable touchpad device |
| Gesture infrastructure | Single input listener service with normalized event subscribers, one-handler action routing, and conflict inspection | Shared implementation; SwipeSwitch owns the active gesture subscription. No competing service is automatically stopped |
| Task View | Window grid with type-to-filter search, workspace filter pills, arrow-key + Enter selection, Escape dismissal, live-XID activation, lazy idle-tick previews, and icon fallback | Requires X11/GTK3/`libwnck` |
| Window Peek | Aspect-preserving GDK foreign-window snapshots, lazy one-per-idle capture, structured fallback card metadata | Requires `GdkX11`; obscured/minimized/protected windows fall back to icons. Nothing is stored |
| Snap Assist | 8 half/quarter presets, 6 screen-adaptive multi-pane Snap Layouts (`kali-ux snap` / `Super+Z`), top-center Snap Bar (`TopDragBarTracker`, drop-on-pane), `xfwm4` edge-drop watcher (`kali-ux snap --watch`), `SnapAssistOverlay`, `_NET_FRAME_EXTENTS` + `_GTK_FRAME_EXTENTS` alignment, native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart | Uses `WindowService` / `wmctrl` / `xprop`; `xfwm4` remains authoritative |
| Quick Panel | Modernized GTK theme-aware Action Center (`kali-ux panel` / `Super+A`) and Kali panel tray icon (`kali-ux panel --tray` + login autostart) with icon tiles, volume/brightness sliders, mute, Wi-Fi, Bluetooth, Focus timer pills (`15m \| 25m \| 45m \| ∞`), Keep Awake, power profile, and XFCE settings links | Controls whose backend tool is absent are disabled cleanly |
| Focus Tools | Timed or indefinite Do-Not-Disturb sessions (`kali-ux focus [minutes]`) with per-session `session_id` timer tokens, crash recovery (`focus_recovery.json`), live countdowns, completion alert, and Control Center sync | Requires `xfconf-query` and `xfce4-notifyd` |
| Control Center | Modernized `Gtk.Application` (`org.kali.KaliUX`) with icon navigation rail, inset preference groups, status pills, inline Diagnostics, About page, custom `kali-ux.svg` icon, `Ctrl+Q` quit, and opt-in XFCE shortcut binders | Enabling a preference does not silently start a daemon |
| Diagnostics | X11/GTK/tool capability checks and read-only process/autostart scan for known gesture tools | Read-only; never mutates system settings or input permissions |

## Feature-state vocabulary

- **Prototype:** implementation exists and automated/component tests cover its non-desktop logic, but it has not completed all target-desktop acceptance.
- **Available:** required platform capabilities were detected.
- **Unavailable:** one or more required capabilities are missing.
- **Enabled:** user preference is enabled. This does not imply that a background process is running.
