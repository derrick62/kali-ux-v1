"""Rendering mixin for Kali UX Files window shell (tabs, sidebar, list, icons, details, home, status)."""

from __future__ import annotations

from datetime import date, datetime

import os
import threading

from kali_ux.features.files.gio_backend import describe_mime_type, resolve_mime_gicon
from kali_ux.features.files.metadata import (
    MAX_DIRECT_IMAGE_PREVIEW_BYTES,
    PREVIEWABLE_IMAGE_MIMES,
    ItemDetails,
    freedesktop_thumbnail_path,
)
from kali_ux.features.files.model import (
    HOME_URI,
    ICON_ZOOM_METRICS,
    TRASH_URI,
    AddressBarMode,
    FileItem,
    Location,
    SortKey,
    TabLoadState,
    ViewMode,
)
from kali_ux.features.files.operations import format_transfer_summary
from kali_ux.features.files.session import (
    TAB_DRAG_MIME,
    URI_LIST_MIME,
    format_modified_ts,
    format_size,
)


def _friendly_date(ts: float | None) -> str:
    if ts is None:
        return ""
    try:
        when = datetime.fromtimestamp(ts)
    except (OSError, OverflowError, ValueError):
        return ""
    days = (date.today() - when.date()).days
    if days in (0, 1):
        return f"{'Today' if days == 0 else 'Yesterday'} {when:%H:%M}"
    return f"{when.day} {when:%b %Y}"


