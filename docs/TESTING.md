# Kali UX — Testing Strategy

## 1. Purpose

Desktop software crosses several boundaries: Python logic, GTK, GIO/GVfs, X11, window-manager behaviour, input devices, session lifecycle, and packaging. A passing unit test is necessary but cannot prove that an overlay or file window behaves correctly on a real XFCE session.

Testing is layered so that failures can be localized and claims remain honest.

## 2. Test levels

### Unit tests
Test pure logic without a desktop session:
- Gesture parsing, normalization, state machine, direction classification, and arbitration.
- MRU ordering, window filtering, and Show Desktop snapshot creation/reconciliation.
- Configuration parsing, validation, and atomic persistence.
- Snap Assist layout geometry, CSD frame-extent math, and feature lifecycle transitions.
- Kali UX Files pure models: tabs, history, scroll memory, Back/Up subfolder focus, breadcrumbs, search/sort filtering, rename stem selection, clipboard encoding (`x-special/gnome-copied-files` & `text/uri-list`), drag-and-drop transfer policies, archive zip-slip/tarbomb safety, and fallback resolution.

### Component tests
Test components with controlled fakes and real temp directories:
- Window tracker with fake window events.
- Gesture router with fake feature handlers.
- Window Peek scaling and minimized-window fallback through a mocked GdkX11 surface.
- Kali UX Files GIO backend (`enumerate_directory_async`, recursive copy/move/conflict/progress, Trash/Restore, symlink, `AppInfo` launch checks, `Open With` / `Set Default App`, bookmarks persistence, and `Super+E` fallback shell command).

### Integration & manual desktop tests
Required on a real X11/XFCE session:
- Physical touchpad gesture direction, cancellation, and rapid repetition.
- Overlay behaviour above fullscreen windows, compositor on/off, multi-monitor, and scaling.
- `xfwm4` snapping, top-center Snap Bar dwell, edge-drop Snap Assist, and `Super+Z` / `Super+Arrow`.
- Kali UX Files live browsing: large directories, inaccessible paths, removable USB drives, rubber-band multi-selection, drag-and-drop, X11 clipboard interop with Thunar, Transfer Card cancellation, archive compress/extract, Open With / Set Default App, and `Super+E` Thunar fallback.
- Control Center feature toggles, remembered window geometry, and clean shutdown.

### Packaging tests
- Clean install (`sudo apt install ./dist/kali-ux_0.4.0_all.deb`).
- Upgrade from prior version (`0.3.0~b1` -> `0.4.0`), reinstall, and removal (`apt remove` / `apt purge`).
- Preservation of user configuration, no root-owned user files, and no unrequested background processes.

## 3. Running automated tests

```bash
python3 -m compileall -q src tests
PYTHONPATH=src python3 -m pytest -q
```

**Current `0.4.0` baseline:** **173 passed, 0 failed**.

## 4. Manual acceptance checklist

- [ ] `kali-ux swipeswitch --check` reports X11, GTK/libwnck, and readable touchpad access.
- [ ] Existing gesture handlers are identified in Diagnostics; no service is disabled automatically.
- [ ] Three-finger left/right opens, moves, and commits the MRU switcher in the expected physical direction.
- [ ] Three-finger up opens Task View; keyboard arrows/Enter/Escape and card `×` close buttons work.
- [ ] Three-finger down minimizes eligible windows; repeating does not overwrite the snapshot; the next up restores only the original visible set.
- [ ] Four-finger horizontal gestures navigate workspaces incrementally, reverse correctly, and respect boundaries.
- [ ] Cancelling, changing finger count, or pausing mid-gesture never leaves an overlay stuck.
- [ ] Window Peek previews work where capture is available and gracefully fall back to icons.
- [ ] Snap Assist presets, top-center Snap Bar, edge-drop overlay, and `Super+Z` / `Super+Arrow` respect panel work areas and `xfwm4`.
- [ ] Kali UX Files opens fresh on Home, restores saved window size/position, and displays directory contents immediately without needing a manual refresh.
- [ ] Kali UX Files mouse interaction works cleanly in List & Icon modes: single-click, double-click, `Ctrl+Click`, `Shift+Click`, visible rubber-band drag selection, and drag-and-drop.
- [ ] Going Back, Up, or clicking a parent breadcrumb restores the parent folder's scroll position and highlights the subfolder you exited.
- [ ] Async copy/move displays the Transfer Card with speed/ETA and supports cancellation; Copy/Cut/Paste interoperates with Thunar over X11 clipboard.
- [ ] Context menus open at the pointer with side-opening **Open With ▸**, **New ▸**, **Send To ▸**, **Compress… / Extract**, **Properties** (`chmod +x` & checksums), and **Choose Another Application / Set Default App**.
- [ ] `Super+E` opens Kali UX Files when installed and set as default, and falls back seamlessly to Thunar otherwise.
- [ ] Control Center Start/Stop supervises SwipeSwitch and Snap Assist cleanly and leaves no orphaned child processes or altered system settings on exit.
