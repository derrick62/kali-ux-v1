"""Popovers, command buttons, and context menus mixin for Kali UX Files window shell."""

from __future__ import annotations

from pathlib import Path

from kali_ux.features.files.archives import is_archive_name
from kali_ux.features.files.gio_backend import (
    get_default_app_for_mime,
    list_apps_for_mime,
)
from kali_ux.features.files.model import TRASH_URI, FileItem, Location, SortKey
from kali_ux.features.writer.integration import (
    WRITER_SUPPORTED_EXTENSIONS,
    create_new_writer_document_in_dir,
    launch_writer_detached,
)


class FilesMenusMixin:
    """Builds command bar popovers, item/background context menus, and tab context menus."""

    def _make_cmd_button(self, icon_name: str, label: str | None, tooltip: str):
        Gtk = self._Gtk
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.get_style_context().add_class("files-cmd-btn")
        btn.set_tooltip_text(tooltip)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
        if label:
            box.pack_start(Gtk.Label(label=label), False, False, 0)
        btn.add(box)
        return btn

    def _build_sort_popover(self, relative_to):
        Gtk = self._Gtk
        pop = Gtk.Popover.new(relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(190, -1)
        pop.add(box)

        def _populate(*_args) -> None:
            for child in box.get_children():
                box.remove(child)
            tab = self.model.active_tab
            active_key = tab.sort_key if tab is not None else SortKey.NAME
            descending = tab.sort_descending if tab is not None else False

            hdr = Gtk.Label(label="SORT BY", xalign=0.0)
            hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(hdr, False, False, 0)

            for key, title in (
                (SortKey.NAME, "Name"),
                (SortKey.MODIFIED, "Date Modified"),
                (SortKey.TYPE, "Type"),
                (SortKey.SIZE, "Size"),
            ):
                btn = self._make_menu_row(
                    title,
                    icon_name="object-select-symbolic" if key == active_key else None,
                    on_click=lambda k=key: (pop.popdown(), self.controller.set_sort(k)),
                )
                box.pack_start(btn, False, False, 0)

            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

            for is_desc, title in ((False, "Ascending"), (True, "Descending")):
                btn = self._make_menu_row(
                    title,
                    icon_name="object-select-symbolic" if descending == is_desc else None,
                    on_click=lambda d=is_desc, k=active_key: (
                        pop.popdown(),
                        self.controller.set_sort(k, descending=d),
                    ),
                )
                box.pack_start(btn, False, False, 0)

            box.show_all()

        pop.connect("show", _populate)
        _populate()
        return pop

    def _make_menu_row(
        self,
        label: str,
        *,
        icon_name: str | None = None,
        gicon=None,
        accel: str | None = None,
        submenu_arrow: bool = False,
        sensitive: bool = True,
        on_click=None,
    ):
        Gtk = self._Gtk
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.get_style_context().add_class("files-sidebar-btn")
        btn.set_sensitive(sensitive)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if gicon is not None:
            img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.MENU)
            img.set_pixel_size(18)
            row.pack_start(img, False, False, 0)
        elif icon_name:
            img = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
            img.set_pixel_size(16)
            row.pack_start(img, False, False, 0)
        else:
            spacer = Gtk.Box()
            spacer.set_size_request(18, -1)
            row.pack_start(spacer, False, False, 0)
        row.pack_start(Gtk.Label(label=label, xalign=0.0), True, True, 0)
        if submenu_arrow:
            arrow = Gtk.Image.new_from_icon_name("pan-end-symbolic", Gtk.IconSize.MENU)
            arrow.set_pixel_size(14)
            row.pack_end(arrow, False, False, 0)
        elif accel:
            acc_lbl = Gtk.Label(label=accel, xalign=1.0)
            acc_lbl.get_style_context().add_class("files-menu-accel")
            row.pack_end(acc_lbl, False, False, 0)
        btn.add(row)
        if on_click is not None:
            btn.connect("clicked", lambda *_: on_click())
        return btn

    def _make_side_submenu_row(
        self,
        parent_pop,
        active_sub_holder: dict[str, object],
        label: str,
        *,
        icon_name: str | None = None,
        sensitive: bool = True,
        build_items: Callable[[object], None],
    ):
        """Create a menu row that pops a side submenu to the right (like Thunar) on hover or click."""
        Gtk = self._Gtk
        trigger = self._make_menu_row(
            label,
            icon_name=icon_name,
            submenu_arrow=True,
            sensitive=sensitive,
        )
        sub_pop = Gtk.Popover.new(trigger)
        sub_pop.set_position(Gtk.PositionType.RIGHT)
        sub_pop.set_modal(False)
        sub_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sub_box.set_border_width(8)
        sub_box.set_size_request(230, -1)
        build_items(sub_box)
        sub_box.show_all()
        sub_pop.add(sub_box)

        def _open_sub(*_args) -> bool:
            if not sensitive:
                return False
            prev = active_sub_holder.get("sub")
            if prev is not None and prev is not sub_pop:
                prev.popdown()
            active_sub_holder["sub"] = sub_pop
            sub_pop.popup()
            return False

        trigger.connect("enter-notify-event", _open_sub)
        trigger.connect("clicked", _open_sub)
        parent_pop.connect("closed", lambda *_: sub_pop.popdown())
        return trigger

    def _make_menu_check_row(
        self,
        label: str,
        *,
        active: bool,
        accel: str | None = None,
        sensitive: bool = True,
        on_toggle=None,
    ):
        Gtk = self._Gtk
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.get_style_context().add_class("files-menu-check")
        chk = Gtk.CheckButton(label=label)
        chk.set_active(active)
        chk.set_sensitive(sensitive)
        if on_toggle is not None:
            chk.connect("toggled", lambda w: on_toggle(bool(w.get_active())))
        row.pack_start(chk, True, True, 0)
        if accel:
            acc_lbl = Gtk.Label(label=accel, xalign=1.0)
            acc_lbl.get_style_context().add_class("files-menu-accel")
            row.pack_end(acc_lbl, False, False, 0)
        return row

    def _build_overflow_popover(self, relative_to):
        Gtk = self._Gtk
        pop = Gtk.Popover.new(relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(275, -1)
        pop.add(box)

        def _populate(*_args) -> None:
            for child in box.get_children():
                box.remove(child)

            tab = self.model.active_tab
            can_pin = tab is not None and not tab.location.is_virtual
            is_pinned = can_pin and self.controller.is_user_pinned(tab.location.uri)
            avail = self.controller.action_availability()

            # Section 1: View & Home Options (real checkboxes)
            view_hdr = Gtk.Label(label="VIEW OPTIONS", xalign=0.0)
            view_hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(view_hdr, False, False, 0)

            box.pack_start(
                self._make_menu_check_row(
                    "Show hidden files",
                    active=self.model.show_hidden,
                    accel="Ctrl+H",
                    on_toggle=lambda val: (
                        self.controller.toggle_hidden() if val != self.model.show_hidden else None
                    ),
                ),
                False,
                False,
                0,
            )
            box.pack_start(
                self._make_menu_check_row(
                    "Show recent files on Home",
                    active=self.model.show_recent_on_home,
                    on_toggle=lambda val: self.controller.set_show_recent_on_home(val),
                ),
                False,
                False,
                0,
            )
            box.pack_start(
                self._make_menu_check_row(
                    "Pin current folder",
                    active=is_pinned,
                    sensitive=can_pin,
                    on_toggle=lambda val: self._set_active_folder_pinned(val),
                ),
                False,
                False,
                0,
            )

            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

            # Section 2: Quick Actions
            act_hdr = Gtk.Label(label="ACTIONS", xalign=0.0)
            act_hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(act_hdr, False, False, 0)

            box.pack_start(
                self._make_menu_row(
                    "Undo last action",
                    icon_name="edit-undo-symbolic",
                    accel="Ctrl+Z",
                    sensitive=self.controller.can_undo,
                    on_click=lambda: (pop.popdown(), self.controller.undo_last_async()),
                ),
                False,
                False,
                0,
            )

            box.pack_start(
                self._make_menu_row(
                    "Redo last action",
                    icon_name="edit-redo-symbolic",
                    accel="Ctrl+Y",
                    sensitive=self.controller.can_redo,
                    on_click=lambda: (pop.popdown(), self.controller.redo_last_async()),
                ),
                False,
                False,
                0,
            )

            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

            # Section 3: Open In
            ext_hdr = Gtk.Label(label="OPEN IN", xalign=0.0)
            ext_hdr.get_style_context().add_class("files-menu-heading")
            box.pack_start(ext_hdr, False, False, 0)

            box.pack_start(
                self._make_menu_row(
                    "Open terminal here",
                    icon_name="utilities-terminal-symbolic",
                    accel="F4",
                    sensitive=avail.can_open_terminal,
                    on_click=lambda: (pop.popdown(), self.controller.open_terminal_here()),
                ),
                False,
                False,
                0,
            )

            box.show_all()

        pop.connect("show", _populate)
        _populate()
        return pop

    def _set_active_folder_pinned(self, pinned: bool) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.is_virtual:
            return
        if pinned:
            self.controller.pin_folder(tab.location)
        else:
            self.controller.unpin_folder(tab.location.uri)

    def _anchor_popover_at_pointer(self, pop, pointer_pos: tuple[float, float] | None) -> None:
        if pointer_pos is None:
            return
        rect = self._Gdk.Rectangle()
        rect.x = int(pointer_pos[0])
        rect.y = int(pointer_pos[1])
        rect.width = 1
        rect.height = 1
        pop.set_pointing_to(rect)
        pop.set_position(self._Gtk.PositionType.BOTTOM)

    def _show_context_menu(
        self,
        anchor_widget,
        item: FileItem | None = None,
        *,
        pointer_pos: tuple[float, float] | None = None,
    ) -> None:
        Gtk = self._Gtk
        if item is not None:
            tab = self.model.active_tab
            if tab is not None and item.uri not in tab.selection:
                tab.set_selection([item.uri])
                self._render_action_bar()
                self._render_details_pane()
                self._render_status()

        avail = self.controller.action_availability()
        pop = Gtk.Popover.new(anchor_widget)
        self._anchor_popover_at_pointer(pop, pointer_pos)
        self._context_popover = pop
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        outer.set_border_width(8)
        outer.set_size_request(255, -1)

        # Compact quick-action icon row (Cut, Copy, Paste, Rename, Move to Trash)
        quick_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        quick_row.get_style_context().add_class("files-context-quick-row")
        for icon, tip, enabled, action in (
            ("edit-cut-symbolic", "Cut (Ctrl+X)", avail.can_cut, self.controller.cut_selected),
            ("edit-copy-symbolic", "Copy (Ctrl+C)", avail.can_copy, self.controller.copy_selected),
            ("edit-paste-symbolic", "Paste (Ctrl+V)", avail.can_paste, self._start_paste),
            ("document-edit-symbolic", "Rename (F2)", avail.can_rename, self._prompt_rename),
            (
                "user-trash-symbolic",
                "Move to Trash (Delete)",
                avail.can_trash,
                self.controller.trash_selected_async,
            ),
        ):
            btn = self._make_cmd_button(icon, None, tip)
            btn.set_sensitive(enabled)
            btn.connect("clicked", lambda _w, fn=action, p=pop: (p.popdown(), fn()))
            quick_row.pack_start(btn, True, True, 0)
        outer.pack_start(quick_row, False, False, 0)
        outer.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

        active_sub: dict[str, object] = {"sub": None}

        def _close_active_sub(*_args) -> bool:
            sub = active_sub.get("sub")
            if sub is not None:
                sub.popdown()
                active_sub["sub"] = None
            return False

        def _add_row(
            label: str,
            callback,
            *,
            icon: str | None = None,
            gicon=None,
            accel: str | None = None,
            sensitive: bool = True,
        ) -> None:
            btn = self._make_menu_row(
                label,
                icon_name=icon,
                gicon=gicon,
                accel=accel,
                sensitive=sensitive,
                on_click=lambda fn=callback, p=pop: (_close_active_sub(), p.popdown(), fn()),
            )
            btn.connect("enter-notify-event", _close_active_sub)
            outer.pack_start(btn, False, False, 0)

        in_trash = self.model.active_tab is not None and self.model.active_tab.location.uri == TRASH_URI

        if item is None:
            if in_trash:
                _add_row(
                    "Empty Trash",
                    self._confirm_empty_trash,
                    icon="edit-clear-all-symbolic",
                    sensitive=avail.can_empty_trash,
                )
            else:
                def _build_new_submenu(sub_box) -> None:
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Folder…",
                            icon_name="folder-new-symbolic",
                            accel="Ctrl+Shift+N",
                            sensitive=avail.can_create_folder,
                            on_click=lambda: (_close_active_sub(), pop.popdown(), self._prompt_new_folder()),
                        ),
                        False,
                        False,
                        0,
                    )
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Empty File…",
                            icon_name="document-new-symbolic",
                            sensitive=avail.can_create_folder,
                            on_click=lambda: (_close_active_sub(), pop.popdown(), self._prompt_new_file()),
                        ),
                        False,
                        False,
                        0,
                    )
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Document (Kali UX Writer)",
                            icon_name="x-office-document-symbolic",
                            sensitive=avail.can_create_folder,
                            on_click=lambda: (
                                _close_active_sub(),
                                pop.popdown(),
                                self._create_new_writer_document(),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )

                outer.pack_start(
                    self._make_side_submenu_row(
                        pop,
                        active_sub,
                        "New",
                        icon_name="list-add-symbolic",
                        sensitive=avail.can_create_folder,
                        build_items=_build_new_submenu,
                    ),
                    False,
                    False,
                    0,
                )
                _add_row(
                    "Paste",
                    self._start_paste,
                    icon="edit-paste-symbolic",
                    accel="Ctrl+V",
                    sensitive=avail.can_paste,
                )
                outer.pack_start(
                    Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
                )
                _add_row(
                    "Open Terminal Here",
                    self.controller.open_terminal_here,
                    icon="utilities-terminal-symbolic",
                    accel="F4",
                    sensitive=avail.can_open_terminal,
                )
        elif in_trash:
            _add_row(
                "Restore from Trash",
                self.controller.restore_selected_from_trash_async,
                icon="edit-undo-symbolic",
                sensitive=avail.can_restore_from_trash,
            )
            _add_row(
                "Delete Permanently…",
                self._confirm_permanent_delete,
                icon="edit-delete-symbolic",
                accel="Shift+Del",
                sensitive=avail.can_permanent_delete,
            )
        else:
            selected_now = tab.selected_items() if tab is not None else []
            multi_selected = len(selected_now) > 1
            selected_files = [it for it in selected_now if not it.is_dir]
            if multi_selected:
                _add_row(
                    f"Open ({len(selected_now)} items)",
                    self._activate_selected_items,
                    icon="document-open-symbolic",
                    accel="Enter",
                )
            elif item.is_dir:
                _add_row(
                    "Open",
                    lambda i=item: self._navigate_to(Location.from_uri(i.uri)),
                    icon="folder-open-symbolic",
                    accel="Enter",
                )
                _add_row(
                    "Open in New Tab",
                    lambda i=item: self._new_tab(Location.from_uri(i.uri), activate=False),
                    icon="tab-new-symbolic",
                )
                _add_row(
                    "Open Terminal Here",
                    lambda i=item: self.controller.open_terminal_here(i.uri),
                    icon="utilities-terminal-symbolic",
                    accel="F4",
                )
                if self.controller.is_user_pinned(item.uri):
                    _add_row(
                        "Unpin from Quick Access",
                        lambda i=item: self.controller.unpin_folder(i.uri),
                        icon="non-starred-symbolic",
                    )
                else:
                    _add_row(
                        "Pin to Quick Access",
                        lambda i=item: self.controller.pin_folder(Location.from_uri(i.uri)),
                        icon="starred-symbolic",
                    )
            else:
                _add_row(
                    "Open",
                    lambda i=item: self._open_or_choose_app(i),
                    icon="document-open-symbolic",
                    accel="Enter",
                )
                if item.is_executable:
                    _add_row(
                        "Run in Terminal",
                        lambda i=item: self.controller.run_in_terminal(i.uri),
                        icon="utilities-terminal-symbolic",
                    )

            if (not multi_selected and not item.is_dir) or (multi_selected and selected_files):
                primary_file = item if not item.is_dir else selected_files[0]
                target_uris = [it.uri for it in selected_files] if multi_selected else [primary_file.uri]
                apps = list_apps_for_mime(primary_file.mime_type)
                default_app = get_default_app_for_mime(primary_file.mime_type)
                default_id = default_app.desktop_id if default_app is not None else None

                def _build_open_with_submenu(
                    sub_box,
                    choices=apps,
                    target=primary_file,
                    uris_batch=target_uris,
                    def_id=default_id,
                ) -> None:
                    for app in choices:
                        lbl = (
                            f"{app.display_name} (Default)"
                            if app.desktop_id == def_id
                            else app.display_name
                        )
                        sub_box.pack_start(
                            self._make_menu_row(
                                lbl,
                                icon_name="application-x-executable",
                                gicon=app.gicon,
                                on_click=lambda ub=uris_batch, aid=app.desktop_id: (
                                    _close_active_sub(),
                                    pop.popdown(),
                                    self.controller.open_files_with(ub, aid),
                                ),
                            ),
                            False,
                            False,
                            0,
                        )
                    if choices:
                        sub_box.pack_start(
                            Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL),
                            False,
                            False,
                            4,
                        )
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Choose Another Application…",
                            icon_name="preferences-desktop-default-applications-symbolic",
                            on_click=lambda t=target, ub=uris_batch: (
                                _close_active_sub(),
                                pop.popdown(),
                                self._show_open_with_dialog(t, uris=ub),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )

                outer.pack_start(
                    self._make_side_submenu_row(
                        pop,
                        active_sub,
                        "Open With",
                        icon_name="applications-other-symbolic",
                        build_items=_build_open_with_submenu,
                    ),
                    False,
                    False,
                    0,
                )
                if Path(item.name).suffix.lower() in WRITER_SUPPORTED_EXTENSIONS:
                    _add_row(
                        "Open in Kali UX Writer",
                        lambda i=item: launch_writer_detached(
                            Location.from_uri(i.uri).posix_path or i.uri
                        ),
                        icon="x-office-document-symbolic",
                    )
                if is_archive_name(item.name):
                    outer.pack_start(
                        Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
                    )
                    _add_row(
                        "Extract Here",
                        lambda i=item: self.controller.extract_archive_async(i.uri),
                        icon="package-x-generic-symbolic",
                    )
                    _add_row(
                        "Extract To…",
                        lambda i=item: self._prompt_extract_to(i.uri),
                        icon="folder-open-symbolic",
                    )

            outer.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
            _add_row(
                "Compress…",
                self._prompt_compress,
                icon="package-x-generic-symbolic",
                sensitive=avail.can_copy,
            )
            _add_row(
                "Duplicate",
                self.controller.duplicate_selected_async,
                icon="edit-copy-symbolic",
                sensitive=avail.can_copy,
            )
            _add_row(
                "Make Link",
                lambda i=item: self.controller.make_link_async(i.uri),
                icon="emblem-symbolic-link",
                sensitive=avail.can_create_folder,
            )

            def _build_send_to_submenu(sub_box, target=item) -> None:
                desktop_dir = Path.home() / "Desktop"
                if desktop_dir.is_dir():
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Desktop (Create Link)",
                            icon_name="user-desktop-symbolic",
                            on_click=lambda t=target: (
                                _close_active_sub(),
                                pop.popdown(),
                                self.controller.make_link_async(
                                    t.uri, Location.from_path(desktop_dir).uri
                                ),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )
                if target.is_dir:
                    sub_box.pack_start(
                        self._make_menu_row(
                            "Quick Access",
                            icon_name="starred-symbolic",
                            on_click=lambda t=target: (
                                _close_active_sub(),
                                pop.popdown(),
                                self.controller.pin_folder(Location.from_uri(t.uri)),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )
                removable = [
                    v for v in self.controller.home_snapshot.volumes if v.can_eject and v.uri
                ]
                for vol in removable:
                    sub_box.pack_start(
                        self._make_menu_row(
                            vol.name,
                            icon_name="drive-removable-media-symbolic",
                            on_click=lambda v_uri=vol.uri: (
                                _close_active_sub(),
                                pop.popdown(),
                                self._start_drop_transfer(
                                    list(self.model.active_tab.selection)
                                    if self.model.active_tab
                                    else [target.uri],
                                    v_uri,
                                    copy_requested=True,
                                ),
                            ),
                        ),
                        False,
                        False,
                        0,
                    )

            outer.pack_start(
                self._make_side_submenu_row(
                    pop,
                    active_sub,
                    "Send To",
                    icon_name="document-send-symbolic",
                    build_items=_build_send_to_submenu,
                ),
                False,
                False,
                0,
            )
            _add_row(
                "Copy Location",
                lambda i=item: self._copy_location_text(i.uri),
                icon="insert-link-symbolic",
            )
            _add_row(
                "Delete Permanently…",
                self._confirm_permanent_delete,
                icon="edit-delete-symbolic",
                accel="Shift+Del",
                sensitive=avail.can_permanent_delete,
            )

        outer.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        if item is not None:
            _add_row(
                "Properties…",
                lambda i=item: self._show_properties_dialog(i),
                icon="dialog-information-symbolic",
                accel="Alt+Enter",
            )
        else:
            _add_row(
                "Hide Details" if self.model.preview_pane_visible else "Show Details",
                self.controller.toggle_preview_pane,
                icon="sidebar-show-right-symbolic",
                accel="Alt+P",
            )

        outer.show_all()
        pop.add(outer)
        pop.popup()

    def _copy_location_text(self, uri: str) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        loc = Location.from_uri(uri)
        text = loc.posix_path or uri
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)

    def _create_new_writer_document(self) -> None:
        tab = self.model.active_tab
        if tab is None or not tab.location.posix_path:
            return
        target_dir = Path(tab.location.posix_path)
        if not target_dir.is_dir():
            return
        try:
            created = create_new_writer_document_in_dir(target_dir)
            launch_writer_detached(created)
            if hasattr(self.controller, "refresh_active_tab"):
                self.controller.refresh_active_tab()
        except Exception:
            pass

    def _show_tab_context_menu(
        self,
        anchor_widget,
        tab_id: str,
        *,
        pointer_pos: tuple[float, float] | None = None,
    ) -> None:
        Gtk = self._Gtk
        pop = Gtk.Popover.new(anchor_widget)
        self._anchor_popover_at_pointer(pop, pointer_pos)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(8)
        for label, cb, enabled in (
            ("Duplicate Tab", lambda tid=tab_id: self.controller.duplicate_tab(tid), True),
            (
                "Close Other Tabs",
                lambda tid=tab_id: self.controller.close_other_tabs(tid),
                len(self.model.tabs) > 1,
            ),
            ("Close Tab", lambda tid=tab_id: self._close_tab(tid), True),
        ):
            btn = Gtk.Button(label=label)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("files-sidebar-btn")
            btn.set_sensitive(enabled)
            btn.connect("clicked", lambda _w, fn=cb, p=pop: (p.popdown(), fn()))
            box.pack_start(btn, False, False, 0)
        box.show_all()
        pop.add(box)
        pop.popup()
