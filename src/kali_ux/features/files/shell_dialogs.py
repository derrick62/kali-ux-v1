"""Dialogs and user prompts mixin for Kali UX Files window shell."""

from __future__ import annotations

import hashlib
import os
import stat
import threading
from pathlib import Path

from kali_ux.features.files.archives import COMPRESS_FORMATS
from kali_ux.features.files.gio_backend import (
    describe_mime_type,
    get_default_app_for_mime,
    list_all_desktop_apps,
    list_apps_for_mime,
)
from kali_ux.features.files.model import (
    HOME_URI,
    FileItem,
    Location,
    ViewMode,
    rename_stem_selection_end,
)
from kali_ux.features.files.operations import (
    ConflictPolicy,
    OperationResult,
    OperationStatus,
)
from kali_ux.features.files.session import format_modified_ts, format_size


class FilesDialogsMixin:
    """Handles properties, Open With, compress/extract, rename/create, delete, and conflict dialogs."""

    def _prompt_compress(self) -> None:
        tab = self.model.active_tab
        if tab is None or not tab.selection:
            return
        selected = tab.selected_items()
        default_stem = selected[0].name if len(selected) == 1 else tab.title
        if len(selected) == 1 and not selected[0].is_dir:
            default_stem = Path(selected[0].name).stem or selected[0].name

        Gtk = self._Gtk
        dialog = Gtk.Dialog(
            title="Compress",
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Create Archive", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_border_width(14)
        area.set_spacing(10)

        area.pack_start(Gtk.Label(label="Archive name:", xalign=0.0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_text(default_stem)
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)

        area.pack_start(Gtk.Label(label="Format:", xalign=0.0), False, False, 0)
        combo = Gtk.ComboBoxText()
        for fmt in COMPRESS_FORMATS:
            combo.append(fmt, f".{fmt}")
        combo.set_active(0)
        area.pack_start(combo, False, False, 0)

        dialog.show_all()
        resp = dialog.run()
        stem = entry.get_text().strip()
        fmt = combo.get_active_id() or "zip"
        dialog.destroy()
        if resp != Gtk.ResponseType.OK or not stem:
            return
        archive_name = stem if stem.endswith(f".{fmt}") else f"{stem}.{fmt}"
        self.controller.compress_selected_async(archive_name, fmt=fmt)

    def _prompt_extract_to(self, archive_uri: str) -> None:
        Gtk = self._Gtk
        dialog = Gtk.FileChooserDialog(
            title="Extract Archive To…",
            transient_for=self.window,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Extract Here", Gtk.ResponseType.OK)
        tab = self.model.active_tab
        if tab is not None and tab.location.posix_path:
            dialog.set_current_folder(tab.location.posix_path)
        resp = dialog.run()
        chosen = dialog.get_uri() if resp == Gtk.ResponseType.OK else None
        dialog.destroy()
        if chosen:
            self.controller.extract_archive_async(archive_uri, dest_dir_uri=chosen)

    def _show_properties_dialog(self, item: FileItem) -> None:
        Gtk, GLib = self._Gtk, self._GLib
        details = self.controller.metadata_provider.get_details(item.uri)
        loc = Location.from_uri(item.uri)
        local_path = loc.posix_path

        dialog = Gtk.Dialog(
            title=f"{item.name} — Properties",
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(430, 360)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        notebook = Gtk.Notebook()
        dialog.get_content_area().pack_start(notebook, True, True, 0)

        # Tab 1: General
        gen_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gen_box.set_border_width(14)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        top.pack_start(self._make_item_icon_widget(item, pixel_size=48), False, False, 0)
        title_lbl = Gtk.Label(label=item.name, xalign=0.0)
        title_lbl.get_style_context().add_class("kali-ux-title")
        title_lbl.set_line_wrap(True)
        top.pack_start(title_lbl, True, True, 0)
        gen_box.pack_start(top, False, False, 4)

        rows = [
            ("Type", describe_mime_type(item.mime_type, is_dir=item.is_dir)),
            ("Location", str(Path(local_path).parent) if local_path else item.uri),
            ("Size", format_size(item.size, is_dir=item.is_dir)),
            ("Modified", format_modified_ts(item.modified_ts)),
        ]
        if details is not None and details.owner:
            rows.append(("Owner", details.owner))
        if details is not None and details.symlink_target:
            rows.append(("Symlink Target", details.symlink_target))
        for k, v in rows:
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            kl = Gtk.Label(label=f"{k}:", xalign=0.0)
            kl.set_width_chars(14)
            kl.get_style_context().add_class("kali-ux-muted")
            vl = Gtk.Label(label=v, xalign=0.0)
            vl.set_selectable(True)
            vl.set_line_wrap(True)
            r.pack_start(kl, False, False, 0)
            r.pack_start(vl, True, True, 0)
            gen_box.pack_start(r, False, False, 0)

        if not item.is_dir:
            def_app = get_default_app_for_mime(item.mime_type)
            ow_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ow_k = Gtk.Label(label="Opens with:", xalign=0.0)
            ow_k.set_width_chars(14)
            ow_k.get_style_context().add_class("kali-ux-muted")
            ow_v = Gtk.Label(
                label=def_app.display_name if def_app is not None else "No default app",
                xalign=0.0,
            )
            ow_btn = Gtk.Button(label="Change…")

            def _change_default(*_args) -> None:
                chosen = self._show_open_with_dialog(item, set_default_only=True)
                if chosen is not None:
                    ow_v.set_text(chosen)

            ow_btn.connect("clicked", _change_default)
            ow_row.pack_start(ow_k, False, False, 0)
            ow_row.pack_start(ow_v, True, True, 0)
            ow_row.pack_end(ow_btn, False, False, 0)
            gen_box.pack_start(ow_row, False, False, 4)

        notebook.append_page(gen_box, Gtk.Label(label="General"))

        # Tab 2: Permissions (with chmod +x toggle for Kali workflows)
        perm_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        perm_box.set_border_width(14)
        perm_status = Gtk.Label(label="", xalign=0.0)
        perm_status.get_style_context().add_class("kali-ux-muted")
        if local_path and os.path.exists(local_path):
            st = os.stat(local_path)
            mode = stat.S_IMODE(st.st_mode)
            mode_lbl = Gtk.Label(label=f"Mode: {stat.filemode(st.st_mode)} ({oct(mode)})", xalign=0.0)
            perm_box.pack_start(mode_lbl, False, False, 0)

            def _toggle_bit(bit: int, active: bool) -> None:
                try:
                    cur = stat.S_IMODE(os.stat(local_path).st_mode)
                    new_mode = (cur | bit) if active else (cur & ~bit)
                    os.chmod(local_path, new_mode)
                    mode_lbl.set_text(
                        f"Mode: {stat.filemode(os.stat(local_path).st_mode)} ({oct(new_mode)})"
                    )
                    perm_status.set_text("Permissions updated.")
                except OSError as exc:
                    perm_status.set_text(f"Cannot change permissions: {exc}")

            for label, bit in (
                ("Owner can write", stat.S_IWUSR),
                ("Group can read", stat.S_IRGRP),
                ("Others can read", stat.S_IROTH),
            ):
                chk = Gtk.CheckButton(label=label)
                chk.set_active(bool(mode & bit))
                chk.connect("toggled", lambda w, b=bit: _toggle_bit(b, bool(w.get_active())))
                perm_box.pack_start(chk, False, False, 0)

            if not item.is_dir:
                exec_chk = Gtk.CheckButton(label="Allow this file to run as a program (chmod +x)")
                exec_chk.set_active(bool(mode & stat.S_IXUSR))
                exec_chk.connect(
                    "toggled",
                    lambda w: _toggle_bit(stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH, bool(w.get_active())),
                )
                perm_box.pack_start(exec_chk, False, False, 4)
        else:
            perm_box.pack_start(
                Gtk.Label(label="Permissions cannot be edited for this location.", xalign=0.0),
                False,
                False,
                0,
            )
        perm_box.pack_start(perm_status, False, False, 0)
        notebook.append_page(perm_box, Gtk.Label(label="Permissions"))

        # Tab 3: Checksums (async SHA-256 / MD5 for files)
        if not item.is_dir and local_path and os.path.isfile(local_path):
            hash_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            hash_box.set_border_width(14)
            sha_lbl = Gtk.Label(label="SHA-256: (click Compute)", xalign=0.0)
            sha_lbl.set_selectable(True)
            sha_lbl.set_line_wrap(True)
            md5_lbl = Gtk.Label(label="MD5: (click Compute)", xalign=0.0)
            md5_lbl.set_selectable(True)
            md5_lbl.set_line_wrap(True)
            compute_btn = Gtk.Button(label="Compute SHA-256 & MD5")

            def _compute(*_args) -> None:
                compute_btn.set_sensitive(False)
                sha_lbl.set_text("SHA-256: Computing…")
                md5_lbl.set_text("MD5: Computing…")

                def _worker() -> None:
                    h_sha = hashlib.sha256()
                    h_md5 = hashlib.md5(usedforsecurity=False)
                    try:
                        with open(local_path, "rb") as fh:
                            while True:
                                chunk = fh.read(65536)
                                if not chunk:
                                    break
                                h_sha.update(chunk)
                                h_md5.update(chunk)
                        sha_hex = h_sha.hexdigest()
                        md5_hex = h_md5.hexdigest()
                    except OSError as exc:
                        sha_hex = f"Error: {exc}"
                        md5_hex = ""

                    def _apply() -> bool:
                        sha_lbl.set_text(f"SHA-256: {sha_hex}")
                        md5_lbl.set_text(f"MD5: {md5_hex}")
                        compute_btn.set_sensitive(True)
                        return False

                    GLib.idle_add(_apply)

                threading.Thread(target=_worker, daemon=True).start()

            compute_btn.connect("clicked", _compute)
            hash_box.pack_start(compute_btn, False, False, 0)
            hash_box.pack_start(sha_lbl, False, False, 0)
            hash_box.pack_start(md5_lbl, False, False, 0)
            notebook.append_page(hash_box, Gtk.Label(label="Checksums"))

        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _show_open_with_dialog(
        self,
        item: FileItem,
        *,
        set_default_only: bool = False,
        uris: Sequence[str] | None = None,
    ) -> str | None:
        """Show a searchable dialog to choose an app and optionally set it as default."""
        Gtk = self._Gtk
        type_desc = describe_mime_type(item.mime_type, is_dir=item.is_dir)
        recommended = list_apps_for_mime(item.mime_type, limit=12)
        rec_ids = {a.desktop_id for a in recommended}
        others = [a for a in list_all_desktop_apps() if a.desktop_id not in rec_ids]
        all_apps = recommended + others
        current_default = get_default_app_for_mime(item.mime_type)

        dialog = Gtk.Dialog(
            title=f"Choose Application — {item.name}",
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(420, 460)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        action_label = "Set as Default" if set_default_only else "Open"
        ok_btn = dialog.add_button(action_label, Gtk.ResponseType.OK)
        ok_btn.set_sensitive(False)
        dialog.set_default_response(Gtk.ResponseType.OK)

        area = dialog.get_content_area()
        area.set_border_width(14)
        area.set_spacing(10)

        hdr = Gtk.Label(
            label=f"Select an application for {type_desc} ({item.mime_type}):",
            xalign=0.0,
        )
        hdr.set_line_wrap(True)
        area.pack_start(hdr, False, False, 0)

        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search installed applications (e.g. VLC, MPV, Code)…")
        area.pack_start(search, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(260)
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.get_style_context().add_class("files-listbox")
        scroll.add(listbox)
        area.pack_start(scroll, True, True, 0)

        always_chk = Gtk.CheckButton(
            label=f"Always use this application to open {type_desc} files"
        )
        always_chk.set_active(set_default_only or current_default is None)
        if set_default_only:
            always_chk.set_sensitive(False)
        area.pack_start(always_chk, False, False, 0)

        def _populate(query: str = "") -> None:
            for child in listbox.get_children():
                listbox.remove(child)
            q = query.strip().lower()
            for app in all_apps:
                if q and q not in app.display_name.lower() and q not in app.desktop_id.lower():
                    continue
                row = Gtk.ListBoxRow()
                row._kali_app = app
                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                hbox.set_border_width(6)
                if app.gicon is not None:
                    img = Gtk.Image.new_from_gicon(app.gicon, Gtk.IconSize.LARGE_TOOLBAR)
                else:
                    img = Gtk.Image.new_from_icon_name(
                        "application-x-executable", Gtk.IconSize.LARGE_TOOLBAR
                    )
                img.set_pixel_size(24)
                hbox.pack_start(img, False, False, 0)
                lbl_text = (
                    f"{app.display_name} (Current Default)"
                    if current_default and app.desktop_id == current_default.desktop_id
                    else app.display_name
                )
                hbox.pack_start(Gtk.Label(label=lbl_text, xalign=0.0), True, True, 0)
                row.add(hbox)
                listbox.add(row)
            listbox.show_all()

        def _on_sel_changed(*_args) -> None:
            ok_btn.set_sensitive(listbox.get_selected_row() is not None)

        listbox.connect("selected-rows-changed", _on_sel_changed)
        listbox.connect("row-activated", lambda *_: dialog.response(Gtk.ResponseType.OK))
        search.connect("search-changed", lambda e: _populate(e.get_text()))
        _populate()

        dialog.show_all()
        resp = dialog.run()
        selected_row = listbox.get_selected_row()
        chosen_app = getattr(selected_row, "_kali_app", None) if selected_row is not None else None
        make_default = bool(always_chk.get_active())
        dialog.destroy()

        if resp != Gtk.ResponseType.OK or chosen_app is None:
            return None

        if make_default:
            self.controller.set_default_app(item.mime_type, chosen_app.desktop_id)
        if not set_default_only:
            target_uris = list(uris) if uris else [item.uri]
            self.controller.open_files_with(target_uris, chosen_app.desktop_id)
        return chosen_app.display_name

    def _open_or_choose_app(self, item: FileItem) -> None:
        res = self.controller.open_file(item.uri)
        if not res.ok:
            self._show_open_with_dialog(item)

    def _activate_selected_items(self) -> bool:
        """Open all selected items (like Thunar on Enter): batch files by default app, open multiple folders in tabs."""
        tab = self.model.active_tab
        if tab is None or tab.location.uri == HOME_URI:
            return False
        selected = tab.selected_items()
        if not selected:
            return False
        if len(selected) == 1:
            only = selected[0]
            if only.is_dir:
                self._navigate_to(Location.from_uri(only.uri))
            else:
                self._open_or_choose_app(only)
            return True

        dirs = [it for it in selected if it.is_dir]
        files = [it for it in selected if not it.is_dir]
        if files:
            results = self.controller.open_files(files)
            if results and all(not r.ok for r in results):
                self._show_open_with_dialog(files[0], uris=[f.uri for f in files])
        for folder in dirs:
            self._new_tab(Location.from_uri(folder.uri), activate=False)
        return True

    def _prompt_new_folder(self) -> None:
        if not self.controller.action_availability().can_create_folder:
            return
        name = self._prompt_text_dialog("New Folder", "Folder name:", "")
        if name is None:
            return

        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                self.controller.transient_error = result.error_message
                self._render_navigation_and_address()

        self.controller.create_folder_async(name, on_done=_on_done)

    def _prompt_new_file(self) -> None:
        if not self.controller.action_availability().can_create_folder:
            return
        name = self._prompt_text_dialog("New Empty File", "File name:", "untitled.txt", select_end=8)
        if name is None:
            return

        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                self.controller.transient_error = result.error_message
                self._render_navigation_and_address()

        self.controller.create_file_async(name, on_done=_on_done)

    def _prompt_rename(self) -> None:
        tab = self.model.active_tab
        if tab is None or not self.controller.action_availability().can_rename:
            return
        selected = tab.selected_items()
        if len(selected) != 1:
            return
        item = selected[0]
        # Deferred so a closing context menu cannot steal focus from the editor.
        self._GLib.idle_add(lambda: (self._begin_inline_rename(item), False)[1])

    def _begin_inline_rename(self, item) -> None:
        Gtk = self._Gtk
        tab = self.model.active_tab
        if tab is None:
            return
        icons = tab.view_mode == ViewMode.ICONS
        view = self._icons_flowbox if icons else self._dir_listbox
        target = next(
            (c for c in view.get_children()
             if getattr(c, "_kali_item", None) is not None and c._kali_item.uri == item.uri),
            None,
        )
        if target is None:
            return
        entry = Gtk.Entry()
        entry._kali_rename = True
        entry.set_text(item.name)
        state = {"done": False, "menu": False}
        popover = None

        def _finish(commit: bool) -> None:
            if state["done"]:
                return
            state["done"] = True
            new_name = entry.get_text()
            if popover is not None:
                popover.destroy()
            else:
                entry.destroy()
                target._kali_name_lbl.show()
            target.grab_focus()
            if (commit and new_name.strip() and new_name != item.name
                    and list(tab.selection) == [item.uri]):
                self._commit_rename(new_name)

        def _on_key(_w, event) -> bool:
            if event.keyval == self._Gdk.KEY_Escape:
                _finish(False)
                return True
            return False

        def _on_focus_out(*_a) -> bool:
            if not state["menu"]:
                _finish(False)
            return False

        def _on_menu(_w, menu) -> None:
            state["menu"] = True
            menu.connect("deactivate", lambda *_: state.update(menu=False))

        entry.connect("activate", lambda *_: _finish(True))
        entry.connect("key-press-event", _on_key)
        entry.connect("populate-popup", _on_menu)
        entry.connect("destroy", lambda *_: state.update(done=True))
        if icons:
            popover = Gtk.Popover.new(target)
            popover.set_position(Gtk.PositionType.BOTTOM)
            popover.set_border_width(6)
            popover.add(entry)
            popover.connect("closed", lambda *_: _finish(False))
            popover.show_all()
        else:
            target._kali_name_lbl.hide()
            target._kali_name_box.pack_start(entry, True, True, 0)
            target._kali_name_box.reorder_child(entry, 0)
            entry.show()
        entry.grab_focus()
        entry.select_region(0, rename_stem_selection_end(item.name, is_dir=item.is_dir))
        if not icons:
            entry.connect("focus-out-event", _on_focus_out)

    def _commit_rename(self, new_name: str) -> None:
        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                self.controller.transient_error = result.error_message
                self._render_navigation_and_address()

        self.controller.rename_selected_async(new_name, on_done=_on_done)

    def _prompt_text_dialog(
        self,
        title: str,
        prompt: str,
        initial: str,
        *,
        select_end: int | None = None,
    ) -> str | None:
        Gtk = self._Gtk
        dialog = Gtk.Dialog(
            title=title,
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("OK", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_border_width(12)
        area.set_spacing(8)
        area.pack_start(Gtk.Label(label=prompt, xalign=0.0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_text(initial)
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)
        dialog.show_all()
        entry.grab_focus()
        if select_end is not None:
            entry.select_region(0, select_end)
        response = dialog.run()
        value = entry.get_text() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        return value

    def _confirm_permanent_delete(self) -> None:
        tab = self.model.active_tab
        if tab is None or not self.controller.action_availability().can_permanent_delete:
            return
        count = len(tab.selection)
        Gtk = self._Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=f"Permanently delete {count} {'item' if count == 1 else 'items'}?",
        )
        dialog.format_secondary_text("This cannot be undone and will bypass the Trash.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Delete Permanently", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.OK:
            self.controller.delete_permanently_selected_async()

    def _confirm_empty_trash(self) -> None:
        if not self.controller.action_availability().can_empty_trash:
            return
        Gtk = self._Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text="Empty Trash?",
        )
        dialog.format_secondary_text("All items in Trash will be permanently deleted.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Empty Trash", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.OK:
            self.controller.empty_trash_async()

    def _start_paste(self, conflict: ConflictPolicy = ConflictPolicy.ASK) -> None:
        def _on_done(result: OperationResult) -> None:
            if result.status == OperationStatus.CONFLICT:
                choice = self._prompt_conflict_dialog(len(result.conflict_uris))
                if choice is not None:
                    self._start_paste(conflict=choice)

        self.controller.paste_async(conflict=conflict, on_done=_on_done)

    def _prompt_conflict_dialog(self, conflict_count: int) -> ConflictPolicy | None:
        Gtk = self._Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="File name conflict",
        )
        noun = "item" if conflict_count == 1 else "items"
        dialog.format_secondary_text(
            f"{conflict_count} {noun} already exist in this folder. How would you like to proceed?"
        )
        dialog.add_button("Cancel", 0)
        dialog.add_button("Skip", 1)
        dialog.add_button("Keep Both", 2)
        dialog.add_button("Replace", 3)
        dialog.set_default_response(2)
        response = dialog.run()
        dialog.destroy()
        return {
            1: ConflictPolicy.SKIP,
            2: ConflictPolicy.KEEP_BOTH,
            3: ConflictPolicy.REPLACE,
        }.get(response)
