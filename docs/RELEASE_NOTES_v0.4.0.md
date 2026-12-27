# Kali UX `v0.4.0` — Introducing Kali UX Files

**Release Date:** 2026-12-27  
**Tag:** `v0.4.0`  
**Package:** `kali-ux_0.4.0_all.deb`  
**Target Platform:** Kali Linux / Debian / Ubuntu (X11 + XFCE)  
**Automated Verification:** 173 unit & GIO tests passing

---

## Highlights

`v0.4.0` introduces **Kali UX Files** (`kali-ux files`), a Windows 11-inspired native GTK3/GIO file explorer built specifically for Kali Linux XFCE. It joins **SwipeSwitch**, **Task View**, **Window Peek**, and **Snap Assist** as a first-class Kali UX application while coexisting cleanly with Thunar, `xfdesktop`, and native XFCE/XDG services.

---

## What's New

### Kali UX Files (`kali-ux files`)

- **Tabs & Smooth Navigation**
  - Scrollable multi-tab strip with drag-to-reorder, `Ctrl+T` (opens **Home**), `Ctrl+W` (permanent close; closing the last tab closes the window), `Ctrl+Tab` / `Ctrl+Shift+Tab`, and `Ctrl+1..9`.
  - New windows always open fresh at **Home** while restoring your saved window size, position, and UI preferences.
  - Interactive breadcrumb address bar with `Ctrl+L` editable path entry, `Alt+Left`/`Alt+Right` + mouse Back/Forward thumb buttons (8 & 9), and `Alt+Up`/`Backspace`.
  - Per-folder scroll-position memory plus automatic highlight & scroll-into-view of the subfolder you just exited when going Back, Up, or clicking a parent breadcrumb.
  - Per-tab folder-scoped live search (`Ctrl+F`) and type-ahead quick jump.

- **Views, Icons & Multi-Selection**
  - **Detailed List** (default, with clickable `Name | Date Modified | Type | Size` sort headers) and compact **Icons Grid** (`Ctrl+MouseWheel` Small/Medium/Large zoom), using real themed MIME icons (`Gio.content_type_get_icon`) and async thumbnails.
  - Standard mouse interaction: single-click select, double-click open, `Ctrl+Click` toggle, `Shift+Click` range select, visible rubber-band drag selection in both List and Icon views, and drag-and-drop (`text/uri-list`) across folders, breadcrumbs, sidebar places, tabs, and external apps.

- **Async File Operations & Built-In Transfer Card**
  - Fully asynchronous, cancellable GIO file operations off the UI thread: **Create Folder**, **New Empty File**, **Rename** (filename stem pre-selected), **Copy / Cut / Paste** (same-folder Copy+Paste auto-duplicates), **Duplicate**, **Move to Trash**, **Trash view** (`Restore` / `Empty Trash`), confirmed **Permanent Delete (`Shift+Delete`)**, **Undo (`Ctrl+Z`)**, and **Make Link** (symlinks).
  - Real X11 desktop clipboard interoperability (`x-special/gnome-copied-files` + `text/uri-list`) with Thunar and multiple Kali UX Files windows.
  - Built-in rounded **Transfer Card** showing percentage, bytes transferred, live speed, ETA, Cancel button, and an active-transfer close guard.

- **Archives, Open With, Default Apps & Properties**
  - Native **Compress…** (`.zip`, `.tar.gz`, `.tar.xz`), **Extract Here**, and **Extract To…** with zip-slip protection and automatic tarbomb subfolder wrapping.
  - Cursor-anchored context menus with side-opening **Open With ▸**, **New ▸**, and **Send To ▸** (Desktop link, Quick Access, mounted USB drives) displaying crisp full-color application icons.
  - Searchable **Choose Another Application / Set Default App** dialog (`set_as_default_for_type`) for configuring default apps (e.g., `.mp4`, `.mkv`, `.pdf`), also wired into **Properties → General (`Opens with: [Change…]`)** and auto-offered when a file has no default app.
  - 3-tab **Properties (`Alt+Enter`)** dialog (**General**, **Permissions** with live **`chmod +x`** toggle, and async **SHA-256 / MD5 Checksums**), plus **Open Terminal Here (`F4`)** and **Run in Terminal** for executables.

- **Home, Details Pane & Popovers**
  - User-curated **Quick Access** synced with `~/.config/gtk-3.0/bookmarks`, optional **Hide Recent Files on Home**, ejectable removable volumes, toggleable **Details** pane (`Alt+P`, off by default) with async metadata/thumbnails/text snippets, and grouped checkboxes in the **More Options (`⋯`)** and **Sort** popovers.

### Control Center & System Integration

- Dedicated **Files** page in `kali-ux gui` with **Open Kali UX Files**, opt-in reversible **Default File Manager** (`inode/directory`) toggle, **Show recent files on Home** toggle, and opt-in **`Super+E`** shortcut.
- **Resilient `Super+E` fallback:** opens **Kali UX Files** when installed and set as default, and seamlessly falls back to **Thunar** otherwise with zero errors.
- Hardened window size and position persistence across both **Kali UX Files** and **Kali UX Control Center** on `xfwm4`.

---

## Install / Upgrade

```bash
sudo apt install ./dist/kali-ux_0.4.0_all.deb
```

Launch from the XFCE Applications menu (**Kali UX Files**) or terminal:

```bash
kali-ux files
kali-ux gui
```

## Checksums (`dist/SHA256SUMS.txt`)

```text
0909f153903bc4f5033fbbcf3a34105360e13544495b25d2aab3213b6463a2cc  kali-ux_0.4.0_all.deb
ce6c4f99e73c88240e00b891eb75c78f03f69311f881088851623aeb6a7093fe  kali-ux_0.3.0~b1_all.deb
```
