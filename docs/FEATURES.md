# Kali UX — Feature inventory (0.4.0)

| Feature | Implemented behavior | Dependencies and known limits |
|---|---|---|
| SwipeSwitch | 3-finger horizontal MRU switching; 3-finger up Task View; 3-finger down Show Desktop; 4-finger horizontal workspace movement; cancellation, reversal, timeout, configurable unaccelerated deltas, PID tracking, and opt-in login autostart (`--autostart`) | GTK3, `libwnck`, X11, `libinput-tools`, and readable touchpad device |
| Gesture infrastructure | Single input listener service with normalized event subscribers, one-handler action routing, and conflict inspection | Shared implementation; SwipeSwitch owns the active gesture subscription. No competing service is automatically stopped |
| Task View | Window grid with type-to-filter search, workspace filter pills, arrow-key + Enter selection, Escape dismissal, live-XID activation, lazy idle-tick previews, and icon fallback | Requires X11/GTK3/`libwnck` |
| Window Peek | Aspect-preserving GDK foreign-window snapshots with `HYPER` scaling, X11 error trapping, blank-frame rejection, and short-lived in-memory cache | Requires `GdkX11`; obscured/unmapped/protected windows fall back to icons. Nothing is persisted to disk |
| Snap Assist | 8 half/quarter presets, 6 screen-adaptive multi-pane Snap Layouts (`kali-ux snap` / `Super+Z`), top-center Snap Bar (`TopDragBarTracker`, `150ms` dwell + drop-on-pane), `xfwm4` edge-drop watcher (`kali-ux snap --watch`), `SnapAssistOverlay` (MRU ordering, lazy thumbnails, quarter chaining, `1–9` hotkeys), `_NET_FRAME_EXTENTS` + `_GTK_FRAME_EXTENTS` alignment, native `xfwm4` `Super+Arrow` shortcut binding, and opt-in login autostart | Uses `WindowService` / `wmctrl` / `xprop`; `xfwm4` remains authoritative |
| Kali UX Files | Standalone GTK3/GIO file explorer (`kali-ux files`) with multi-tab strip, breadcrumb + `Ctrl+L` path bar, per-folder scroll memory & Back/Up subfolder focus, Home (user-curated Quick Access, optional Recent Files, ejectable volumes), live `Ctrl+F` search, Detailed List & compact Icons Grid views, rubber-band multi-selection, drag-and-drop, X11 clipboard interop (`x-special/gnome-copied-files`), async GIO operations with built-in Transfer Card, native archive compress/extract, cursor-anchored context menus with side-opening Open With / New / Send To, Set Default App dialog, 3-tab Properties (`chmod +x`, SHA-256/MD5), Details pane, and opt-in `Super+E` with automatic Thunar fallback | Requires GTK3 and GIO/GVfs; on-demand application; coexists cleanly with Thunar and `xfdesktop` without replacing them |
| Control Center | Modernized `Gtk.Application` (`org.kali.KaliUX`) with icon navigation rail (**SwipeSwitch**, **Snap Assist**, **Files**, **Diagnostics**, **About**), inset preference groups, status pills, inline Diagnostics, About page, custom `kali-ux.svg` icon, `Ctrl+Q` quit, remembered window geometry, and opt-in XFCE shortcut binders | Enabling a preference does not silently start a daemon |
| Diagnostics | X11/GTK/tool capability checks and read-only process/autostart scan for known gesture tools | Read-only; never mutates system settings or input permissions |

## Feature-state vocabulary

- **Prototype:** implementation exists and automated/component tests cover its non-desktop logic, with iterative live desktop validation on Kali XFCE/X11.
- **Available:** required platform capabilities were detected.
- **Unavailable:** one or more required capabilities are missing.
- **Enabled:** user preference is enabled. This does not imply that a background process is running.
