<div align="center">
  <img src="packaging/icons/kali-ux.svg" alt="Kali UX Logo" width="104" height="104" />
  <h1>Kali UX</h1>
  <p><strong>A modern, native desktop-experience layer for Kali Linux XFCE.</strong></p>
  <p>
    Smooth multi-finger touchpad gestures, Windows 11-style window snapping, Task View, and a tabbed GTK3/GIO file explorer—built to coexist cleanly with <code>xfwm4</code> and Thunar.
  </p>
  <p>
    <a href="#features">Features</a> &middot;
    <a href="#installation">Installation</a> &middot;
    <a href="#controls--shortcuts">Controls &amp; Shortcuts</a> &middot;
    <a href="#requirements">Requirements</a> &middot;
    <a href="#documentation">Documentation</a>
  </p>
  <p>
    <code>v0.4.0</code> &middot;
    <code>Kali Linux / Debian (X11 + XFCE)</code> &middot;
    <code>GTK 3 &amp; GIO</code> &middot;
    <code>MIT License</code>
  </p>
</div>

---

## Philosophy

XFCE is fast, reliable, and lightweight, but out of the box it lacks the fluid navigation, window-tiling ergonomics, and modern file-browsing workflow of newer desktops. **Kali UX** bridges that gap with three strict rules:

- **Integrate, never replace:** `xfwm4`, Thunar, `xfdesktop`, and native XDG services stay intact and authoritative.
- **Explicit and opt-in:** Installing Kali UX never starts background daemons, enables autostart, changes your default file manager, or binds global shortcuts without your consent.
- **Local, unprivileged, private:** Runs strictly as your normal desktop user with zero telemetry and zero root privileges.

---

## Features

### Kali UX Files (`kali-ux files`)
A Windows 11-inspired GTK3/GIO file explorer designed to work alongside Thunar:
- **Multi-tab browsing** with interactive breadcrumbs, `Ctrl+L` path entry, per-folder scroll memory, and automatic subfolder highlight when navigating Back or Up.
- **Home & Live Search** featuring user-curated Quick Access (synced with GTK bookmarks), toggleable Recent Files, ejectable removable volumes, and folder-scoped `Ctrl+F` search.
- **Detailed List & Icons Grid** with themed MIME icons, async thumbnails, `Ctrl+Scroll` icon zoom, `Ctrl+Click` / `Shift+Click`, visible rubber-band multi-selection, and drag-and-drop.
- **Async File Operations & Built-in Transfer Card** with live speed, ETA, cancellation, X11 clipboard interoperability with Thunar, native archive compression/extraction (`.zip`, `.tar.gz`, `.tar.xz`), side-opening **Open With** / **Set Default App**, and a 3-tab **Properties** dialog (`chmod +x` and SHA-256/MD5 checksums).
- **Resilient `Super+E` fallback:** Opt-in shortcut opens Kali UX Files when set as default and falls back seamlessly to Thunar otherwise.

### Kali UX Writer (`kali-ux writer`)
A focused, standalone native GTK3 document editor that coexists cleanly with LibreOffice:
- **Start Screen & Templates** with Blank Document, Meeting Notes, Short Report, Formal Letter, and clickable Recent Documents.
- **Rich Writing Workspace** with headings, bold/italic/underline, font sizes, text colors, alignment, bullet/numbered lists, indentation, tables, inline images, hyperlinks, page breaks, and a slide-down `Ctrl+F` Find bar.
- **Safe Document Lifecycle** with atomic saves, pre-overwrite `.bak` backups, 30-second autosave, a dedicated Document Recovery screen, and unsaved-change prompts.
- **Zero-Dependency Format Compatibility** for `.docx`, `.odt`, `.html`, `.rtf`, `.md`, and `.txt` with explicit lossy-format warnings, plus native Cairo/PangoCairo **PDF Export** and **Print / Print Preview**, local `aspell`/`hunspell` spell checking, and an optional **Open in LibreOffice** handoff.

