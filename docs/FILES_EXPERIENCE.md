# Kali UX Files — Product and Architecture Specification

**Status:** Proposed, pre-implementation
**Target:** Kali Linux / XFCE / X11 / GTK3

## 1. Purpose

Kali UX Files is a focused, Windows 11-inspired file-browsing experience for Kali UX. It provides a calm navigation shell around the Linux filesystem while preserving native desktop integration and avoiding unnecessary replacement of mature system services.

The feature is not intended to reproduce Windows Explorer or replace every capability of Thunar. Its initial value is the interaction model: tabs, a modern command bar, interactive breadcrumbs, a Home landing view, contextual details and preview, and a compact context menu.

## 2. Product position

Kali UX Files is an on-demand user application, not a Control Center page and not a background daemon.

The application owns its presentation and navigation state. GLib/GIO/GVfs, the desktop MIME system, the Trash implementation, mounted-volume services and XFCE remain authoritative for filesystem and desktop integration wherever practical.

When a workflow is not supported or is explicitly delegated, Kali UX Files may open the location in the native fallback file manager: the **configured desktop default handler for `inode/directory`**, skipping Kali UX Files itself to prevent self-recursion and falling back to **Thunar** (`thunar.desktop` / `thunar`) if no other default is configured. The native fallback must be visible and predictable; it must not silently alter file associations.

## 2.1 Resolved product decisions

| Topic | Decision |
|---|---|
| Last tab closed (`Ctrl+W` / close button) | Close the window |
| New tab (`+` / `Ctrl+T`) default location | Home (virtual landing view) |
| Default view mode | Detailed List view |
| Details / Preview pane default state | Off by default (toggleable) |
| Home recent-files source | GTK/GIO recent files only (`recently-used.xbel`) |
| Native fallback application | Configured default for `inode/directory` (skipping Kali UX Files), falling back to Thunar |
| File clipboard scope | Desktop-interoperable via `x-special/gnome-copied-files` and `text/uri-list` (compatible with Thunar and multiple Kali UX Files windows), with window-local fallback |
| Remote `file://host/path` URIs | Preserve original URI without discarding the host authority or treating it as a local POSIX path |
| Quick Access bookmarks | User-curated Pin/Unpin synced with `~/.config/gtk-3.0/bookmarks` alongside XDG default folders |
| Folder search | Per-tab live folder-scoped search (`Ctrl+F`) with explicit empty-match state; whole-disk indexing remains deferred |
| Tab lifecycle & Undo | Closing a tab closes it permanently; new windows always open fresh at Home while restoring saved window geometry and UI preferences (`files-session.json`); `Ctrl+Z` undoes reversible rename/move operations |

## 3. Initial scope

### Included

- Multiple tabs in one window, with new, close, switch, reorder and middle-click-open behavior.
- Back, forward and parent navigation per tab.
- Interactive breadcrumb address bar and editable path entry through clicking or `Ctrl+L`.
- Home landing view with pinned locations, XDG folders, recent files and available volumes.
- Sidebar for Home, bookmarks and locations.
- Icon and list views, with a detailed list as the first practical view.
- Selection-aware command bar and compact context menu with quick-action icons.
- Toggleable details/preview pane.
- GIO-backed opening, metadata, copy, move, rename and Trash operations.
- Keyboard navigation, visible focus and Escape-based dismissal.
- Native file-manager fallback for unsupported workflows.

### Deferred

- Full filesystem search indexing and content search.
- Advanced remote filesystem administration.
- Archive browsing and archive creation.
- Custom ownership and permission editing.
- A replacement desktop, desktop icons or file-manager daemon.
- A custom privileged helper.
- Windows-specific services such as OneDrive, Windows Libraries or NTFS administration.

## 4. Core interaction contract

### Tabs

Each tab owns its current location, navigation history, selection, scroll position, view mode and loading/error state. Switching tabs must not change another tab's location or selection.

Required interactions:

- `+` and `Ctrl+T` create a new tab opened at **Home** by default.
- `Ctrl+W` closes the active tab; closing the **last remaining tab closes the window** (matching Windows 11 File Explorer and browsers).
- `Ctrl+Tab` and `Ctrl+Shift+Tab` switch tabs.
- Middle-clicking a directory opens it in a new tab.
- Dragging a tab changes its order.

The default view mode for new tabs is **Detailed List view** (with Icons/Grid available as an alternate view). Files open with the desktop default application unless another action is selected. Directories navigate within the active tab by default.

### Command bar

The command bar uses calm icon-driven controls rather than a permanent dense menu bar. Actions are derived from the current location, selection and clipboard state. The initial set is New Folder, New Tab, Cut, Copy, Paste, Rename, Move to Trash, sort/view controls, details/preview toggle and an overflow menu.

