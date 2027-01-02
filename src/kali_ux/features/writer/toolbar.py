"""Two-tier icon-driven Command Bar and live-synced Formatting Bar for Kali UX Writer."""

from __future__ import annotations

from kali_ux.features.writer.formatting import FONT_SIZES_PT, ActiveFormatState
from kali_ux.features.writer.integration import discover_advanced_editor
from kali_ux.features.writer.model import BlockType, TextAlignment


def _set_accessible(widget, name: str, description: str = "") -> None:
    try:
        acc = widget.get_accessible()
        if acc is not None:
            acc.set_name(name)
            if description:
                acc.set_description(description)
    except Exception:
        pass


def _make_icon_button(
    Gtk,
    icon_name: str,
    tooltip: str,
    *,
    label: str | None = None,
    toggle: bool = False,
    primary: bool = False,
):
    btn = Gtk.ToggleButton() if toggle else Gtk.Button()
    btn.set_relief(Gtk.ReliefStyle.NONE)
    ctx = btn.get_style_context()
    ctx.add_class("kali-writer-primary-btn" if primary else "kali-writer-tool-btn")
    if primary:
        ctx.add_class("suggested-action")
    btn.set_tooltip_text(tooltip)
    _set_accessible(btn, label or tooltip, tooltip)

    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
    img = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.SMALL_TOOLBAR)
    box.pack_start(img, False, False, 0)
    if label:
        box.pack_start(Gtk.Label(label=label), False, False, 0)
    btn.add(box)
    return btn


def _make_popover_row(Gtk, icon_name: str, label: str, accel: str = "", on_click=None):
    btn = Gtk.Button()
    btn.set_relief(Gtk.ReliefStyle.NONE)
    btn.get_style_context().add_class("kali-writer-tool-btn")
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    row.pack_start(
        Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0
    )
    row.pack_start(Gtk.Label(label=label, xalign=0.0), True, True, 0)
    if accel:
        acc = Gtk.Label(label=accel, xalign=1.0)
        acc.set_opacity(0.6)
        row.pack_end(acc, False, False, 0)
    btn.add(row)
    if on_click is not None:
        btn.connect("clicked", lambda _w: on_click())
    return btn