class FilesRenderMixin:
    """Renders tabs, sidebar, address bar, directory views, details pane, Home, and status bar."""

    def _render_all(self) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        if self.window is not None:
            self.window.set_title(f"{tab.title} — Kali UX Files")
        self._render_tabs()
        self._render_navigation_and_address()
        self._render_action_bar()
        self._render_progress()
        self._render_sidebar()
        self._render_content()
        self._render_details_pane()
        self._render_status()

    def _render_action_bar(self) -> None:
        avail = self.controller.action_availability()
        self._new_folder_btn.set_sensitive(avail.can_create_folder)
        self._cut_btn.set_sensitive(avail.can_cut)
        self._copy_btn.set_sensitive(avail.can_copy)
        self._paste_btn.set_sensitive(avail.can_paste)
        self._rename_btn.set_sensitive(avail.can_rename)
        self._trash_btn.set_sensitive(avail.can_trash)

        in_trash = self.model.active_tab is not None and self.model.active_tab.location.uri == TRASH_URI
        if in_trash:
            self._restore_trash_btn.set_sensitive(avail.can_restore_from_trash)
            self._empty_trash_btn.set_sensitive(avail.can_empty_trash)
            self._restore_trash_btn.show()
            self._empty_trash_btn.show()
        else:
            self._restore_trash_btn.hide()
            self._empty_trash_btn.hide()

        tab = self.model.active_tab
        is_list = tab is None or tab.view_mode == ViewMode.LIST
        self._toggle_active_class(self._view_list_btn, is_list)
        self._toggle_active_class(self._view_icons_btn, not is_list)
        self._toggle_active_class(self._details_btn, self.model.preview_pane_visible)

    @staticmethod
    def _toggle_active_class(widget, active: bool) -> None:
        ctx = widget.get_style_context()
        if active:
            ctx.add_class("files-cmd-btn-active")
        else:
            ctx.remove_class("files-cmd-btn-active")

    def _render_progress(self) -> None:
        Gtk, Pango = self._Gtk, self._Pango
        jobs = self.controller.active_operation_list()
        for child in self._progress_box.get_children():
            child.destroy()
        if not jobs:
            self._progress_box.hide()
            return
        verb_map = {
            "copy": "Copying",
            "move": "Moving",
            "trash": "Moving to Trash",
            "delete": "Deleting",
            "restore": "Restoring",
            "rename": "Renaming",
            "create folder": "Creating folder",
            "create file": "Creating file",
            "create link": "Creating link",
            "compress": "Compressing",
            "extract": "Extracting",
            "empty trash": "Emptying Trash",
            "undo": "Undoing",
            "redo": "Redoing",
        }
        for prog in jobs:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.get_style_context().add_class("files-transfer-card")
            prog_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            prog_top.pack_start(
                Gtk.Image.new_from_icon_name("document-send-symbolic", Gtk.IconSize.MENU),
                False,
                False,
                0,
            )
            verb = verb_map.get(prog.operation.lower(), prog.operation.capitalize())
            name_part = f" — {prog.current_name}" if prog.current_name else ""
            lbl = Gtk.Label(
                label=f"{verb} ({prog.current_index}/{prog.total_items}){name_part}",
                xalign=0.0,
            )
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            stats_lbl = Gtk.Label(label=format_transfer_summary(prog), xalign=1.0)
            stats_lbl.get_style_context().add_class("kali-ux-muted")
            cancel_btn = Gtk.Button(label="Cancel")
            cancel_btn.set_relief(Gtk.ReliefStyle.NONE)
            cancel_btn.get_style_context().add_class("files-cmd-btn")
            jid = prog.job_id
            cancel_btn.connect(
                "clicked",
                lambda _w, job=jid: (
                    self.controller.cancel_operation(job)
                    if job
                    else self.controller.cancel_active_operation()
                ),
            )
            prog_top.pack_start(lbl, True, True, 0)
            prog_top.pack_end(cancel_btn, False, False, 0)
            prog_top.pack_end(stats_lbl, False, False, 6)

            bar = Gtk.ProgressBar()
            bar.get_style_context().add_class("files-transfer-bar")
            bar.set_valign(Gtk.Align.CENTER)
            bar.set_fraction(prog.fraction)

            card.pack_start(prog_top, False, False, 0)
            card.pack_start(bar, False, False, 0)
            self._progress_box.pack_start(card, False, False, 0)
        self._progress_box.show_all()

    def _render_tabs(self) -> None:
        Gtk, Gdk, Pango = self._Gtk, self._Gdk, self._Pango
        for child in self._tab_strip.get_children():
            self._tab_strip.remove(child)

        target_entry = Gtk.TargetEntry.new(TAB_DRAG_MIME, Gtk.TargetFlags.SAME_APP, 0)
        uri_target = Gtk.TargetEntry.new(URI_LIST_MIME, 0, 1)

        for index, tab in enumerate(self.model.tabs):
            pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            pill.get_style_context().add_class("files-tab-pill")
            if tab.tab_id == self.model.active_tab_id:
                pill.get_style_context().add_class("files-tab-pill-active")

            tab_btn = Gtk.Button()
            tab_btn.set_relief(Gtk.ReliefStyle.NONE)
            tab_btn.set_focus_on_click(False)
            btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            icon_name = "user-home-symbolic" if tab.location.uri == HOME_URI else "folder-symbolic"
            btn_box.pack_start(
                Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0
            )
            lbl = Gtk.Label(label=tab.title)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_max_width_chars(20)
            btn_box.pack_start(lbl, True, True, 0)
            tab_btn.add(btn_box)
            tab_btn.connect("clicked", lambda _w, tid=tab.tab_id: self._activate_tab(tid))
            tab_btn.connect(
                "button-press-event",
                lambda w, ev, tid=tab.tab_id: self._on_tab_button_press(ev, tid, w),
            )

            tab_btn.drag_source_set(
                Gdk.ModifierType.BUTTON1_MASK, [target_entry], Gdk.DragAction.MOVE
            )
            tab_btn.connect(
                "drag-data-get",
                lambda _w, _ctx, sel, _info, _time, tid=tab.tab_id: sel.set_text(tid, -1),
            )
            pill.drag_dest_set(
                Gtk.DestDefaults.ALL,
                [target_entry, uri_target],
                Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
            )
            pill.connect(
                "drag-data-received",
                lambda _w, ctx, _x, _y, sel, info, _time, dst_id=tab.tab_id, dst_uri=tab.location.uri: self._on_tab_pill_drop(
                    ctx, sel, info, dst_id, dst_uri
                ),
            )

            close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
            close_btn.set_relief(Gtk.ReliefStyle.NONE)
            close_btn.set_tooltip_text("Close tab (Ctrl+W)")
            close_btn.connect("clicked", lambda _w, tid=tab.tab_id: self._close_tab(tid))

            pill.pack_start(tab_btn, True, True, 0)
            pill.pack_end(close_btn, False, False, 0)
            self._tab_strip.pack_start(pill, False, False, 0)

        new_tab_btn = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON)
        new_tab_btn.set_relief(Gtk.ReliefStyle.NONE)
        new_tab_btn.set_tooltip_text("New tab (Ctrl+T)")
        new_tab_btn.connect("clicked", lambda *_: self._new_tab())
        self._tab_strip.pack_start(new_tab_btn, False, False, 4)
        self._tab_strip.show_all()

    def _render_navigation_and_address(self) -> None:
        Gtk = self._Gtk
        tab = self.model.active_tab
        if tab is None:
            return
        self._back_btn.set_sensitive(tab.can_go_back)
        self._fwd_btn.set_sensitive(tab.can_go_forward)
        self._up_btn.set_sensitive(tab.can_go_up)

        for child in self._crumbs_box.get_children():
            self._crumbs_box.remove(child)

        segments = tab.breadcrumbs()
        for idx, seg in enumerate(segments):
            if idx > 0:
                sep = Gtk.Label(label="›")
                sep.get_style_context().add_class("kali-ux-muted")
                self._crumbs_box.pack_start(sep, False, False, 2)
            btn = Gtk.Button(label=seg.label)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("files-crumb-btn")
            btn.connect(
                "clicked",
                lambda _w, uri=seg.uri: self._navigate_to(Location.from_uri(uri)),
            )
            if seg.uri != HOME_URI:
                self._install_file_drop_target(btn, lambda u=seg.uri: u)
            self._crumbs_box.pack_start(btn, False, False, 0)
        self._crumbs_box.show_all()

        # Keep folder search entry synced with active tab
        self._syncing_search = True
        try:
            is_dir = tab.location.uri != HOME_URI
            self._search_entry.set_sensitive(is_dir)
            self._search_entry.set_placeholder_text(
                f"Search {tab.title} (Ctrl+F)" if is_dir else "Search folder (Ctrl+F)"
            )
            if self._search_entry.get_text() != tab.search_query:
                self._search_entry.set_text(tab.search_query)
        finally:
            self._syncing_search = False

        if self.model.address_bar.mode == AddressBarMode.ENTRY:
            self._address_stack.set_visible_child_name("entry")
            if self._address_entry.get_text() != self.model.address_bar.edit_text:
                self._address_entry.set_text(self.model.address_bar.edit_text)
        else:
            self._address_stack.set_visible_child_name("breadcrumbs")

        err = self.model.address_bar.error_message or self.controller.transient_error
        if err:
            self._error_label.set_text(err)
            self._error_banner.show_all()
        else:
            self._error_banner.hide()

    def _render_sidebar(self) -> None:
        Gtk = self._Gtk
        tab = self.model.active_tab
        active_uri = tab.location.uri if tab is not None else ""

        snapshot = self.controller.home_snapshot
        sidebar_key = (
            active_uri,
            tuple((p.label, p.uri, p.icon_name) for p in snapshot.pinned),
            tuple((v.name, v.uri, v.icon_name, v.can_eject) for v in snapshot.volumes),
        )
        if sidebar_key == getattr(self, "_sidebar_key", None):
            return
        self._sidebar_key = sidebar_key

        for child in self._sidebar_box.get_children():
            self._sidebar_box.remove(child)

        self._sidebar_box.pack_start(
            self._make_sidebar_button("Home", HOME_URI, "user-home-symbolic", active_uri),
            False,
            False,
            0,
        )
        self._sidebar_box.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
        )

        def _heading(text: str) -> None:
            label = Gtk.Label(label=text, xalign=0.0)
            label.get_style_context().add_class("files-menu-heading")
            self._sidebar_box.pack_start(label, False, False, 0)

        if snapshot.pinned:
            _heading("Pinned")
        for place in self.controller.home_snapshot.pinned:
            self._sidebar_box.pack_start(
                self._make_sidebar_button(place.label, place.uri, place.icon_name, active_uri),
                False,
                False,
                0,
            )

        if self.controller.home_snapshot.volumes:
            self._sidebar_box.pack_start(
                Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
            )
            _heading("Devices")
            for vol in self.controller.home_snapshot.volumes:
                if vol.uri:
                    vol_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
                    vol_btn = self._make_sidebar_button(
                        vol.name, vol.uri, vol.icon_name, active_uri
                    )
                    vol_row.pack_start(vol_btn, True, True, 0)
                    if vol.can_eject:
                        eject_btn = Gtk.Button.new_from_icon_name(
                            "media-eject-symbolic", Gtk.IconSize.MENU
                        )
                        eject_btn.set_relief(Gtk.ReliefStyle.NONE)
                        eject_btn.set_tooltip_text(f"Eject {vol.name}")
                        eject_btn.connect(
                            "clicked",
                            lambda _w, u=vol.uri: self.controller.eject_volume(u),
                        )
                        vol_row.pack_end(eject_btn, False, False, 0)
                    self._sidebar_box.pack_start(vol_row, False, False, 0)

        self._sidebar_box.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
        )
        self._sidebar_box.pack_start(
            self._make_sidebar_button("Trash", TRASH_URI, "user-trash-symbolic", active_uri),
            False,
            False,
            0,
        )

        self._sidebar_box.show_all()

    def _make_sidebar_button(self, label: str, uri: str, icon_name: str, active_uri: str):
        Gtk = self._Gtk
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.get_style_context().add_class("files-sidebar-btn")
        if uri == active_uri:
            btn.get_style_context().add_class("files-sidebar-btn-active")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
        lbl = Gtk.Label(label=label, xalign=0.0)
        lbl.set_ellipsize(self._Pango.EllipsizeMode.END)
        row.pack_start(lbl, True, True, 0)
        btn.add(row)
        btn.connect("clicked", lambda _w, u=uri: self._navigate_to(Location.from_uri(u)))
        btn.connect(
            "button-press-event",
            lambda _w, ev, u=uri: self._on_place_middle_click(ev, u),
        )
        if uri != HOME_URI:
            self._install_file_drop_target(btn, lambda u=uri: u)
        return btn

    def _render_content(self) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        render_key = (
            tab.tab_id,
            tab.location.uri,
            tab.load_state,
            tab.view_mode,
            tab.sort_key,
            tab.sort_descending,
            tab.search_query,
            tuple(tab.visible_items()),
            self.model.icon_zoom,
            self.model.show_recent_on_home,
            len(self.controller.home_snapshot.pinned),
        )
        if (
            render_key == self._last_content_render_key
            and tab.pending_focus_uri is None
            and tab.pending_inline_rename_uri is None
        ):
            return
        self._last_content_render_key = render_key

        if tab.location.uri == HOME_URI:
            self._render_home()
            self._content_stack.set_visible_child_name("home")
            return
        self._state_spinner.stop()
        self._state_spinner.hide()
        icon = "dialog-warning-symbolic"
        if tab.load_state == TabLoadState.INACCESSIBLE:
            icon = "changes-prevent-symbolic"
        elif tab.load_state == TabLoadState.EMPTY or not tab.items:
            icon = "user-trash-symbolic" if tab.location.uri == TRASH_URI else "folder-symbolic"
        elif tab.search_query.strip():
            icon = "edit-find-symbolic"
        self._state_icon.set_from_icon_name(icon, self._Gtk.IconSize.DIALOG)
        self._state_icon.show()
        if tab.load_state == TabLoadState.LOADING:
            self._state_icon.hide()
            self._state_spinner.show()
            self._state_spinner.start()
            self._state_title.set_text("Loading…")
            self._state_detail.set_text(tab.location.posix_path or tab.location.uri)
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.INACCESSIBLE:
            self._state_title.set_text("Permission denied")
            self._state_detail.set_text(tab.error_message or "You do not have access to this folder.")
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.DISAPPEARED:
            self._state_title.set_text("Location no longer exists")
            self._state_detail.set_text(tab.error_message or (tab.location.posix_path or tab.location.uri))
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.ERROR:
            self._state_title.set_text("Cannot open this location")
            self._state_detail.set_text(tab.error_message or "Unknown error.")
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return
        if tab.load_state == TabLoadState.EMPTY or not tab.items:
            in_trash = tab.location.uri == TRASH_URI
            self._state_title.set_text("Trash is empty" if in_trash else "This folder is empty")
            self._state_detail.set_text(
                "Deleted items appear here." if in_trash
                else "Drop files here, or press Ctrl+Shift+N for a new folder."
            )
            self._state_clear_search_btn.hide()
            self._content_stack.set_visible_child_name("state")
            return

        visible = tab.visible_items()
        if not visible and tab.search_query.strip():
            self._state_title.set_text(f'No items match "{tab.search_query.strip()}"')
            self._state_detail.set_text(tab.location.posix_path or tab.location.uri)
            self._state_clear_search_btn.show()
            self._content_stack.set_visible_child_name("state")
            return

        if tab.view_mode == ViewMode.ICONS:
            self._render_directory_icons(visible)
            self._content_stack.set_visible_child_name("icons")
        else:
            self._render_directory_list(visible)
            self._content_stack.set_visible_child_name("directory")

    def _make_item_icon_widget(self, item: FileItem, *, pixel_size: int):
        Gtk = self._Gtk
        try:
            gicon = resolve_mime_gicon(item.mime_type, is_dir=item.is_dir)
            img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DIALOG)
        except Exception:
            fallback = "folder" if item.is_dir else "text-x-generic"
            img = Gtk.Image.new_from_icon_name(fallback, Gtk.IconSize.DIALOG)
        img.set_pixel_size(pixel_size)
        return img

    def _render_directory_icons(self, items: list[FileItem]) -> None:
        Gtk, Pango, GLib = self._Gtk, self._Pango, self._GLib
        self._icons_thumb_seq += 1
        thumb_seq = self._icons_thumb_seq
        self._render_seq += 1
        render_seq = self._render_seq

        vadj = self._icons_scroll.get_vadjustment()
        tab = self.model.active_tab
        saved_scroll = (
            tab.scroll_positions.get(tab.location.uri, tab.scroll_offset)
            if tab is not None
            else 0.0
        )
        focus_uri = tab.pending_focus_uri if tab is not None else None
        selected_set = set(tab.selection) if tab is not None else set()
        focus_widget_holder: list[object] = []

        for child in self._icons_flowbox.get_children():
            self._icons_flowbox.remove(child)

        pixel_size, tile_w, tile_h, max_chars = ICON_ZOOM_METRICS[self.model.icon_zoom]
        chunk_size = 160

        def _append_chunk(start: int) -> bool:
            if render_seq != self._render_seq:
                return False
            end = min(start + chunk_size, len(items))
            thumb_jobs: list[tuple[FileItem, object]] = []
            for item in items[start:end]:
                tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                tile.set_size_request(tile_w, tile_h)
                locked = item.is_dir and not item.is_writable
                tip = (
                    f"{item.name} → {item.symlink_target}"
                    if item.symlink_target
                    else item.name
                )
                tile.set_tooltip_text(f"{tip} (read-only)" if locked else tip)
                tile.get_style_context().add_class("files-icon-tile")
                if item.is_broken_symlink:
                    tile.get_style_context().add_class("files-broken-symlink")

                icon_img = self._make_item_icon_widget(item, pixel_size=pixel_size)
                icon_img.set_halign(Gtk.Align.CENTER)
                tile.pack_start(icon_img, False, False, 2)

                display_name = item.name
                lbl = Gtk.Label(label=display_name)
                lbl.set_justify(Gtk.Justification.CENTER)
                lbl.set_line_wrap(True)
                lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                lbl.set_lines(2)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                lbl.set_max_width_chars(max_chars)
                lbl.set_halign(Gtk.Align.CENTER)
                tile.pack_start(lbl, False, False, 0)

                child = Gtk.FlowBoxChild()
                child._kali_item = item
                ev = Gtk.EventBox()
                ev.set_visible_window(False)
                ev.set_above_child(False)
                ev.add(tile)
                ev.connect(
                    "button-press-event",
                    lambda w, event, fi=item, c=child: self._on_item_button_press(event, fi, w, c),
                )
                self._install_file_drag_source(ev, item)
                if item.is_dir:
                    self._install_file_drop_target(ev, lambda u=item.uri: u)
                child.add(ev)
                self._icons_flowbox.add(child)
                if item.uri in selected_set:
                    self._icons_flowbox.select_child(child)
                if focus_uri and item.uri == focus_uri:
                    focus_widget_holder.append(child)
                if not item.is_dir:
                    thumb_jobs.append((item, icon_img))

            self._icons_flowbox.show_all()
            if thumb_jobs:
                self._load_icon_thumbnails_async(thumb_jobs, thumb_seq)
            if end < len(items):
                GLib.idle_add(_append_chunk, end)
            else:
                if focus_widget_holder:
                    target_w = focus_widget_holder[0]
                    inline_rename_uri = tab.pending_inline_rename_uri if tab is not None else None
                    if tab is not None:
                        tab.pending_focus_uri = None
                        if inline_rename_uri == focus_uri:
                            tab.pending_inline_rename_uri = None

                    def _focus_icon_target(w=target_w, do_rename=(inline_rename_uri == focus_uri)) -> bool:
                        self._scroll_widget_into_view(self._icons_scroll, w)
                        w.grab_focus()
                        self._selection_anchor_index = w.get_index()
                        if do_rename and hasattr(w, "_kali_item"):
                            self._begin_inline_rename(w._kali_item)
                        return False

                    GLib.idle_add(_focus_icon_target)
                elif vadj is not None and saved_scroll > 0:
                    GLib.idle_add(
                        lambda: (vadj.set_value(min(saved_scroll, vadj.get_upper())), False)[1]
                    )
            return False

        _append_chunk(0)

    def _load_icon_thumbnails_async(self, jobs: list[tuple[FileItem, object]], seq: int) -> None:
        GLib = self._GLib

        def _worker() -> None:
            try:
                from gi.repository import GdkPixbuf
            except Exception:
                return
            for item, image_widget in jobs:
                if seq != self._icons_thumb_seq:
                    return
                thumb_path = freedesktop_thumbnail_path(item.uri)
                path_str = str(thumb_path) if thumb_path is not None else None
                if (
                    path_str is None
                    and item.mime_type in PREVIEWABLE_IMAGE_MIMES
                    and 0 < item.size <= MAX_DIRECT_IMAGE_PREVIEW_BYTES
                ):
                    loc = Location.from_uri(item.uri)
                    if loc.posix_path and os.path.isfile(loc.posix_path):
                        path_str = loc.posix_path
                if path_str is None:
                    continue
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path_str, 56, 48, True)
                except Exception:
                    continue

                def _apply(w=image_widget, pb=pixbuf) -> bool:
                    if seq == self._icons_thumb_seq:
                        w.set_from_pixbuf(pb)
                    return False

                GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_details_pane(self) -> None:
        Gtk, Pango = self._Gtk, self._Pango
        if not self.model.preview_pane_visible:
            self._details_scroll.hide()
            return

        self._details_scroll.show_all()
        for child in self._details_box.get_children():
            self._details_box.remove(child)

        hdr = Gtk.Label(label="Details", xalign=0.0)
        hdr.get_style_context().add_class("kali-ux-title")
        self._details_box.pack_start(hdr, False, False, 0)

        tab = self.model.active_tab
        if tab is None:
            return

        summary = self.controller.active_selection_summary()
        if summary.item_count == 0:
            lbl = Gtk.Label(label=tab.title, xalign=0.0)
            sub = Gtk.Label(
                label=(
                    "Virtual Home view"
                    if tab.location.uri == HOME_URI
                    else f"{len(tab.items)} items in folder"
                ),
                xalign=0.0,
            )
            sub.get_style_context().add_class("kali-ux-muted")
            self._details_box.pack_start(lbl, False, False, 0)
            self._details_box.pack_start(sub, False, False, 0)
            self._details_box.show_all()
            return

        if summary.item_count > 1:
            count_lbl = Gtk.Label(label=f"{summary.item_count} items selected", xalign=0.0)
            breakdown = Gtk.Label(
                label=f"{summary.folder_count} folders · {summary.file_count} files",
                xalign=0.0,
            )
            breakdown.get_style_context().add_class("kali-ux-muted")
            size_lbl = Gtk.Label(
                label=f"Total file size: {format_size(summary.total_size_bytes)}",
                xalign=0.0,
            )
            self._details_box.pack_start(count_lbl, False, False, 0)
            self._details_box.pack_start(breakdown, False, False, 0)
            self._details_box.pack_start(size_lbl, False, False, 0)
            self._details_box.show_all()
            return

        item = summary.single_item
        assert item is not None

        preview_img = Gtk.Image.new_from_icon_name(
            "folder" if item.is_dir else "text-x-generic", Gtk.IconSize.DIALOG
        )
        self._details_box.pack_start(preview_img, False, False, 4)

        name_lbl = Gtk.Label(label=item.name, xalign=0.0)
        name_lbl.set_line_wrap(True)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._details_box.pack_start(name_lbl, False, False, 0)

        for key, value in (
            ("Type", describe_mime_type(item.mime_type, is_dir=item.is_dir)),
            ("Size", format_size(item.size, is_dir=item.is_dir)),
            ("Modified", format_modified_ts(item.modified_ts)),
        ):
            k_lbl = Gtk.Label(label=key, xalign=0.0)
            k_lbl.get_style_context().add_class("kali-ux-muted")
            v_lbl = Gtk.Label(label=value, xalign=0.0)
            v_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            self._details_box.pack_start(k_lbl, False, False, 0)
            self._details_box.pack_start(v_lbl, False, False, 0)

        extra_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._details_box.pack_start(extra_box, False, False, 0)
        self._details_box.show_all()

        # Load GIO metadata, thumbnail pixbuf, and bounded text snippet off the UI thread.
        self._load_details_async(item.uri, preview_img, extra_box)

    def _load_details_async(self, uri: str, image_widget, extra_box) -> None:
        self._preview_seq += 1
        seq = self._preview_seq
        GLib, Gtk, Pango = self._GLib, self._Gtk, self._Pango

        def _worker() -> None:
            details = self.controller.metadata_provider.get_details(uri)
            pixbuf = None
            if details is not None and details.thumbnail_path:
                try:
                    from gi.repository import GdkPixbuf

                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        details.thumbnail_path, 192, 144, True
                    )
                except Exception:
                    pixbuf = None

            def _apply() -> bool:
                if seq != self._preview_seq or not self.model.preview_pane_visible:
                    return False
                if pixbuf is not None:
                    image_widget.set_from_pixbuf(pixbuf)
                if details is not None:
                    for key, value in (
                        ("Permissions", details.permissions),
                        ("Owner", details.owner),
                        ("Symlink Target", details.symlink_target),
                    ):
                        if value:
                            k_lbl = Gtk.Label(label=key, xalign=0.0)
                            k_lbl.get_style_context().add_class("kali-ux-muted")
                            v_lbl = Gtk.Label(label=value, xalign=0.0)
                            v_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                            extra_box.pack_start(k_lbl, False, False, 0)
                            extra_box.pack_start(v_lbl, False, False, 0)
                    if details.text_preview:
                        snippet_lbl = Gtk.Label(label=details.text_preview, xalign=0.0)
                        snippet_lbl.set_line_wrap(True)
                        snippet_lbl.get_style_context().add_class("files-text-preview")
                        extra_box.pack_start(snippet_lbl, False, False, 6)
                    extra_box.show_all()
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_home(self) -> None:
        Gtk = self._Gtk
        for child in self._home_box.get_children():
            self._home_box.remove(child)

        snap = self.controller.home_snapshot

        title = Gtk.Label(label="Home", xalign=0.0)
        title.get_style_context().add_class("kali-ux-title")
        self._home_box.pack_start(title, False, False, 0)

        pinned_hdr = Gtk.Label(label="Quick Access", xalign=0.0)
        pinned_hdr.get_style_context().add_class("kali-ux-muted")
        self._home_box.pack_start(pinned_hdr, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(4)
        flow.set_column_spacing(10)
        flow.set_row_spacing(10)
        for place in snap.pinned:
            card_btn = Gtk.Button()
            card_btn.get_style_context().add_class("kali-ux-card")
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.pack_start(
                Gtk.Image.new_from_icon_name(place.icon_name, Gtk.IconSize.LARGE_TOOLBAR),
                False,
                False,
                0,
            )
            box.pack_start(Gtk.Label(label=place.label, xalign=0.0), True, True, 0)
            card_btn.add(box)
            card_btn.connect(
                "clicked",
                lambda _w, u=place.uri: self._navigate_to(Location.from_uri(u)),
            )
            card_btn.connect(
                "button-press-event",
                lambda _w, ev, u=place.uri: self._on_place_middle_click(ev, u),
            )
            flow.add(card_btn)
        self._home_box.pack_start(flow, False, False, 0)

        if self.model.show_recent_on_home:
            recent_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            recent_hdr = Gtk.Label(label="Recent Files", xalign=0.0)
            recent_hdr.get_style_context().add_class("kali-ux-muted")
            hide_recent_btn = Gtk.Button(label="Hide")
            hide_recent_btn.set_relief(Gtk.ReliefStyle.NONE)
            hide_recent_btn.get_style_context().add_class("files-crumb-btn")
            hide_recent_btn.set_tooltip_text("Hide recent files on Home")
            hide_recent_btn.connect(
                "clicked", lambda *_: self.controller.set_show_recent_on_home(False)
            )
            recent_row.pack_start(recent_hdr, True, True, 0)
            recent_row.pack_end(hide_recent_btn, False, False, 0)
            self._home_box.pack_start(recent_row, False, False, 0)

            if snap.recent_files:
                recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for rec in snap.recent_files:
                    rec_btn = Gtk.Button()
                    rec_btn.set_relief(Gtk.ReliefStyle.NONE)
                    rec_btn.get_style_context().add_class("files-sidebar-btn")
                    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                    row.pack_start(
                        Gtk.Image.new_from_icon_name(
                            "document-open-recent-symbolic", Gtk.IconSize.MENU
                        ),
                        False,
                        False,
                        0,
                    )
                    row.pack_start(Gtk.Label(label=rec.name, xalign=0.0), True, True, 0)
                    rec_btn.add(row)
                    rec_btn.connect("clicked", lambda _w, u=rec.uri: self.controller.open_file(u))
                    recent_box.pack_start(rec_btn, False, False, 0)
                self._home_box.pack_start(recent_box, False, False, 0)
            else:
                empty_recent = Gtk.Label(
                    label="No recent GTK/GIO files available yet.",
                    xalign=0.0,
                )
                empty_recent.get_style_context().add_class("kali-ux-muted")
                self._home_box.pack_start(empty_recent, False, False, 0)

        self._home_box.show_all()

    def _render_directory_list(self, items: list[FileItem]) -> None:
        Gtk, Pango, GLib = self._Gtk, self._Pango, self._GLib
        self._render_seq += 1
        render_seq = self._render_seq

        tab = self.model.active_tab
        if tab is not None:
            arrow = "pan-down-symbolic" if tab.sort_descending else "pan-up-symbolic"
            for key, base_title in (
                (SortKey.NAME, "Name"),
                (SortKey.MODIFIED, "Date Modified"),
                (SortKey.TYPE, "Type"),
                (SortKey.SIZE, "Size"),
            ):
                btn = self._col_header_buttons.get(key)
                if btn is not None:
                    btn.set_label(base_title)
                    btn.set_image_position(Gtk.PositionType.RIGHT)
                    btn.set_always_show_image(True)
                    btn.set_image(
                        Gtk.Image.new_from_icon_name(arrow, Gtk.IconSize.MENU)
                        if tab.sort_key == key else None
                    )

        vadj = self._dir_scroll.get_vadjustment()
        saved_scroll = (
            tab.scroll_positions.get(tab.location.uri, tab.scroll_offset)
            if tab is not None
            else 0.0
        )
        focus_uri = tab.pending_focus_uri if tab is not None else None
        selected_set = set(tab.selection) if tab is not None else set()
        focus_widget_holder: list[object] = []

        for child in self._dir_listbox.get_children():
            child.destroy()

        chunk_size = 160

        def _append_chunk(start: int) -> bool:
            if render_seq != self._render_seq:
                return False
            end = min(start + chunk_size, len(items))
            for item in items[start:end]:
                row = Gtk.ListBoxRow()
                row._kali_item = item
                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                hbox.set_border_width(6)
                if item.is_broken_symlink:
                    hbox.get_style_context().add_class("files-broken-symlink")
                hbox.pack_start(
                    self._make_item_icon_widget(item, pixel_size=20), False, False, 0
                )

                name_box = Gtk.Box(spacing=6)
                name_lbl = Gtk.Label(label=item.name, xalign=0.0)
                name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                name_box.pack_start(name_lbl, False, True, 0)
                emblem = None
                if item.is_broken_symlink:
                    emblem = ("dialog-warning-symbolic", "Broken link")
                elif item.is_dir and not item.is_writable:
                    emblem = ("changes-prevent-symbolic", "Read-only")
                elif item.is_symlink:
                    emblem = ("emblem-symbolic-link", "Link")
                if emblem:
                    image = Gtk.Image.new_from_icon_name(emblem[0], Gtk.IconSize.MENU)
                    image.set_tooltip_text(emblem[1])
                    name_box.pack_start(image, False, False, 0)
                hbox.pack_start(name_box, True, True, 0)
                row._kali_name_box, row._kali_name_lbl = name_box, name_lbl

                mtime_lbl = Gtk.Label(label=_friendly_date(item.modified_ts), xalign=0.0)
                mtime_lbl.set_width_chars(16)
                mtime_lbl.set_max_width_chars(16)
                self._col_groups[SortKey.MODIFIED].add_widget(mtime_lbl)
                mtime_lbl.get_style_context().add_class("kali-ux-muted")
                hbox.pack_start(mtime_lbl, False, False, 0)

                kind_lbl = Gtk.Label(
                    label=describe_mime_type(item.mime_type, is_dir=item.is_dir), xalign=0.0
                )
                kind_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                kind_lbl.set_width_chars(16)
                kind_lbl.set_max_width_chars(16)
                self._col_groups[SortKey.TYPE].add_widget(kind_lbl)
                kind_lbl.get_style_context().add_class("kali-ux-muted")
                hbox.pack_start(kind_lbl, False, False, 0)

                size_lbl = Gtk.Label(label="" if item.is_dir else format_size(item.size), xalign=1.0)
                size_lbl.set_width_chars(10)
                size_lbl.set_max_width_chars(10)
                self._col_groups[SortKey.SIZE].add_widget(size_lbl)
                size_lbl.get_style_context().add_class("kali-ux-muted")
                hbox.pack_start(size_lbl, False, False, 0)

                ev = Gtk.EventBox()
                ev.set_visible_window(False)
                ev.set_above_child(False)
                ev.add(hbox)
                ev.connect(
                    "button-press-event",
                    lambda w, event, fi=item, r=row: self._on_item_button_press(event, fi, w, r),
                )
                self._install_file_drag_source(ev, item)
                if item.is_dir:
                    self._install_file_drop_target(ev, lambda u=item.uri: u)
                row.add(ev)
                self._dir_listbox.add(row)
                if item.uri in selected_set:
                    self._dir_listbox.select_row(row)
                if focus_uri and item.uri == focus_uri:
                    focus_widget_holder.append(row)

            self._dir_listbox.show_all()
            if end < len(items):
                GLib.idle_add(_append_chunk, end)
            else:
                if focus_widget_holder:
                    target_w = focus_widget_holder[0]
                    inline_rename_uri = tab.pending_inline_rename_uri if tab is not None else None
                    if tab is not None:
                        tab.pending_focus_uri = None
                        if inline_rename_uri == focus_uri:
                            tab.pending_inline_rename_uri = None

                    def _focus_list_target(w=target_w, do_rename=(inline_rename_uri == focus_uri)) -> bool:
                        self._scroll_widget_into_view(self._dir_scroll, w)
                        w.grab_focus()
                        self._selection_anchor_index = w.get_index()
                        if do_rename and hasattr(w, "_kali_item"):
                            self._begin_inline_rename(w._kali_item)
                        return False

                    GLib.idle_add(_focus_list_target)
                elif vadj is not None and saved_scroll > 0:
                    GLib.idle_add(
                        lambda: (vadj.set_value(min(saved_scroll, vadj.get_upper())), False)[1]
                    )
            return False

        _append_chunk(0)

    def _render_status(self) -> None:
        tab = self.model.active_tab
        if tab is None:
            self._status_label.set_text("")
            return
        notice = self.controller.status_notice
        if notice:
            if self._notice_timer_id is not None:
                try:
                    self._GLib.source_remove(self._notice_timer_id)
                except Exception:
                    pass
            self._notice_timer_id = self._GLib.timeout_add(3000, self._clear_status_notice)
        if tab.location.uri == HOME_URI:
            count = len(self.controller.home_snapshot.pinned)
            base = f"{count} pinned location{'' if count == 1 else 's'}"
            self._status_label.set_text(f"{base}  —  {notice}" if notice else base)
            return
        if tab.load_state == TabLoadState.LOADING:
            self._status_label.set_text("Loading…")
            return
        total = len(tab.items)
        visible = len(tab.visible_items())
        selected = len(tab.selection)
        if tab.search_query.strip():
            if tab.search_in_progress:
                base = f"Searching subfolders… ({visible} match{'es' if visible != 1 else ''})"
            elif tab.search_results is not None:
                base = f"{visible} match{'es' if visible != 1 else ''} in folder & subfolders"
            else:
                base = f"{visible} of {total} items match"
        else:
            base = f"{total} item{'' if total == 1 else 's'}"
        if selected:
            base = f"{base}   {selected} selected"
            chosen = tab.selected_items()
            if chosen and not any(i.is_dir for i in chosen):
                base = f"{base}   {format_size(sum(i.size for i in chosen))}"
        self._status_label.set_text(f"{base}  —  {notice}" if notice else base)

    def _clear_status_notice(self) -> bool:
        self._notice_timer_id = None
        if self.controller.status_notice is not None:
            self.controller.status_notice = None
            self._render_status()
        return False
