"""Input handling, drag-and-drop, rubber-band selection, and keyboard shortcuts mixin for Files."""

from __future__ import annotations

from kali_ux.features.files.model import (
    HOME_URI,
    AddressBarMode,
    FileItem,
    Location,
    ViewMode,
    find_type_ahead_index,
)
from kali_ux.features.files.operations import (
    ConflictPolicy,
    OperationResult,
    OperationStatus,
    decode_uri_list,
)
from kali_ux.features.files.session import URI_LIST_MIME


class FilesInputMixin:
    """Handles DnD, mouse/rubber-band selection, navigation callbacks, search, and keyboard shortcuts."""

    def _active_dir_uri(self) -> str | None:
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI or tab.location.is_virtual:
            return None
        return tab.location.uri

    def _install_file_drag_source(self, widget, item: FileItem) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        uri_target = Gtk.TargetEntry.new(URI_LIST_MIME, 0, 1)
        widget.drag_source_set(
            Gdk.ModifierType.BUTTON1_MASK,
            [uri_target],
            Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
        )

        def _on_drag_get(_w, _ctx, sel, _info, _time, fi=item) -> None:
            tab = self.model.active_tab
            if tab is not None and fi.uri in tab.selection:
                uris = list(tab.selection)
            else:
                uris = [fi.uri]
            sel.set_uris(uris)

        widget.connect("drag-begin", lambda *_: setattr(self, "_pending_single_select", None))
        widget.connect("drag-data-get", _on_drag_get)

    def _install_file_drop_target(self, widget, dest_uri_getter: Callable[[], str | None]) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        uri_target = Gtk.TargetEntry.new(URI_LIST_MIME, 0, 1)
        widget.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [uri_target],
            Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
        )
        widget.connect(
            "drag-data-received",
            lambda _w, ctx, _x, _y, sel, _info, _time: self._handle_uri_drop(
                ctx, sel, dest_uri_getter()
            ),
        )

    def _handle_uri_drop(self, drag_context, selection_data, dest_uri: str | None) -> None:
        if not dest_uri or dest_uri == HOME_URI:
            return
        uris = list(selection_data.get_uris() or ())
        if not uris:
            raw = selection_data.get_text()
            if raw:
                uris = list(decode_uri_list(raw))
        if not uris:
            return
        copy_requested = drag_context.get_selected_action() == self._Gdk.DragAction.COPY
        self._start_drop_transfer(uris, dest_uri, copy_requested=copy_requested)

    def _start_drop_transfer(
        self,
        uris: list[str],
        dest_uri: str,
        *,
        copy_requested: bool,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> None:
        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                choice = self._prompt_conflict_dialog(len(result.conflict_uris))
                if choice is not None:
                    self._start_drop_transfer(
                        uris,
                        dest_uri,
                        copy_requested=copy_requested,
                        conflict=choice,
                    )

        self.controller.drop_uris_into_async(
            uris,
            dest_uri,
            copy_requested=copy_requested,
            conflict=conflict,
            on_done=_on_done,
        )

    def _on_search_changed(self, entry) -> None:
        if self._syncing_search:
            return
        self.controller.set_search_query(entry.get_text())

    def _on_search_key_press(self, _entry, event) -> bool:
        if event.keyval == self._Gdk.KEY_Escape:
            self._clear_search_and_focus()
            return True
        return False

    def _clear_search_and_focus(self) -> None:
        self.controller.clear_search()
        self._dir_listbox.grab_focus()

    def _toggle_pin_active_folder(self) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.is_virtual:
            return
        if self.controller.is_user_pinned(tab.location.uri):
            self.controller.unpin_folder(tab.location.uri)
        else:
            self.controller.pin_folder(tab.location)

    def _dismiss_error(self) -> None:
        self.model.address_bar.error_message = None
        self.controller.clear_transient_error()
        self._error_banner.hide()

    def _capture_active_scroll(self) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return
        scroll_win = self._icons_scroll if tab.view_mode == ViewMode.ICONS else self._dir_scroll
        vadj = scroll_win.get_vadjustment()
        if vadj is not None:
            val = float(vadj.get_value())
            tab.scroll_offset = val
            tab.scroll_positions[tab.location.uri] = val

    @staticmethod
    def _scroll_widget_into_view(scroll_win, widget) -> None:
        vadj = scroll_win.get_vadjustment()
        if vadj is None:
            return
        alloc = widget.get_allocation()
        page_size = vadj.get_page_size()
        if page_size <= 0:
            return
        cur = vadj.get_value()
        top = float(alloc.y)
        bottom = float(alloc.y + alloc.height)
        if top < cur or bottom > (cur + page_size):
            # Center the returned-to folder cleanly inside the viewport.
            target = max(0.0, top - max(0.0, (page_size - alloc.height) / 2.0))
            max_val = max(0.0, vadj.get_upper() - page_size)
            vadj.set_value(min(target, max_val))

    def _navigate_to(self, location: Location) -> None:
        self._capture_active_scroll()
        self.controller.navigate_to(location)

    def _go_back(self) -> None:
        self._capture_active_scroll()
        self.controller.go_back()

    def _go_forward(self) -> None:
        self._capture_active_scroll()
        self.controller.go_forward()

    def _go_up(self) -> None:
        self._capture_active_scroll()
        self.controller.go_up()

    def _new_tab(self, location: Location | None = None, *, activate: bool = True) -> None:
        self._capture_active_scroll()
        self.controller.new_tab(location=location, activate=activate)
        if not activate:
            self._render_tabs()

    def _close_tab(self, tab_id: str | None = None) -> None:
        should_close = self.controller.close_tab(tab_id)
        if should_close and self.window is not None:
            self._restoring_geometry = False
            self._save_session_and_geometry(capture_live=True)
            self.window.destroy()

    def _activate_tab(self, tab_id: str) -> None:
        self._capture_active_scroll()
        self.controller.activate_tab(tab_id)

    def _begin_address_edit(self) -> None:
        self.model.begin_address_edit()
        self._render_navigation_and_address()
        self._address_entry.grab_focus()
        self._address_entry.select_region(0, -1)

    def _on_address_area_click(self, _widget, event) -> bool:
        if event.button == 1:
            self._begin_address_edit()
            return True
        return False

    def _on_address_activate(self, entry) -> None:
        if not self.controller.commit_address(entry.get_text()):
            self._render_navigation_and_address()

    def _on_address_entry_key(self, _entry, event) -> bool:
        if event.keyval == self._Gdk.KEY_Escape:
            self.model.cancel_address_edit()
            self._render_navigation_and_address()
            return True
        return False

    def _on_tab_button_press(self, event, tab_id: str, widget=None) -> bool:
        if event.button == 2:
            self._close_tab(tab_id)
            return True
        if event.button == 3 and widget is not None:
            self._show_tab_context_menu(widget, tab_id, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_tab_pill_drop(
        self,
        drag_context,
        selection_data,
        info: int,
        dest_tab_id: str,
        dest_tab_uri: str,
    ) -> None:
        if info == 1:
            self._handle_uri_drop(drag_context, selection_data, dest_tab_uri)
            return
        raw = selection_data.get_text()
        if raw is None:
            return
        src_tab_id = raw.strip()
        if src_tab_id and self.controller.reorder_tab_by_id(src_tab_id, dest_tab_id):
            self._render_tabs()

    def _on_place_middle_click(self, event, uri: str) -> bool:
        if event.button == 2:
            self._new_tab(Location.from_uri(uri), activate=False)
            return True
        return False

    def _on_item_button_press(self, event, item: FileItem, widget=None, container=None) -> bool:
        Gdk = self._Gdk
        tab = self.model.active_tab
        if event.button == 1 and event.type == Gdk.EventType._2BUTTON_PRESS:
            if item.is_dir:
                self._navigate_to(Location.from_uri(item.uri))
            else:
                self._open_or_choose_app(item)
            return True
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS and container is not None:
            ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
            shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
            is_icons = tab is not None and tab.view_mode == ViewMode.ICONS
            if not is_icons and widget is not None and self._is_list_row_blank_area(container, widget, event):
                coords = widget.translate_coordinates(self._dir_listbox, int(event.x), int(event.y))
                pt = (float(coords[0]), float(coords[1])) if coords is not None else (event.x, event.y)
                self._begin_list_rubber_band(pt, preserve_selection=(ctrl or shift))
                return True
            idx = container.get_index()
            if shift and self._selection_anchor_index is not None:
                lo, hi = sorted((self._selection_anchor_index, idx))
                if is_icons:
                    if not ctrl:
                        self._icons_flowbox.unselect_all()
                    for c in self._icons_flowbox.get_children():
                        if lo <= c.get_index() <= hi:
                            self._icons_flowbox.select_child(c)
                else:
                    if not ctrl:
                        self._dir_listbox.unselect_all()
                    for r in self._dir_listbox.get_children():
                        if lo <= r.get_index() <= hi:
                            self._dir_listbox.select_row(r)
                return True
            if ctrl:
                self._selection_anchor_index = idx
                if is_icons:
                    if container.is_selected():
                        self._icons_flowbox.unselect_child(container)
                    else:
                        self._icons_flowbox.select_child(container)
                else:
                    if container.is_selected():
                        self._dir_listbox.unselect_row(container)
                    else:
                        self._dir_listbox.select_row(container)
                return True
            self._selection_anchor_index = idx
            if not container.is_selected():
                if is_icons:
                    self._icons_flowbox.unselect_all()
                    self._icons_flowbox.select_child(container)
                else:
                    self._dir_listbox.unselect_all()
                    self._dir_listbox.select_row(container)
                self._pending_single_select = None
            else:
                # Keep multi-selection intact on press so the user can drag all selected items;
                # collapse to single item on release if no drag happened.
                self._pending_single_select = (container, is_icons)
            return False
        if event.button == 2 and item.is_dir:
            self._new_tab(Location.from_uri(item.uri), activate=False)
            return True
        if event.button == 3 and widget is not None:
            if tab is not None and item.uri not in tab.selection and container is not None:
                if tab.view_mode == ViewMode.ICONS:
                    self._icons_flowbox.unselect_all()
                    self._icons_flowbox.select_child(container)
                else:
                    self._dir_listbox.unselect_all()
                    self._dir_listbox.select_row(container)
            self._show_context_menu(widget, item, pointer_pos=(event.x, event.y))
            return True
        return False

    def _is_list_row_blank_area(self, row, event_widget, event) -> bool:
        """Return True if a List-view click landed on blank row padding or non-name columns."""
        name_lbl = getattr(row, "_kali_name_lbl", None)
        if name_lbl is None:
            return False
        try:
            coords = name_lbl.translate_coordinates(event_widget, 0, 0)
            if coords is None:
                return False
            lbl_x, _lbl_y = coords
            layout = name_lbl.get_layout()
            text_w = layout.get_pixel_size()[0] if layout is not None else name_lbl.get_allocated_width()
            # Include a small cushion for emblem icons beside the filename.
            hit_end = lbl_x + text_w + 28
            return float(event.x) > float(hit_end)
        except Exception:
            return False

    def _begin_list_rubber_band(self, pt: tuple[float, float], *, preserve_selection: bool) -> None:
        if preserve_selection:
            self._list_rubber_base = set(self._dir_listbox.get_selected_rows())
        else:
            self._list_rubber_base = set()
            self._dir_listbox.unselect_all()
            self._selection_anchor_index = None
        self._list_rubber_start = pt
        self._list_rubber_current = pt
        self._dir_listbox.queue_draw()

    def _update_list_rubber_selection(self) -> None:
        if self._list_rubber_start is None or self._list_rubber_current is None:
            return
        x1, y1 = self._list_rubber_start
        x2, y2 = self._list_rubber_current
        ry1, ry2 = min(y1, y2), max(y1, y2)
        if abs(x2 - x1) < 6 and (ry2 - ry1) < 6:
            return
        for row in self._dir_listbox.get_children():
            alloc = row.get_allocation()
            in_box = alloc.y < ry2 and (alloc.y + alloc.height) > ry1
            if in_box or row in self._list_rubber_base:
                self._dir_listbox.select_row(row)
            else:
                self._dir_listbox.unselect_row(row)

    def _update_icons_rubber_selection(self) -> None:
        if self._rubber_band_start is None or self._rubber_band_current is None:
            return
        x1, y1 = self._rubber_band_start
        x2, y2 = self._rubber_band_current
        rx1, rx2 = min(x1, x2), max(x1, x2)
        ry1, ry2 = min(y1, y2), max(y1, y2)
        if (rx2 - rx1) < 6 and (ry2 - ry1) < 6:
            return
        fb_alloc = self._icons_flowbox.get_allocation()
        for child in self._icons_flowbox.get_children():
            alloc = child.get_allocation()
            cx = alloc.x + fb_alloc.x
            cy = alloc.y + fb_alloc.y
            intersects = (
                cx < rx2
                and (cx + alloc.width) > rx1
                and cy < ry2
                and (cy + alloc.height) > ry1
            )
            if intersects or child in self._icons_rubber_base:
                self._icons_flowbox.select_child(child)
            else:
                self._icons_flowbox.unselect_child(child)

    def _start_rubber_autoscroll(self, mode: str) -> None:
        self._rubber_scroll_mode = mode
        if self._rubber_scroll_timer_id is None:
            self._rubber_scroll_timer_id = self._GLib.timeout_add(
                30, self._tick_rubber_autoscroll
            )

    def _stop_rubber_autoscroll(self) -> None:
        self._rubber_scroll_mode = None
        if self._rubber_scroll_timer_id is not None:
            try:
                self._GLib.source_remove(self._rubber_scroll_timer_id)
            except Exception:
                pass
            self._rubber_scroll_timer_id = None

    def _tick_rubber_autoscroll(self) -> bool:
        mode = self._rubber_scroll_mode
        if mode == "list":
            if self._list_rubber_start is None or self._list_rubber_current is None:
                self._rubber_scroll_timer_id = None
                self._rubber_scroll_mode = None
                return False
            scroll = self._dir_scroll
            cur_x, cur_y = self._list_rubber_current
        elif mode == "icons":
            if self._rubber_band_start is None or self._rubber_band_current is None:
                self._rubber_scroll_timer_id = None
                self._rubber_scroll_mode = None
                return False
            scroll = self._icons_scroll
            cur_x, cur_y = self._rubber_band_current
        else:
            self._rubber_scroll_timer_id = None
            return False

        vadj = scroll.get_vadjustment()
        if vadj is None:
            self._rubber_scroll_timer_id = None
            self._rubber_scroll_mode = None
            return False

        margin = 28.0
        val = vadj.get_value()
        page = vadj.get_page_size()
        upper = max(val, vadj.get_upper() - page)
        view_y = cur_y - val
        step = 0.0
        if view_y < margin and val > 0:
            ratio = min(1.0, (margin - view_y) / margin)
            step = -max(4.0, 18.0 * ratio)
        elif view_y > (page - margin) and val < upper:
            ratio = min(1.0, (view_y - (page - margin)) / margin)
            step = max(4.0, 18.0 * ratio)

        if step == 0.0:
            self._rubber_scroll_timer_id = None
            self._rubber_scroll_mode = None
            return False

        new_val = max(0.0, min(upper, val + step))
        delta = new_val - val
        if delta == 0.0:
            self._rubber_scroll_timer_id = None
            self._rubber_scroll_mode = None
            return False
        vadj.set_value(new_val)
        if mode == "list":
            self._list_rubber_current = (cur_x, cur_y + delta)
            self._dir_listbox.queue_draw()
            self._update_list_rubber_selection()
        else:
            self._rubber_band_current = (cur_x, cur_y + delta)
            self._icons_canvas.queue_draw()
            self._update_icons_rubber_selection()
        return True

    def _maybe_autoscroll_rubber(self, mode: str, cur_y: float) -> None:
        scroll = self._dir_scroll if mode == "list" else self._icons_scroll
        vadj = scroll.get_vadjustment()
        if vadj is None:
            return
        margin = 28.0
        val = vadj.get_value()
        page = vadj.get_page_size()
        view_y = cur_y - val
        if view_y < margin or view_y > (page - margin):
            self._start_rubber_autoscroll(mode)
        else:
            self._stop_rubber_autoscroll()

    def _on_list_bg_button_press(self, listbox, event) -> bool:
        row = listbox.get_row_at_y(int(event.y))
        if row is not None:
            return False
        Gdk = self._Gdk
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if event.button == 1:
            self._begin_list_rubber_band((event.x, event.y), preserve_selection=(ctrl or shift))
            return True
        if not ctrl and not shift:
            listbox.unselect_all()
            self._selection_anchor_index = None
        if event.button == 3:
            self._show_context_menu(listbox, None, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_list_motion(self, listbox, event) -> bool:
        if self._list_rubber_start is None:
            return False
        if not (event.state & self._Gdk.ModifierType.BUTTON1_MASK):
            self._list_rubber_start = None
            self._list_rubber_current = None
            self._list_rubber_base = set()
            self._stop_rubber_autoscroll()
            listbox.queue_draw()
            return False
        self._list_rubber_current = (event.x, event.y)
        listbox.queue_draw()
        self._update_list_rubber_selection()
        self._maybe_autoscroll_rubber("list", float(event.y))
        return True

    def _on_list_release(self, listbox, _event) -> bool:
        self._stop_rubber_autoscroll()
        if self._list_rubber_start is not None:
            self._list_rubber_start = None
            self._list_rubber_current = None
            self._list_rubber_base = set()
            listbox.queue_draw()
        if self._pending_single_select is not None:
            container, is_icons = self._pending_single_select
            self._pending_single_select = None
            if not is_icons:
                self._dir_listbox.unselect_all()
                self._dir_listbox.select_row(container)
        return False

    def _on_list_rubber_draw(self, area, cr) -> bool:
        return self._draw_rubber_rect(area, cr, self._list_rubber_start, self._list_rubber_current)

    def _on_icons_canvas_button_press(self, canvas, event) -> bool:
        # Ignore clicks that originated on an icon tile inside _icons_flowbox.
        coords = canvas.translate_coordinates(self._icons_flowbox, int(event.x), int(event.y))
        if coords is not None:
            fx, fy = coords
            if self._icons_flowbox.get_child_at_pos(int(fx), int(fy)) is not None:
                return False
        Gdk = self._Gdk
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if ctrl or shift:
            self._icons_rubber_base = set(self._icons_flowbox.get_selected_children())
        else:
            self._icons_rubber_base = set()
            self._icons_flowbox.unselect_all()
            self._selection_anchor_index = None
        if event.button == 1:
            self._rubber_band_start = (event.x, event.y)
            self._rubber_band_current = (event.x, event.y)
            self._icons_canvas.queue_draw()
            return True
        if event.button == 3:
            self._show_context_menu(canvas, None, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_icons_bg_button_press(self, flowbox, event) -> bool:
        child = flowbox.get_child_at_pos(int(event.x), int(event.y))
        if child is not None:
            self._rubber_band_start = None
            self._rubber_band_current = None
            return False
        Gdk = self._Gdk
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if ctrl or shift:
            self._icons_rubber_base = set(flowbox.get_selected_children())
        else:
            self._icons_rubber_base = set()
            flowbox.unselect_all()
            self._selection_anchor_index = None
        if event.button == 1:
            coords = flowbox.translate_coordinates(self._icons_canvas, int(event.x), int(event.y))
            pt = (float(coords[0]), float(coords[1])) if coords is not None else (event.x, event.y)
            self._rubber_band_start = pt
            self._rubber_band_current = pt
            self._icons_canvas.queue_draw()
            return True
        if event.button == 3:
            self._show_context_menu(flowbox, None, pointer_pos=(event.x, event.y))
            return True
        return False

    def _on_icons_motion(self, widget, event) -> bool:
        if self._rubber_band_start is None:
            return False
        if not (event.state & self._Gdk.ModifierType.BUTTON1_MASK):
            self._rubber_band_start = None
            self._rubber_band_current = None
            self._icons_rubber_base = set()
            self._stop_rubber_autoscroll()
            self._icons_canvas.queue_draw()
            return False
        if widget is not self._icons_canvas:
            coords = widget.translate_coordinates(self._icons_canvas, int(event.x), int(event.y))
            cur = (float(coords[0]), float(coords[1])) if coords is not None else (event.x, event.y)
        else:
            cur = (event.x, event.y)
        self._rubber_band_current = cur
        self._icons_canvas.queue_draw()
        self._update_icons_rubber_selection()
        self._maybe_autoscroll_rubber("icons", float(cur[1]))
        return True

    def _on_icons_release(self, _widget, _event) -> bool:
        self._stop_rubber_autoscroll()
        if self._rubber_band_start is not None:
            self._rubber_band_start = None
            self._rubber_band_current = None
            self._icons_rubber_base = set()
            self._icons_canvas.queue_draw()
        if self._pending_single_select is not None:
            container, is_icons = self._pending_single_select
            self._pending_single_select = None
            if is_icons:
                self._icons_flowbox.unselect_all()
                self._icons_flowbox.select_child(container)
        return False

    def _on_rubber_band_draw(self, area, cr) -> bool:
        return self._draw_rubber_rect(area, cr, self._rubber_band_start, self._rubber_band_current)

    def _draw_rubber_rect(self, area, cr, start, current) -> bool:
        if start is None or current is None:
            return False
        x1, y1 = start
        x2, y2 = current
        rx, ry = min(x1, x2), min(y1, y2)
        rw, rh = abs(x2 - x1), abs(y2 - y1)
        if rw < 6 and rh < 6:
            return False
        ok, rgba = area.get_style_context().lookup_color("theme_selected_bg_color")
        if ok:
            r, g, b = rgba.red, rgba.green, rgba.blue
        else:
            r, g, b = 0.24, 0.56, 0.96
        cr.set_source_rgba(r, g, b, 0.20)
        cr.rectangle(rx, ry, rw, rh)
        cr.fill_preserve()
        cr.set_source_rgba(r, g, b, 0.80)
        cr.set_line_width(1.25)
        cr.stroke()
        return False

    def _on_icons_scroll_event(self, _widget, event) -> bool:
        if not (event.state & self._Gdk.ModifierType.CONTROL_MASK):
            return False
        if event.direction == self._Gdk.ScrollDirection.UP or event.delta_y < 0:
            self.controller.zoom_icons(1)
            return True
        if event.direction == self._Gdk.ScrollDirection.DOWN or event.delta_y > 0:
            self.controller.zoom_icons(-1)
            return True
        return False

    def _on_icon_child_activated(self, _flowbox, child) -> None:
        item: FileItem | None = getattr(child, "_kali_item", None)
        if item is None:
            return
        if item.is_dir:
            self._navigate_to(Location.from_uri(item.uri))
        else:
            self._open_or_choose_app(item)

    def _on_icon_selection_changed(self, flowbox) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        selected_children = [
            child for child in flowbox.get_selected_children() if hasattr(child, "_kali_item")
        ]
        if len(selected_children) == 1 and self._rubber_band_start is None:
            self._selection_anchor_index = selected_children[0].get_index()
        tab.set_selection([child._kali_item.uri for child in selected_children])
        self._render_action_bar()
        self._render_details_pane()
        self._render_status()

    def _on_dir_row_activated(self, _listbox, row) -> None:
        item: FileItem | None = getattr(row, "_kali_item", None)
        if item is None:
            return
        if item.is_dir:
            self._navigate_to(Location.from_uri(item.uri))
        else:
            self._open_or_choose_app(item)

    def _on_dir_selection_changed(self, listbox) -> None:
        tab = self.model.active_tab
        if tab is None:
            return
        selected_rows = [
            row for row in listbox.get_selected_rows() if hasattr(row, "_kali_item")
        ]
        if len(selected_rows) == 1 and self._list_rubber_start is None:
            self._selection_anchor_index = selected_rows[0].get_index()
        tab.set_selection([row._kali_item.uri for row in selected_rows])
        self._render_action_bar()
        self._render_details_pane()
        self._render_status()

    def _on_key_press(self, _window, event) -> bool:
        Gdk = self._Gdk
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        key = event.keyval
        focus = self.window.get_focus() if self.window is not None else None
        if getattr(focus, "_kali_rename", False):
            return False
        in_text_input = (
            self.model.address_bar.mode == AddressBarMode.ENTRY
            or self._search_entry.has_focus()
        )

        if ctrl and key in (Gdk.KEY_t, Gdk.KEY_T):
            self._new_tab()
            return True
        if ctrl and key in (Gdk.KEY_w, Gdk.KEY_W):
            self._close_tab()
            return True
        if ctrl and key in (Gdk.KEY_l, Gdk.KEY_L):
            self._begin_address_edit()
            return True
        if ctrl and key in (Gdk.KEY_f, Gdk.KEY_F):
            if self._search_entry.get_sensitive():
                self._search_entry.grab_focus()
                self._search_entry.select_region(0, -1)
            return True
        if ctrl and key in (Gdk.KEY_h, Gdk.KEY_H):
            self.controller.toggle_hidden()
            return True
        if not in_text_input:
            if ctrl and (key in (Gdk.KEY_y, Gdk.KEY_Y) or (shift and key in (Gdk.KEY_z, Gdk.KEY_Z))):
                self.controller.redo_last_async()
                return True
            if ctrl and not shift and key in (Gdk.KEY_z, Gdk.KEY_Z):
                self.controller.undo_last_async()
                return True
            if ctrl and shift and key in (Gdk.KEY_n, Gdk.KEY_N):
                self._prompt_new_folder()
                return True
            if key == Gdk.KEY_F2:
                self._prompt_rename()
                return True
            if ctrl and key in (Gdk.KEY_x, Gdk.KEY_X):
                self.controller.cut_selected()
                return True
            if ctrl and key in (Gdk.KEY_c, Gdk.KEY_C):
                self.controller.copy_selected()
                return True
            if ctrl and key in (Gdk.KEY_v, Gdk.KEY_V):
                self._start_paste()
                return True
            if shift and key == Gdk.KEY_Delete:
                self._confirm_permanent_delete()
                return True
            if key == Gdk.KEY_Delete:
                self.controller.trash_selected_async()
                return True
            if key == Gdk.KEY_F4:
                self.controller.open_terminal_here()
                return True
            if key == Gdk.KEY_BackSpace:
                self._go_up()
                return True
            if ctrl and Gdk.KEY_1 <= key <= Gdk.KEY_9:
                self.controller.activate_tab_number(key - Gdk.KEY_0)
                return True
            if not ctrl and not alt:
                ch = chr(Gdk.keyval_to_unicode(key)) if Gdk.keyval_to_unicode(key) else ""
                if ch and ch.isprintable() and (not ch.isspace() or (ch == " " and bool(self._type_ahead_buf))):
                    self._handle_type_ahead(ch)
                    return True
            if ctrl and key in (Gdk.KEY_a, Gdk.KEY_A):
                if self.model.active_tab and self.model.active_tab.view_mode == ViewMode.ICONS:
                    self._icons_flowbox.select_all()
                else:
                    self._dir_listbox.select_all()
                return True
            if alt and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                tab = self.model.active_tab
                selected = tab.selected_items() if tab else []
                if len(selected) == 1:
                    self._show_properties_dialog(selected[0])
                else:
                    self.controller.toggle_preview_pane()
                return True
            if not ctrl and not alt and not shift and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                if self._activate_selected_items():
                    return True
            if alt and key in (Gdk.KEY_p, Gdk.KEY_P):
                self.controller.toggle_preview_pane()
                return True
            if key == Gdk.KEY_Menu or (shift and key == Gdk.KEY_F10):
                tab = self.model.active_tab
                selected = tab.selected_items() if tab else []
                self._show_context_menu(self._content_stack, selected[0] if selected else None)
                return True
        if key == Gdk.KEY_F5:
            self.controller.refresh_active_tab()
            return True
        if ctrl and key == Gdk.KEY_Tab:
            self.controller.next_tab()
            return True
        if ctrl and (key == Gdk.KEY_ISO_Left_Tab or (shift and key == Gdk.KEY_Tab)):
            self.controller.previous_tab()
            return True
        if alt and key == Gdk.KEY_Left:
            self._go_back()
            return True
        if alt and key == Gdk.KEY_Right:
            self._go_forward()
            return True
        if alt and key == Gdk.KEY_Up:
            self._go_up()
            return True
        if key == Gdk.KEY_Escape and self.model.address_bar.mode == AddressBarMode.ENTRY:
            self.model.cancel_address_edit()
            self._render_navigation_and_address()
            return True
        return False

    def _handle_type_ahead(self, ch: str) -> None:
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return
        prev_buf = self._type_ahead_buf
        self._type_ahead_buf += ch
        if self._type_ahead_timer_id is not None:
            try:
                self._GLib.source_remove(self._type_ahead_timer_id)
            except Exception:
                pass
        self._type_ahead_timer_id = self._GLib.timeout_add(1000, self._clear_type_ahead)

        visible = tab.visible_items()
        current_idx: int | None = None
        if tab.selection:
            first_sel = tab.selection[0]
            for i, it in enumerate(visible):
                if it.uri == first_sel:
                    current_idx = i
                    break

        idx = find_type_ahead_index(visible, self._type_ahead_buf)
        # If the user presses the same letter repeatedly (e.g. 'a', 'a') and no item
        # starts with 'aa', cycle through all items starting with 'a' from current position.
        if (
            idx is None
            and prev_buf
            and set(self._type_ahead_buf.lower()) == {ch.lower()}
        ):
            self._type_ahead_buf = ch
            idx = find_type_ahead_index(visible, ch, start_index=current_idx, cycle=True)
        if idx is None:
            return
        self._selection_anchor_index = idx
        if tab.view_mode == ViewMode.ICONS:
            children = self._icons_flowbox.get_children()
            if idx < len(children):
                self._icons_flowbox.unselect_all()
                self._icons_flowbox.select_child(children[idx])
                self._scroll_widget_into_view(self._icons_scroll, children[idx])
                children[idx].grab_focus()
        else:
            row = self._dir_listbox.get_row_at_index(idx)
            if row is not None:
                self._dir_listbox.unselect_all()
                self._dir_listbox.select_row(row)
                self._scroll_widget_into_view(self._dir_scroll, row)
                row.grab_focus()

    def _clear_type_ahead(self) -> bool:
        self._type_ahead_timer_id = None
        self._type_ahead_buf = ""
        return False