### SwipeSwitch
Fluid multi-finger touchpad navigation powered by `libinput`:
- **3-finger horizontal swipes** cycle through open windows in most-recently-used (MRU) order.
- **3-finger swipe up / down** toggles **Task View** and **Show Desktop** (with safe window restoration).
- **4-finger horizontal swipes** move smoothly across virtual workspaces.

### Task View & Window Peek
- Full-screen window overview grid with live thumbnails, type-to-filter search, workspace pills, keyboard navigation, and per-card `×` close buttons.
- Best-effort GdkX11 previews with automatic icon fallback—kept briefly in memory and never written to disk.

### Snap Assist
- Drag any window to the **top-center Snap Bar** to pick a half or quarter layout, or to a screen edge to snap and choose what fills the remaining space.
- Press **`Super+Z`** for the floating **Snap Layout Picker** or **`Super+Arrow`** for native `xfwm4` tiling (opt-in).

### Control Center & Diagnostics (`kali-ux gui`)
- One theme-aware GTK 3 window to manage **SwipeSwitch**, **Snap Assist**, **Kali UX Files**, and read-only **Diagnostics** (capability checks and gesture-daemon conflict scanning), with remembered window size and position.

---

## Installation

### Install from the `.deb` package (Recommended)

Download `kali-ux_0.4.0_all.deb` from Releases (or build locally with `./scripts/build-deb.sh`) and install with `apt`:

```bash
sudo apt install ./dist/kali-ux_0.4.0_all.deb
```

### Quick Start

Run as your normal desktop user (never as root):

```bash
kali-ux init          # Create default user config
kali-ux gui           # Open the Kali UX Control Center
kali-ux files         # Launch Kali UX Files directly
```

### Uninstall

```bash
sudo apt remove kali-ux
```

*For source installation, autostart toggles, and full configuration cleanup, see [docs/INSTALL.md](docs/INSTALL.md).*

---

## Controls & Shortcuts

| Input | Action |
|---|---|
| **3-finger swipe left / right** | Cycle open windows (MRU switcher) |
| **3-finger swipe up** | Open Task View (or restore after Show Desktop) |
| **3-finger swipe down** | Show Desktop |
| **4-finger swipe left / right** | Switch virtual workspaces |
| **Drag window to top-center** | Open the floating **Snap Bar** |
| **Drag window to screen edge** | Snap and open **Snap Assist** |
| **`Super+Z`** *(opt-in)* | Open the **Snap Layout Picker** |
| **`Super+Arrow`** *(opt-in)* | Native `xfwm4` half/quarter tiling |
| **`Super+E`** *(opt-in)* | Open **Kali UX Files** (automatic fallback to **Thunar**) |

---

## Requirements

- **OS:** Kali Linux, Debian, or Ubuntu (64-bit)
- **Session:** **X11** with **XFCE (`xfwm4`)** *(Wayland is not supported)*
- **Touchpad gestures:** Your user must be in the `input` group so `libinput` can read touchpad events:
  ```bash
  sudo usermod -aG input "$USER"
  # Log out and back in for the group change to take effect
  ```
- **Troubleshooting:** Run `kali-ux swipeswitch --check` or open **Diagnostics** in `kali-ux gui` to verify X11, touchpad access, and competing gesture daemons (`libinput-gestures`, `touchegg`, `fusuma`, `gebaar`).

---

## Documentation

- [Installation & Uninstall Guide](docs/INSTALL.md)
- [Feature Inventory](docs/FEATURES.md)
- [Kali UX Files Specification](docs/FILES_EXPERIENCE.md)
- [Kali UX Writer Product and Delivery Plan](docs/WRITER_EXPERIENCE.md)
- [Kali UX Writer Complete Implementation Plan](docs/WRITER_IMPLEMENTATION_PLAN.md)
- [Kali UX Writer Format Compatibility Matrix](docs/WRITER_FORMAT_MATRIX.md)
- [Kali UX Writer Phase 1 Spike & Performance Baseline](docs/WRITER_PHASE1_SPIKE.md)
- [Architecture Overview](docs/ARCHITECTURE.md)
- [Development & Testing](docs/DEVELOPMENT.md)
- [Changelog](CHANGELOG.md)

---

## License

Released under the [MIT License](LICENSE).
