"""Contextual right-side Inspector panel (Layout, Document, Review) for Kali UX Writer."""

from __future__ import annotations

from kali_ux.features.writer.model import PAPER_SIZES_PT


class WriterInspectorPanel:
    """Collapsible right-side Gtk.Revealer for Layout, Document properties, and Spell Check."""

    def __init__(self, app) -> None:
        self.app = app
        self.Gtk = app.Gtk
        self._syncing = False

        self.revealer = self.Gtk.Revealer()
        self.revealer.set_transition_type(self.Gtk.RevealerTransitionType.SLIDE_LEFT)
        self.revealer.set_transition_duration(app.tokens.effective_transition_ms)
        self.revealer.set_reveal_child(False)

        outer = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_size_request(290, -1)
        outer.get_style_context().add_class("kali-writer-inspector")

        # Top header with tab switcher + close button
        top_row = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=4)
        self.stack = self.Gtk.Stack()
        switcher = self.Gtk.StackSwitcher()
        switcher.set_stack(self.stack)
        close_btn = self.Gtk.Button()
        close_btn.set_relief(self.Gtk.ReliefStyle.NONE)
        close_btn.get_style_context().add_class("kali-writer-tool-btn")
        close_btn.set_tooltip_text("Close panel")
        close_btn.add(
            self.Gtk.Image.new_from_icon_name("window-close-symbolic", self.Gtk.IconSize.MENU)
        )
        close_btn.connect("clicked", lambda _w: self.app.set_inspector_visible(False))
        top_row.pack_start(switcher, True, True, 0)
        top_row.pack_end(close_btn, False, False, 0)
        outer.pack_start(top_row, False, False, 0)

        self.stack.add_titled(self._build_layout_tab(), "layout", "Layout")
        self.stack.add_titled(self._build_document_tab(), "document", "Document")
        self.stack.add_titled(self._build_review_tab(), "review", "Review")

        scroller = self.Gtk.ScrolledWindow()
        scroller.set_policy(self.Gtk.PolicyType.NEVER, self.Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.stack)
        outer.pack_start(scroller, True, True, 0)

        self.revealer.add(outer)

    def _heading(self, text: str):
        lbl = self.Gtk.Label(label=text, xalign=0.0)
        lbl.get_style_context().add_class("kali-writer-inspector-heading")
        return lbl

    def _build_layout_tab(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        box.pack_start(self._heading("PAGE SETUP"), False, False, 0)
        self.paper_combo = Gtk.ComboBoxText()
        for name in PAPER_SIZES_PT:
            self.paper_combo.append(name, name)
        self.paper_combo.connect("changed", lambda _w: self._apply_layout())

        self.orient_combo = Gtk.ComboBoxText()
        self.orient_combo.append("portrait", "Portrait")
        self.orient_combo.append("landscape", "Landscape")
        self.orient_combo.connect("changed", lambda _w: self._apply_layout())

        self.margin_spin = Gtk.SpinButton.new_with_range(18, 144, 4)
        self.margin_spin.connect("value-changed", lambda _w: self._apply_layout())

        for lbl, widget in (
            ("Paper size", self.paper_combo),
            ("Orientation", self.orient_combo),
            ("Margins (pt)", self.margin_spin),
        ):
            box.pack_start(Gtk.Label(label=lbl, xalign=0.0), False, False, 0)
            box.pack_start(widget, False, False, 0)

        box.pack_start(self._heading("HEADERS & FOOTERS"), False, False, 0)
        self.header_entry = Gtk.Entry()
        self.header_entry.set_placeholder_text("Optional page header…")
        self.header_entry.connect("changed", lambda _w: self._apply_layout())

        self.footer_entry = Gtk.Entry()
        self.footer_entry.set_placeholder_text("Optional page footer…")
        self.footer_entry.connect("changed", lambda _w: self._apply_layout())

        self.page_num_check = Gtk.CheckButton(label="Show page numbers in footer")
        self.page_num_check.connect("toggled", lambda _w: self._apply_layout())

        box.pack_start(Gtk.Label(label="Header text", xalign=0.0), False, False, 0)
        box.pack_start(self.header_entry, False, False, 0)
        box.pack_start(Gtk.Label(label="Footer text", xalign=0.0), False, False, 0)
        box.pack_start(self.footer_entry, False, False, 0)
        box.pack_start(self.page_num_check, False, False, 4)
        return box

    def _build_document_tab(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        box.pack_start(self._heading("DOCUMENT STATS"), False, False, 0)
        stats_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        stats_card.get_style_context().add_class("kali-writer-stat-card")
        self.stats_label = Gtk.Label(xalign=0.0)
        self.stats_label.set_line_wrap(True)
        stats_card.pack_start(self.stats_label, False, False, 0)
        box.pack_start(stats_card, False, False, 0)

        box.pack_start(self._heading("PROPERTIES"), False, False, 0)
        self.title_entry = Gtk.Entry()
        self.author_entry = Gtk.Entry()
        self.subject_entry = Gtk.Entry()
        self.lang_entry = Gtk.Entry()

        for lbl, entry in (
            ("Title", self.title_entry),
            ("Author", self.author_entry),
            ("Subject", self.subject_entry),
            ("Language", self.lang_entry),
        ):
            entry.connect("changed", lambda _w: self._apply_metadata())
            box.pack_start(Gtk.Label(label=lbl, xalign=0.0), False, False, 0)
            box.pack_start(entry, False, False, 0)
        return box

    def _build_review_tab(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        box.pack_start(self._heading("SPELL CHECK"), False, False, 0)
        self.spell_status_label = Gtk.Label(xalign=0.0)
        self.spell_status_label.set_line_wrap(True)
        box.pack_start(self.spell_status_label, False, False, 0)

        check_btn = Gtk.Button(label="Run Spell Check")
        check_btn.get_style_context().add_class("suggested-action")
        check_btn.connect("clicked", lambda _w: self.run_spell_check())
        box.pack_start(check_btn, False, False, 0)

        self.spell_results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(self.spell_results_box, True, True, 0)
        return box

    def show_tab(self, tab_name: str) -> None:
        self.sync_from_document()
        self.stack.set_visible_child_name(tab_name)
        self.app.set_inspector_visible(True)
        if tab_name == "review":
            self.run_spell_check()

    def sync_from_document(self) -> None:
        """Populate Inspector controls from the active WriterDocument."""
        self._syncing = True
        try:
            doc = self.app.controller.document
            ps = doc.page_setup
            meta = doc.metadata

            self.paper_combo.set_active_id(ps.paper_size)
            self.orient_combo.set_active_id(ps.orientation)
            self.margin_spin.set_value(ps.margin_left_pt)
            self.header_entry.set_text(ps.header_text)
            self.footer_entry.set_text(ps.footer_text)
            self.page_num_check.set_active(ps.show_page_numbers)

            self.title_entry.set_text(meta.title)
            self.author_entry.set_text(meta.author)
            self.subject_entry.set_text(meta.subject)
            self.lang_entry.set_text(meta.language)

            words = doc.word_count()
            chars = doc.character_count()
            est_pages = max(1, (words // 300) + 1)
            fmt = (
                self.app.controller.current_path.suffix.upper().lstrip(".")
                if self.app.controller.current_path
                else "Unsaved"
            )
            self.stats_label.set_text(
                f"Words: {words}\nCharacters: {chars}\nEstimated pages: {est_pages}\nFormat: {fmt}"
            )

            st = self.app.spellcheck.status()
            self.spell_status_label.set_text(st.message)
        finally:
            self._syncing = False

    def _apply_layout(self) -> None:
        if self._syncing:
            return
        ps = self.app.controller.document.page_setup
        ps.paper_size = self.paper_combo.get_active_id() or "A4"
        ps.orientation = self.orient_combo.get_active_id() or "portrait"
        m = float(self.margin_spin.get_value())
        ps.margin_top_pt = ps.margin_bottom_pt = ps.margin_left_pt = ps.margin_right_pt = m
        ps.header_text = self.header_entry.get_text().strip()
        ps.footer_text = self.footer_entry.get_text().strip()
        ps.show_page_numbers = self.page_num_check.get_active()
        self.app._on_inspector_changed()

    def _apply_metadata(self) -> None:
        if self._syncing:
            return
        meta = self.app.controller.document.metadata
        meta.title = self.title_entry.get_text().strip() or "Untitled Document"
        meta.author = self.author_entry.get_text().strip()
        meta.subject = self.subject_entry.get_text().strip()
        meta.language = self.lang_entry.get_text().strip() or "en-US"
        self.app.spellcheck.set_language(meta.language)
        self.app._on_inspector_changed()

    def run_spell_check(self) -> None:
        Gtk = self.Gtk
        for child in list(self.spell_results_box.get_children()):
            self.spell_results_box.remove(child)

        st = self.app.spellcheck.status()
        self.spell_status_label.set_text(st.message)
        if not st.available:
            self.spell_results_box.show_all()
            return

        doc = self.app._flush_pending_edits()
        issues = self.app.spellcheck.check_text(doc.plain_text())
        if not issues:
            ok_lbl = Gtk.Label(label="No spelling issues found.", xalign=0.0)
            ok_lbl.set_opacity(0.75)
            self.spell_results_box.pack_start(ok_lbl, False, False, 4)
        else:
            for iss in issues[:20]:
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                card.get_style_context().add_class("kali-writer-stat-card")
                word_lbl = Gtk.Label(xalign=0.0)
                word_lbl.set_markup(f"<b>{iss.word}</b>  <span alpha='65%'>(line {iss.line + 1})</span>")
                sug = ", ".join(iss.suggestions) if iss.suggestions else "No suggestions"
                sug_lbl = Gtk.Label(label=sug, xalign=0.0)
                sug_lbl.set_line_wrap(True)
                sug_lbl.set_opacity(0.8)
                card.pack_start(word_lbl, False, False, 0)
                card.pack_start(sug_lbl, False, False, 0)
                self.spell_results_box.pack_start(card, False, False, 0)
        self.spell_results_box.show_all()