class WriterToolbar:
    """Owns the top Command Bar and live-synced Formatting Bar."""

    def __init__(self, app) -> None:
        self.app = app
        self.Gtk = app.Gtk
        self._syncing = False

        self.command_bar = self._build_command_bar()
        self.format_bar = self._build_format_bar()

    def _build_command_bar(self):
        Gtk = self.Gtk
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.get_style_context().add_class("kali-writer-commandbar")

        # Left group: Start, New, Open, Save
        home_btn = _make_icon_button(Gtk, "go-home-symbolic", "Start Screen")
        home_btn.connect("clicked", lambda _w: self.app._show_start_view())

        new_btn = _make_icon_button(Gtk, "document-new-symbolic", "New Document (Ctrl+N)")
        new_btn.connect("clicked", lambda _w: self.app.action_new())

        open_btn = _make_icon_button(Gtk, "document-open-symbolic", "Open Document (Ctrl+O)")
        open_btn.connect("clicked", lambda _w: self.app.action_open())

        self.save_btn = _make_icon_button(
            Gtk, "document-save-symbolic", "Save Document (Ctrl+S)", label="Save"
        )
        self.save_btn.connect("clicked", lambda _w: self.app.action_save())

        for w in (home_btn, new_btn, open_btn, self.save_btn):
            bar.pack_start(w, False, False, 0)

        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        # Undo / Redo group
        undo_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        undo_box.get_style_context().add_class("linked")
        self.undo_btn = _make_icon_button(Gtk, "edit-undo-symbolic", "Undo (Ctrl+Z)")
        self.undo_btn.connect("clicked", lambda _w: self.app.action_undo())
        self.redo_btn = _make_icon_button(Gtk, "edit-redo-symbolic", "Redo (Ctrl+Y)")
        self.redo_btn.connect("clicked", lambda _w: self.app.action_redo())
        undo_box.pack_start(self.undo_btn, False, False, 0)
        undo_box.pack_start(self.redo_btn, False, False, 0)
        bar.pack_start(undo_box, False, False, 0)

        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        # Insert popover button
        insert_btn = Gtk.MenuButton()
        insert_btn.set_relief(Gtk.ReliefStyle.NONE)
        insert_btn.get_style_context().add_class("kali-writer-tool-btn")
        insert_btn.set_tooltip_text("Insert tables, images, links, or page breaks")
        ins_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        ins_box.pack_start(
            Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.SMALL_TOOLBAR),
            False,
            False,
            0,
        )
        ins_box.pack_start(Gtk.Label(label="Insert"), False, False, 0)
        ins_box.pack_start(
            Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU),
            False,
            False,
            0,
        )
        insert_btn.add(ins_box)
        insert_btn.set_popover(self._build_insert_popover(insert_btn))
        bar.pack_start(insert_btn, False, False, 0)

        # Right-aligned tools: Find, Inspector toggle, Overflow menu
        more_btn = Gtk.MenuButton()
        more_btn.set_relief(Gtk.ReliefStyle.NONE)
        more_btn.get_style_context().add_class("kali-writer-tool-btn")
        more_btn.set_tooltip_text("More actions (Export PDF, Print, LibreOffice, Recovery)")
        _set_accessible(more_btn, "More actions", "Open overflow document menu")
        more_btn.add(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.SMALL_TOOLBAR))
        more_btn.set_popover(self._build_overflow_popover(more_btn))
        bar.pack_end(more_btn, False, False, 0)

        self.inspector_btn = _make_icon_button(
            Gtk,
            "sidebar-show-right-symbolic",
            "Toggle Document & Layout Panel",
            label="Panel",
            toggle=True,
        )
        self.inspector_btn.connect(
            "toggled",
            lambda b: self.app.set_inspector_visible(b.get_active()) if not self._syncing else None,
        )
        bar.pack_end(self.inspector_btn, False, False, 0)

        self.find_btn = _make_icon_button(
            Gtk, "edit-find-symbolic", "Find in Document (Ctrl+F)", toggle=True
        )
        self.find_btn.connect(
            "toggled",
            lambda b: (
                self.app.action_show_find() if b.get_active() else self.app.action_hide_find()
            )
            if not self._syncing
            else None,
        )
        bar.pack_end(self.find_btn, False, False, 0)

        return bar

    def _build_insert_popover(self, relative_to):
        Gtk = self.Gtk
        pop = Gtk.Popover.new(relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(210, -1)

        for icon, label, accel, cb in (
            ("insert-object-symbolic", "Table…", "", self.app.action_insert_table),
            ("insert-image-symbolic", "Image…", "", self.app.action_insert_image),
            ("insert-link-symbolic", "Hyperlink…", "Ctrl+K", self.app.action_insert_link),
            (
                "insert-text-symbolic",
                "Page Break",
                "Ctrl+Enter",
                self.app.action_insert_page_break,
            ),
        ):
            box.pack_start(
                _make_popover_row(
                    Gtk, icon, label, accel, on_click=lambda fn=cb, p=pop: (p.popdown(), fn())
                ),
                False,
                False,
                0,
            )
        box.show_all()
        pop.add(box)
        return pop

    def _build_overflow_popover(self, relative_to):
        Gtk = self.Gtk
        pop = Gtk.Popover.new(relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(255, -1)

        adv = discover_advanced_editor()
        adv_label = (
            f"Open in {adv.display_name}" if adv is not None else "Open in LibreOffice (Optional)"
        )

        rows = [
            ("document-save-as-symbolic", "Save As…", "Ctrl+Shift+S", self.app.action_save_as),
            (
                "application-pdf-symbolic",
                "Export as PDF…",
                "Ctrl+Shift+E",
                self.app.action_export_pdf,
            ),
            ("document-print-preview-symbolic", "Print Preview…", "", self.app.action_print_preview),
            ("document-print-symbolic", "Print…", "Ctrl+P", self.app.action_print),
            None,
            ("tools-check-spelling-symbolic", "Review & Spell Check", "F7", self.app.action_open_review_panel),
            ("document-properties-symbolic", "Layout & Properties", "", self.app.action_open_layout_panel),
            ("document-revert-symbolic", "Recovery Manager", "", self.app._show_recovery_view),
            ("x-office-document-symbolic", adv_label, "", self.app.action_open_in_advanced_editor),
            None,
            ("window-close-symbolic", "Close Document", "Ctrl+W", self.app.action_close),
            ("application-exit-symbolic", "Quit Writer", "Ctrl+Q", self.app.action_quit),
        ]
        for entry in rows:
            if entry is None:
                box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
            else:
                icon, label, accel, cb = entry
                box.pack_start(
                    _make_popover_row(
                        Gtk, icon, label, accel, on_click=lambda fn=cb, p=pop: (p.popdown(), fn())
                    ),
                    False,
                    False,
                    0,
                )
        box.show_all()
        pop.add(box)
        return pop

    def _build_format_bar(self):
        Gtk = self.Gtk
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.get_style_context().add_class("kali-writer-formatbar")

        # Block Style combo
        self.style_combo = Gtk.ComboBoxText()
        self._style_map = {
            "paragraph": BlockType.PARAGRAPH,
            "heading_1": BlockType.HEADING_1,
            "heading_2": BlockType.HEADING_2,
            "heading_3": BlockType.HEADING_3,
        }
        for key, label in (
            ("paragraph", "Normal"),
            ("heading_1", "Heading 1"),
            ("heading_2", "Heading 2"),
            ("heading_3", "Heading 3"),
        ):
            self.style_combo.append(key, label)
        self.style_combo.set_active_id("paragraph")
        self.style_combo.set_tooltip_text("Paragraph style")
        _set_accessible(self.style_combo, "Paragraph style", "Select heading or normal paragraph")
        self.style_combo.connect("changed", self._on_style_combo_changed)
        bar.pack_start(self.style_combo, False, False, 0)

        # Font Size combo
        self.size_combo = Gtk.ComboBoxText()
        for pt in FONT_SIZES_PT:
            self.size_combo.append(str(pt), f"{pt} pt")
        self.size_combo.set_active_id("12")
        self.size_combo.set_tooltip_text("Font size")
        _set_accessible(self.size_combo, "Font size", "Select font size in points")
        self.size_combo.connect("changed", self._on_size_combo_changed)
        bar.pack_start(self.size_combo, False, False, 0)

        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)

        # Bold / Italic / Underline linked toggle buttons
        biu_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        biu_box.get_style_context().add_class("linked")
        self.bold_btn = _make_icon_button(
            Gtk, "format-text-bold-symbolic", "Bold (Ctrl+B)", toggle=True
        )
        self.italic_btn = _make_icon_button(
            Gtk, "format-text-italic-symbolic", "Italic (Ctrl+I)", toggle=True
        )
        self.underline_btn = _make_icon_button(
            Gtk, "format-text-underline-symbolic", "Underline (Ctrl+U)", toggle=True
        )
        self.bold_btn.connect(
            "toggled", lambda _b: self.app.toggle_tag("bold") if not self._syncing else None
        )
        self.italic_btn.connect(
            "toggled", lambda _b: self.app.toggle_tag("italic") if not self._syncing else None
        )
        self.underline_btn.connect(
            "toggled", lambda _b: self.app.toggle_tag("underline") if not self._syncing else None
        )
        for w in (self.bold_btn, self.italic_btn, self.underline_btn):
            biu_box.pack_start(w, False, False, 0)
        bar.pack_start(biu_box, False, False, 0)

        self.color_btn = Gtk.ColorButton()
        self.color_btn.set_tooltip_text("Text color")
        _set_accessible(self.color_btn, "Text color", "Pick text foreground color")
        self.color_btn.connect("color-set", self.app._on_color_selected)
        bar.pack_start(self.color_btn, False, False, 0)

        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)

        # Alignment linked toggle buttons
        align_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        align_box.get_style_context().add_class("linked")
        self.align_buttons: dict[TextAlignment, object] = {}
        for align, icon, tip in (
            (TextAlignment.LEFT, "format-justify-left-symbolic", "Align Left"),
            (TextAlignment.CENTER, "format-justify-center-symbolic", "Align Center"),
            (TextAlignment.RIGHT, "format-justify-right-symbolic", "Align Right"),
            (TextAlignment.JUSTIFY, "format-justify-fill-symbolic", "Justify"),
        ):
            btn = _make_icon_button(Gtk, icon, tip, toggle=True)
            btn.connect(
                "toggled",
                lambda b, a=align: self.app.action_align(a)
                if (not self._syncing and b.get_active())
                else None,
            )
            self.align_buttons[align] = btn
            align_box.pack_start(btn, False, False, 0)
        bar.pack_start(align_box, False, False, 0)

        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)

        # Lists & Indent linked group
        list_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        list_box.get_style_context().add_class("linked")
        self.bullet_btn = _make_icon_button(
            Gtk, "view-list-bullet-symbolic", "Bullet List", toggle=True
        )
        self.numbered_btn = _make_icon_button(
            Gtk, "view-list-ordered-symbolic", "Numbered List", toggle=True
        )
        self.bullet_btn.connect(
            "toggled",
            lambda b: self.app.action_block_style(
                BlockType.BULLET_LIST if b.get_active() else BlockType.PARAGRAPH
            )
            if not self._syncing
            else None,
        )
        self.numbered_btn.connect(
            "toggled",
            lambda b: self.app.action_block_style(
                BlockType.NUMBERED_LIST if b.get_active() else BlockType.PARAGRAPH
            )
            if not self._syncing
            else None,
        )
        dec_indent = _make_icon_button(Gtk, "format-indent-less-symbolic", "Decrease Indent")
        inc_indent = _make_icon_button(Gtk, "format-indent-more-symbolic", "Increase Indent")
        dec_indent.connect("clicked", lambda _w: self.app.action_indent(-1))
        inc_indent.connect("clicked", lambda _w: self.app.action_indent(1))

        for w in (self.bullet_btn, self.numbered_btn, dec_indent, inc_indent):
            list_box.pack_start(w, False, False, 0)
        bar.pack_start(list_box, False, False, 0)

        return bar

    def _on_style_combo_changed(self, combo) -> None:
        if self._syncing:
            return
        active_id = combo.get_active_id()
        if active_id in self._style_map:
            self.app.action_block_style(self._style_map[active_id])

    def _on_size_combo_changed(self, combo) -> None:
        if self._syncing:
            return
        active_id = combo.get_active_id()
        if active_id and active_id.isdigit():
            self.app.action_font_size(int(active_id))

    def sync_active_state(
        self,
        state: ActiveFormatState,
        *,
        can_undo: bool = True,
        can_redo: bool = True,
    ) -> None:
        """Update toolbar toggle states and dropdowns to reflect cursor formatting."""
        self._syncing = True
        try:
            self.bold_btn.set_active(state.bold)
            self.italic_btn.set_active(state.italic)
            self.underline_btn.set_active(state.underline)

            style_id = (
                state.block_type.value
                if state.block_type.value in self._style_map
                else "paragraph"
            )
            self.style_combo.set_active_id(style_id)

            size_id = str(state.font_size)
            if state.font_size in FONT_SIZES_PT:
                self.size_combo.set_active_id(size_id)

            for align, btn in self.align_buttons.items():
                btn.set_active(align == state.alignment)

            self.bullet_btn.set_active(state.block_type == BlockType.BULLET_LIST)
            self.numbered_btn.set_active(state.block_type == BlockType.NUMBERED_LIST)

            self.undo_btn.set_sensitive(can_undo)
            self.redo_btn.set_sensitive(can_redo)
        finally:
            self._syncing = False