Unavailable actions must be visibly disabled or omitted with a predictable rule. The command bar must never imply success before the underlying operation reports success.

### Address bar and breadcrumbs

The normal address bar displays clickable path segments separated by chevrons. Clicking a segment navigates there. Clicking the address area or pressing `Ctrl+L` switches to an editable path entry. Enter attempts navigation; Escape restores the breadcrumb presentation. Invalid or inaccessible paths remain explainable and must not silently redirect the user.

The address model is based on GIO locations rather than string concatenation so future non-local locations do not require redesign.

### Home

Home is a virtual landing view, not simply the user's home directory. It combines pinned locations, XDG directories, recent files and safely discovered mounted volumes. Recent files are sourced strictly from **GTK/GIO recent-file data** (`~/.local/share/recently-used.xbel` / `Gtk.RecentManager`) without maintaining a separate app-local history database, and Home remains useful when recent-file data is empty or unavailable. Pinned locations are user state stored through XDG-compliant paths.

### Details pane (metadata, thumbnails, and text snippets)

The pane is optional, resizable, and **off by default** (toggleable from the command bar or `Alt+P`) to preserve horizontal space and avoid eager preview work until requested. For one selected item it shows name, type, size, timestamps, readable permissions/ownership, a safe **cached freedesktop or image thumbnail where supported**, or a bounded UTF-8 text snippet (at most 2 KB / 16 lines) for plain-text/code files. For multiple selections it shows aggregate count and size where practical. Metadata and preview work is asynchronous, bounded, and cancellable.

### Context menu

The menu begins with a compact quick-action row, normally Cut, Copy, Rename and Move to Trash. Relevant text actions follow: Open, Open With, Open in New Tab for directories, Copy Location, Properties/details and supported fallback actions. The default menu stays short.

## 5. Visual and accessibility contract

The feature uses existing Kali UX design tokens and GTK3 theme integration. It should have generous row height, readable typography, restrained separators, subtle hover/selection surfaces, rounded corners where the active theme permits them and clear focus indicators.

It must work with light and dark XFCE themes, without using color as the only state indicator. Keyboard users must reach tabs, sidebar entries, address controls, command-bar actions, file rows and pane controls. Reduced-motion preferences disable non-essential transitions.

## 6. Architecture

```text
Kali UX Files GTK3 window
        |
Presentation controllers and view models
        |
Tab/navigation model + Home model + selection model
        |
File operation service | metadata/preview service | recent/bookmark service
        |
GIO/GVfs + XDG + desktop MIME/open-with integration
        |
XFCE / mounted volumes / native file manager fallback
```

Suggested boundaries are `features/files/` for the feature, `model.py` for tab and selection state, `operations.py` for asynchronous GIO operations, `metadata.py` for attributes and previews, `home.py` for pinned/recent/volume presentation, `views.py` for GTK composition and `fallback.py` for explicit native file-manager launching.

The GTK view must not perform blocking directory scans or file operations. Background work reports results through the GTK main context. The feature must not depend on window-switcher internals, gesture ownership or `xfwm4` geometry control.

## 7. State, safety and privacy

The feature distinguishes loading, ready, empty, inaccessible, disappeared-location, operation-in-progress, completed and failed/partial states. Operations need cancellation where supported and clear conflict handling. Move to Trash is preferred to permanent deletion.

The application runs as the logged-in user and never elevates privileges for normal browsing. It must not read file contents merely to list a directory, execute files for previews or log/transmit recent-file data and pinned paths by default.

## 8. Lifecycle and integration

The feature is on-demand. Opening Kali UX Files starts a normal application window; closing it releases feature resources. The Control Center may later expose availability and presentation preferences, but must not own tab state or file operations.

## 9. Verification plan

Automated tests cover tab state, independent histories, breadcrumb/path transitions, selection-aware actions, Home fallbacks, metadata aggregation, operation results and keyboard routing using fakes.

Manual XFCE/X11 acceptance covers hidden files, symbolic links, inaccessible directories, disappearing files, copy/move conflicts, cancellation, Trash behavior, themes, compositor on/off, display scaling, keyboard-only use, tab reordering and native fallback.

## 10. Delivery phases

1. Navigation shell: window, tabs, breadcrumbs, path entry, Home and sidebar.
2. Filesystem listing: GIO-backed model, list view, selection and opening.
3. Actions: command bar, context menu, rename, copy, move, paste and Trash.
4. Contextual information: details pane, thumbnails and safe previews.
5. Polish and acceptance: accessibility, errors, performance and XFCE integration.

The feature is not complete until target-desktop acceptance passes; a mock or local-directory demo is not evidence of filesystem safety.
