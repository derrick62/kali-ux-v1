"""Redesigned GTK3 application window for Kali UX Writer.

Calm, modern writing workspace with Word familiarity:
- Two-tier icon-driven Command Bar + live-synced Formatting Bar
- Elevated centered page canvas with live margins, header/footer preview, and zoom
- Collapsible right-side Inspector (Layout, Document, Review/Spell Check)
- Redesigned Start Screen & Recovery view
- Intentional Status Bar with page/word count, language, save badge, and zoom control
"""

from __future__ import annotations

import json
from pathlib import Path

from kali_ux.core.paths import CONFIG_HOME
from kali_ux.design.tokens import DesignTokens
from kali_ux.features.writer.adapters import AdapterError, AdapterWarning, FormatRegistry
from kali_ux.features.writer.canvas_webkit import (
    WebKitDocumentCanvas,
    is_webkit2_available,
)
from kali_ux.features.writer.export_print import (
    export_document_to_pdf,
    run_print_dialog,
    run_print_preview,
)
from kali_ux.features.writer.formatting import (
    adjust_indent,
    apply_alignment,
    apply_block_style,
    apply_font_size,
    apply_text_color,
    configure_writer_tags,
    extract_rich_document_from_buffer,
    find_matches,
    insert_hyperlink,
    insert_page_break,
    insert_table,
    inspect_active_formatting,
    load_rich_document_into_buffer,
)
from kali_ux.features.writer.inspector import WriterInspectorPanel
from kali_ux.features.writer.integration import (
    discover_advanced_editor,
    open_in_advanced_editor,
)
from kali_ux.features.writer.model import BlockType, TextAlignment, WriterDocument
from kali_ux.features.writer.recent import RecentDocumentsStore
from kali_ux.features.writer.recovery import RecoveryManager
from kali_ux.features.writer.session import (
    ActionableError,
    WriterSessionController,
    format_actionable_error,
)
from kali_ux.features.writer.spellcheck import SpellCheckService
from kali_ux.features.writer.spike_view import check_writer_environment
from kali_ux.features.writer.start_screen import (
    build_recovery_screen,
    build_start_screen,
    rebuild_recovery_screen,
    rebuild_start_screen_data,
)
from kali_ux.features.writer.state import DocumentState
from kali_ux.features.writer.styles import (
    DEFAULT_ZOOM,
    ZOOM_STEP,
    build_writer_css,
    clamp_zoom,
)
from kali_ux.features.writer.templates import BUILT_IN_TEMPLATES
from kali_ux.features.writer.toolbar import WriterToolbar
from kali_ux.ui.window_state import clamp_geometry_to_workareas

DEBOUNCE_EDIT_MS = 600
AUTOSAVE_INTERVAL_SEC = 30
WRITER_GEOMETRY_PATH = CONFIG_HOME / "writer-window.json"

# Backward-compatible alias used by Phase 2 tests and callers.
extract_document_from_buffer_fast = extract_rich_document_from_buffer


def _load_gtk3_app():
    """Load GTK3, Gdk, GLib, Pango, and GdkPixbuf with explicit version pinning."""
    try:
        import gi
    except ImportError as exc:
        raise RuntimeError(
            "Kali UX Writer requires PyGObject and GTK3 (python3-gi, gir1.2-gtk-3.0)."
        ) from exc

    try:
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("Pango", "1.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
    except (ValueError, gi.RepositoryError) as exc:
        raise RuntimeError(
            "Kali UX Writer needs GTK3, Pango, and GdkPixbuf (gir1.2-gtk-3.0)."
        ) from exc
    return Gdk, GdkPixbuf, GLib, Gtk, Pango


class WriterWindow:
    """Redesigned Kali UX Writer GTK3 window."""

    def __init__(
        self,
        *,
        controller: WriterSessionController | None = None,
        initial_path: Path | None = None,
        show_start_screen: bool | None = None,
    ) -> None:
        Gdk, GdkPixbuf, GLib, Gtk, Pango = _load_gtk3_app()
        self.Gdk = Gdk
        self.GdkPixbuf = GdkPixbuf
        self.GLib = GLib
        self.Gtk = Gtk
        self.Pango = Pango

        self.controller = controller or WriterSessionController(
            registry=FormatRegistry(),
            recovery=RecoveryManager(),
            recent=RecentDocumentsStore(sync_gtk_recent=True),
        )
        self.spellcheck = SpellCheckService(self.controller.document.metadata.language)
        self.tokens = self._detect_tokens()
        self.zoom_percent: int = DEFAULT_ZOOM
        self._use_webkit = is_webkit2_available()
        self.webkit_canvas: WebKitDocumentCanvas | None = None
        self.text_view = None
        self.text_buffer = None
        self._page_box = None
        self._page_header_label = None
        self._page_footer_label = None

        self._css_provider = Gtk.CssProvider()
        self._suppress_change = False
        self._debounce_source_id: int | None = None
        self._autosave_source_id: int | None = None
        self._banner_timer_id: int | None = None
        self._find_matches: list[tuple[int, int]] = []
        self._find_index: int = -1

        self._apply_css()
        self._build_window()
        self._install_shortcuts()
        self._restore_geometry()
        self._render_active_document()
        self._start_autosave_timer()

        if not self._use_webkit:
            self._show_banner(
                "Enhanced rich-document canvas (gir1.2-webkit2-4.1) is not installed; "
                "using basic fallback editor. Install with: sudo apt install gir1.2-webkit2-4.1",
                self.Gtk.MessageType.WARNING,
            )

        if initial_path is not None:
            if initial_path.exists():
                outcome = self.controller.open_document(initial_path)
                if outcome.ok:
                    self._render_active_document()
                elif outcome.error is not None:
                    self._show_error(outcome.error)
            else:
                self.controller.state_machine.path = initial_path
                self._refresh_chrome()
            self._show_editor_view()
        else:
            start_mode = True if show_start_screen is None else show_start_screen
            if start_mode and not self.controller.is_dirty:
                self._show_start_view()
            else:
                self._show_editor_view()

    def _detect_tokens(self) -> DesignTokens:
        reduced = False
        try:
            settings = self.Gtk.Settings.get_default()
            if settings is not None and not settings.get_property("gtk-enable-animations"):
                reduced = True
        except Exception:
            pass
        return DesignTokens(reduced_motion=reduced)

    def _apply_css(self) -> None:
        css = build_writer_css(self.tokens, zoom_percent=self.zoom_percent)
        self._css_provider.load_from_data(css.encode("utf-8"))
        screen = self.Gdk.Screen.get_default()
        if screen is not None:
            self.Gtk.StyleContext.add_provider_for_screen(
                screen, self._css_provider, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _restore_geometry(self) -> None:
        if not WRITER_GEOMETRY_PATH.is_file():
            return
        try:
            raw = json.loads(WRITER_GEOMETRY_PATH.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            workareas: list[tuple[int, int, int, int]] = []
            display = self.Gdk.Display.get_default()
            if display is not None:
                for i in range(display.get_n_monitors()):
                    mon = display.get_monitor(i)
                    if mon is not None:
                        wa = mon.get_workarea()
                        workareas.append((wa.x, wa.y, wa.width, wa.height))
            clamped = clamp_geometry_to_workareas(raw, workareas)
            self.window.resize(int(clamped["width"]), int(clamped["height"]))
            if clamped.get("x") is not None and clamped.get("y") is not None:
                self.window.move(int(clamped["x"]), int(clamped["y"]))
            if clamped.get("maximized"):
                self.window.maximize()
        except Exception:
            pass

    def _save_geometry(self) -> None:
        try:
            w, h = self.window.get_size()
            x, y = self.window.get_position()
            state = self.window.get_window().get_state() if self.window.get_window() else 0
            maximized = bool(state & self.Gdk.WindowState.MAXIMIZED)
            payload = {
                "x": int(x),
                "y": int(y),
                "width": int(w),
                "height": int(h),
                "maximized": maximized,
            }
            WRITER_GEOMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
            WRITER_GEOMETRY_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def _set_accessible(widget, name: str, description: str = "") -> None:
        try:
            acc = widget.get_accessible()
            if acc is not None:
                acc.set_name(name)
                if description:
                    acc.set_description(description)
        except Exception:
            pass

    def _build_window(self) -> None:
        Gtk = self.Gtk
        self.window = Gtk.Window(title=self.controller.window_title())
        if hasattr(self.window, "set_wmclass"):
            self.window.set_wmclass("kali-ux-writer", "Kali UX Writer")
        self.window.set_icon_name("x-office-document")
        self.window.set_default_size(1120, 780)
        self.window.connect("delete-event", self._on_delete_event)

        self.accel_group = Gtk.AccelGroup()
        self.window.add_accel_group(self.accel_group)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.window.add(root)

        self._info_bar = Gtk.InfoBar()
        self._info_bar.set_show_close_button(True)
        self._info_bar.connect("response", lambda bar, *_: bar.hide())
        self._info_bar.set_no_show_all(True)
        self._info_label = Gtk.Label(xalign=0.0)
        self._info_label.set_line_wrap(True)
        self._info_bar.get_content_area().pack_start(self._info_label, True, True, 0)
        root.pack_start(self._info_bar, False, False, 0)

        self.stack = Gtk.Stack()
        if self.tokens.reduced_motion:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.stack.set_transition_duration(0)
        else:
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self.stack.set_transition_duration(self.tokens.effective_transition_ms)
        root.pack_start(self.stack, True, True, 0)

        self.stack.add_named(build_start_screen(self), "start")
        self.stack.add_named(build_recovery_screen(self), "recovery")
        self.stack.add_named(self._build_editor_view(), "editor")

    def _install_shortcuts(self) -> None:
        Gtk = self.Gtk
        shortcuts = (
            ("<Primary>n", self.action_new),
            ("<Primary>o", self.action_open),
            ("<Primary>s", self.action_save),
            ("<Primary><Shift>s", self.action_save_as),
            ("<Primary><Shift>e", self.action_export_pdf),
            ("<Primary>p", self.action_print),
            ("<Primary>w", self.action_close),
            ("<Primary>q", self.action_quit),
            ("<Primary>z", self.action_undo),
            ("<Primary>y", self.action_redo),
            ("<Primary><Shift>z", self.action_redo),
            ("<Primary>f", self.action_show_find),
            ("<Primary>k", self.action_insert_link),
            ("<Primary>Return", self.action_insert_page_break),
            ("<Primary>b", lambda: self.toggle_tag("bold")),
            ("<Primary>i", lambda: self.toggle_tag("italic")),
            ("<Primary>u", lambda: self.toggle_tag("underline")),
            ("<Primary>plus", lambda: self.set_zoom(self.zoom_percent + ZOOM_STEP)),
            ("<Primary>equal", lambda: self.set_zoom(self.zoom_percent + ZOOM_STEP)),
            ("<Primary>minus", lambda: self.set_zoom(self.zoom_percent - ZOOM_STEP)),
            ("<Primary>0", lambda: self.set_zoom(DEFAULT_ZOOM)),
            ("F7", self.action_open_review_panel),
        )
        for accel, cb in shortcuts:
            key, mod = Gtk.accelerator_parse(accel)
            if key:
                self.accel_group.connect(
                    key,
                    mod,
                    Gtk.AccelFlags.VISIBLE,
                    lambda _ag, _acc, _k, _m, fn=cb: (fn(), True)[1],
                )

    def _build_editor_view(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        self.toolbar = WriterToolbar(self)
        box.pack_start(self.toolbar.command_bar, False, False, 0)
        box.pack_start(self.toolbar.format_bar, False, False, 0)
        box.pack_start(self._build_find_bar(), False, False, 0)

        # Workspace body: WebKit2GTK rich canvas (primary) or GTK3 TextView fallback + Inspector
        body_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        box.pack_start(body_row, True, True, 0)

        if self._use_webkit:
            self.webkit_canvas = WebKitDocumentCanvas(
                on_changed=self._on_webkit_changed,
                on_state_changed=self._on_webkit_state_changed,
            )
            body_row.pack_start(self.webkit_canvas.widget, True, True, 0)
        else:
            self.text_view = Gtk.TextView()
            self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self.text_view.set_pixels_above_lines(2)
            self.text_view.set_pixels_below_lines(5)
            self.text_view.get_style_context().add_class("kali-writer-textview")
            self._set_accessible(
                self.text_view,
                "Document editor",
                "Main rich-text document canvas",
            )
            self.text_buffer = self.text_view.get_buffer()
            configure_writer_tags(self.text_buffer, Gtk, self.Pango)
            self.text_buffer.connect("changed", self._on_buffer_changed)
            self.text_buffer.connect("mark-set", self._on_cursor_moved)

            scroller = Gtk.ScrolledWindow()
            scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            scroller.get_style_context().add_class("kali-writer-viewport")

            outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            outer.set_margin_top(28)
            outer.set_margin_bottom(36)
            outer.set_margin_start(28)
            outer.set_margin_end(28)
            outer.set_halign(Gtk.Align.CENTER)

            self._page_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self._page_box.get_style_context().add_class("kali-writer-page")

            self._page_header_label = Gtk.Label(xalign=1.0)
            self._page_header_label.get_style_context().add_class("kali-writer-page-header")
            self._page_header_label.set_no_show_all(True)

            self._page_footer_label = Gtk.Label(xalign=0.5)
            self._page_footer_label.get_style_context().add_class("kali-writer-page-footer")
            self._page_footer_label.set_no_show_all(True)

            self._page_box.pack_start(self._page_header_label, False, False, 0)
            self._page_box.pack_start(self.text_view, True, True, 0)
            self._page_box.pack_end(self._page_footer_label, False, False, 0)

            outer.pack_start(self._page_box, False, False, 0)
            scroller.add(outer)
            body_row.pack_start(scroller, True, True, 0)

        self.inspector = WriterInspectorPanel(self)
        body_row.pack_end(self.inspector.revealer, False, False, 0)

        box.pack_start(self._build_status_bar(), False, False, 0)
        return box

    def _build_find_bar(self):
        Gtk = self.Gtk
        self.find_revealer = Gtk.Revealer()
        self.find_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.find_revealer.set_transition_duration(self.tokens.effective_transition_ms)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.get_style_context().add_class("kali-writer-findbar")

        self.find_entry = Gtk.SearchEntry()
        self.find_entry.set_placeholder_text("Find in document…")
        self.find_entry.connect("search-changed", lambda _e: self._update_find_matches())
        self.find_entry.connect("activate", lambda _e: self._step_find(1))
        self.find_entry.connect("key-press-event", self._on_find_key_press)

        self.find_status = Gtk.Label(label="")
        prev_btn = Gtk.Button()
        prev_btn.set_relief(Gtk.ReliefStyle.NONE)
        prev_btn.get_style_context().add_class("kali-writer-tool-btn")
        prev_btn.set_tooltip_text("Previous match")
        prev_btn.add(Gtk.Image.new_from_icon_name("go-up-symbolic", Gtk.IconSize.MENU))
        prev_btn.connect("clicked", lambda _w: self._step_find(-1))

        next_btn = Gtk.Button()
        next_btn.set_relief(Gtk.ReliefStyle.NONE)
        next_btn.get_style_context().add_class("kali-writer-tool-btn")
        next_btn.set_tooltip_text("Next match")
        next_btn.add(Gtk.Image.new_from_icon_name("go-down-symbolic", Gtk.IconSize.MENU))
        next_btn.connect("clicked", lambda _w: self._step_find(1))

        close_btn = Gtk.Button()
        close_btn.set_relief(Gtk.ReliefStyle.NONE)
        close_btn.get_style_context().add_class("kali-writer-tool-btn")
        close_btn.set_tooltip_text("Close Find (Esc)")
        close_btn.add(Gtk.Image.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU))
        close_btn.connect("clicked", lambda _w: self.action_hide_find())

        bar.pack_start(self.find_entry, True, True, 0)
        bar.pack_start(self.find_status, False, False, 4)
        bar.pack_start(prev_btn, False, False, 0)
        bar.pack_start(next_btn, False, False, 0)
        bar.pack_start(close_btn, False, False, 0)

        self.find_revealer.add(bar)
        return self.find_revealer

    def _build_status_bar(self):
        Gtk = self.Gtk
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.get_style_context().add_class("kali-writer-statusbar")

        self.status_pages = Gtk.Label(label="Page ~1")
        self.status_pages.get_style_context().add_class("kali-writer-status-item")
        self.status_words = Gtk.Label(label="0 words")
        self.status_words.get_style_context().add_class("kali-writer-status-item")
        self.status_lang = Gtk.Label(label="en-US")
        self.status_lang.get_style_context().add_class("kali-writer-status-item")
        self.status_save_badge = Gtk.Label(label="New")
        self.status_save_badge.get_style_context().add_class("kali-writer-doc-badge")

        for w in (self.status_pages, self.status_words, self.status_lang, self.status_save_badge):
            bar.pack_start(w, False, False, 0)

        # Right-aligned Zoom control
        zoom_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        zoom_out = Gtk.Button()
        zoom_out.set_relief(Gtk.ReliefStyle.NONE)
        zoom_out.get_style_context().add_class("kali-writer-zoom-btn")
        zoom_out.set_tooltip_text("Zoom out (Ctrl+-)")
        zoom_out.add(Gtk.Image.new_from_icon_name("zoom-out-symbolic", Gtk.IconSize.MENU))
        zoom_out.connect("clicked", lambda _w: self.set_zoom(self.zoom_percent - ZOOM_STEP))

        self.zoom_label_btn = Gtk.Button(label=f"{self.zoom_percent}%")
        self.zoom_label_btn.set_relief(Gtk.ReliefStyle.NONE)
        self.zoom_label_btn.get_style_context().add_class("kali-writer-zoom-btn")
        self.zoom_label_btn.set_tooltip_text("Reset zoom to 100% (Ctrl+0)")
        self.zoom_label_btn.connect("clicked", lambda _w: self.set_zoom(DEFAULT_ZOOM))

        zoom_in = Gtk.Button()
        zoom_in.set_relief(Gtk.ReliefStyle.NONE)
        zoom_in.get_style_context().add_class("kali-writer-zoom-btn")
        zoom_in.set_tooltip_text("Zoom in (Ctrl++)")
        zoom_in.add(Gtk.Image.new_from_icon_name("zoom-in-symbolic", Gtk.IconSize.MENU))
        zoom_in.connect("clicked", lambda _w: self.set_zoom(self.zoom_percent + ZOOM_STEP))

        zoom_box.pack_start(zoom_out, False, False, 0)
        zoom_box.pack_start(self.zoom_label_btn, False, False, 0)
        zoom_box.pack_start(zoom_in, False, False, 0)
        bar.pack_end(zoom_box, False, False, 0)

        return bar

    # ── View & Panel Navigation ───────────────────────────────────────────────

    def _show_start_view(self) -> None:
        rebuild_start_screen_data(self)
        self.stack.set_visible_child_name("start")

    def _show_recovery_view(self) -> None:
        rebuild_recovery_screen(self)
        self.stack.set_visible_child_name("recovery")

    def _show_editor_view(self) -> None:
        self.stack.set_visible_child_name("editor")
        if self.webkit_canvas is not None:
            self.webkit_canvas.grab_focus()
        elif self.text_view is not None:
            self.text_view.grab_focus()
        self._sync_toolbar_state()

    def set_inspector_visible(self, visible: bool) -> None:
        self.inspector.revealer.set_reveal_child(bool(visible))
        if visible:
            self.inspector.sync_from_document()
        self.toolbar._syncing = True
        try:
            self.toolbar.inspector_btn.set_active(bool(visible))
        finally:
            self.toolbar._syncing = False

    def action_open_layout_panel(self) -> None:
        self._show_editor_view()
        self.inspector.show_tab("layout")

    def action_open_review_panel(self) -> None:
        self._show_editor_view()
        self.inspector.show_tab("review")

    def set_zoom(self, percent: int) -> int:
        self.zoom_percent = clamp_zoom(percent)
        self._apply_css()
        self._apply_page_canvas_metrics()
        self.zoom_label_btn.set_label(f"{self.zoom_percent}%")
        return self.zoom_percent

    # ── Chrome, Canvas, and Live Active-Format Sync ───────────────────────────

    def _apply_page_canvas_metrics(self) -> None:
        ps = self.controller.document.page_setup
        if self.webkit_canvas is not None:
            self.webkit_canvas.apply_page_layout(ps, zoom_percent=self.zoom_percent)
            return
        if self._page_box is None or self.text_view is None:
            return
        w_pt, h_pt = ps.dimensions_pt()
        scale = 1.24 * (self.zoom_percent / 100.0)
        self._page_box.set_size_request(int(w_pt * scale), int(h_pt * scale))

        pad_v = max(16, int(ps.margin_top_pt * 0.72 * (self.zoom_percent / 100.0)))
        pad_h = max(20, int(ps.margin_left_pt * 0.90 * (self.zoom_percent / 100.0)))
        self._page_box.set_border_width(0)
        self.text_view.set_left_margin(pad_h)
        self.text_view.set_right_margin(pad_h)
        self.text_view.set_top_margin(pad_v)
        self.text_view.set_bottom_margin(pad_v)

        if ps.header_text:
            self._page_header_label.set_text(ps.header_text)
            self._page_header_label.set_margin_start(pad_h)
            self._page_header_label.set_margin_end(pad_h)
            self._page_header_label.set_margin_top(max(10, pad_v // 2))
            self._page_header_label.show()
        else:
            self._page_header_label.hide()

        footer_parts: list[str] = []
        if ps.footer_text:
            footer_parts.append(ps.footer_text)
        if ps.show_page_numbers:
            footer_parts.append("Page 1")
        if footer_parts:
            self._page_footer_label.set_text("   •   ".join(footer_parts))
            self._page_footer_label.set_margin_start(pad_h)
            self._page_footer_label.set_margin_end(pad_h)
            self._page_footer_label.set_margin_bottom(max(10, pad_v // 2))
            self._page_footer_label.show()
        else:
            self._page_footer_label.hide()

    def _sync_toolbar_state(self) -> None:
        if self.webkit_canvas is not None:
            self.toolbar.sync_active_state(
                self.webkit_canvas.active_state,
                can_undo=True,
                can_redo=True,
            )
            return
        if self.text_buffer is None:
            return
        active = inspect_active_formatting(self.text_buffer)
        self.toolbar.sync_active_state(
            active,
            can_undo=self.controller.history.can_undo,
            can_redo=self.controller.history.can_redo,
        )

    def _on_webkit_changed(self, _html: str, _words: int, _chars: int) -> None:
        if self._suppress_change:
            return
        doc = self._sync_buffer_to_document()
        self.controller.mark_edited(doc, record_history=False, write_recovery=True)
        self._refresh_chrome()

    def _on_webkit_state_changed(self, active_state) -> None:
        self.toolbar.sync_active_state(active_state, can_undo=True, can_redo=True)

    def _refresh_chrome(self) -> None:
        self._apply_page_canvas_metrics()
        self.window.set_title(self.controller.window_title())
        doc = self.controller.document
        words = doc.word_count()
        est_pages = max(1, (words // 300) + 1)

        self.status_pages.set_text(f"Page ~{est_pages}")
        self.status_words.set_text(f"{words} {'word' if words == 1 else 'words'}")
        self.status_lang.set_text(doc.metadata.language or "en-US")

        badge_ctx = self.status_save_badge.get_style_context()
        badge_ctx.remove_class("kali-writer-doc-badge-dirty")
        badge_ctx.remove_class("kali-writer-doc-badge-error")
        st = self.controller.state
        if st == DocumentState.FAILED:
            self.status_save_badge.set_text("Save failed")
            badge_ctx.add_class("kali-writer-doc-badge-error")
        elif self.controller.is_dirty:
            self.status_save_badge.set_text("Unsaved changes")
            badge_ctx.add_class("kali-writer-doc-badge-dirty")
        elif self.controller.current_path is not None:
            self.status_save_badge.set_text("Saved")
        else:
            self.status_save_badge.set_text("New document")

        self._sync_toolbar_state()
        if self.inspector.revealer.get_reveal_child():
            self.inspector.sync_from_document()

    def _on_cursor_moved(self, _buf, _iter, mark) -> None:
        if mark is self.text_buffer.get_insert():
            self._sync_toolbar_state()

    def _on_inspector_changed(self) -> None:
        self._record_immediate_edit()

    def _show_banner(self, message: str, msg_type=None) -> None:
        self._info_bar.set_message_type(msg_type or self.Gtk.MessageType.INFO)
        self._info_label.set_text(message)
        self._info_bar.show()
        if self._banner_timer_id is not None:
            self.GLib.source_remove(self._banner_timer_id)
        self._banner_timer_id = self.GLib.timeout_add_seconds(5, self._hide_banner)

    def _hide_banner(self) -> bool:
        self._banner_timer_id = None
        self._info_bar.hide()
        return False

    # ── Document Sync & Autosave ──────────────────────────────────────────────

    def _render_active_document(self) -> None:
        self._cancel_debounce()
        self._suppress_change = True
        if self.webkit_canvas is not None:
            self.webkit_canvas.load_document(self.controller.document)
        elif self.text_buffer is not None:
            load_rich_document_into_buffer(
                self.controller.document,
                self.text_buffer,
                self.Gtk,
                self.Pango,
                self.GdkPixbuf,
            )
        self._suppress_change = False
        self._refresh_chrome()

    def _sync_buffer_to_document(self) -> WriterDocument:
        if self.webkit_canvas is not None:
            return self.webkit_canvas.extract_document(self.controller.document)
        doc = extract_rich_document_from_buffer(
            self.text_buffer,
            title=self.controller.document.metadata.title,
        )
        doc.metadata = self.controller.document.metadata
        doc.page_setup = self.controller.document.page_setup
        return doc

    def _cancel_debounce(self) -> None:
        if self._debounce_source_id is not None:
            self.GLib.source_remove(self._debounce_source_id)
            self._debounce_source_id = None

    def _on_buffer_changed(self, _buf) -> None:
        if self._suppress_change:
            return
        if not self.controller.is_dirty:
            self.controller.state_machine.mark_dirty()
            self.window.set_title(self.controller.window_title())
        self._cancel_debounce()
        self._debounce_source_id = self.GLib.timeout_add(
            DEBOUNCE_EDIT_MS,
            self._commit_debounced_edit,
        )

    def _commit_debounced_edit(self) -> bool:
        self._debounce_source_id = None
        doc = self._sync_buffer_to_document()
        self.controller.mark_edited(doc, record_history=True, write_recovery=True)
        self._refresh_chrome()
        return False

    def _flush_pending_edits(self) -> WriterDocument:
        if self._debounce_source_id is not None:
            self._cancel_debounce()
            doc = self._sync_buffer_to_document()
            self.controller.mark_edited(doc, record_history=True, write_recovery=False)
            return doc
        return self._sync_buffer_to_document()

    def _record_immediate_edit(self) -> None:
        doc = self._sync_buffer_to_document()
        self.controller.mark_edited(doc, record_history=True, write_recovery=True)
        self._refresh_chrome()

    def _start_autosave_timer(self) -> None:
        self._stop_autosave_timer()
        self._autosave_source_id = self.GLib.timeout_add_seconds(
            AUTOSAVE_INTERVAL_SEC,
            self._on_autosave_tick,
        )

    def _stop_autosave_timer(self) -> None:
        if self._autosave_source_id is not None:
            self.GLib.source_remove(self._autosave_source_id)
            self._autosave_source_id = None

    def _on_autosave_tick(self) -> bool:
        if self.controller.is_dirty:
            self.controller.save_recovery_snapshot()
        return True

    # ── Dialogs & Safety Prompts ──────────────────────────────────────────────

    def _show_error(self, error: ActionableError) -> None:
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.ERROR,
            buttons=self.Gtk.ButtonsType.OK,
            text=error.headline,
        )
        dialog.format_secondary_text(f"{error.detail}\n\nNext step: {error.next_step}")
        dialog.run()
        dialog.destroy()

    def _confirm_lossy_warnings(self, warnings: list[AdapterWarning]) -> bool:
        if not warnings:
            return True
        bullets = "\n".join(f"• {w.message}" for w in warnings)
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.WARNING,
            buttons=self.Gtk.ButtonsType.NONE,
            text="Some formatting may not be preserved in this format",
        )
        dialog.format_secondary_text(f"{bullets}\n\nDo you want to continue saving in this format?")
        dialog.add_button("Cancel", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Save Anyway", self.Gtk.ResponseType.ACCEPT)
        response = dialog.run()
        dialog.destroy()
        return response == self.Gtk.ResponseType.ACCEPT

    def _confirm_unsaved_changes(self) -> bool:
        if not self.controller.needs_save_confirmation():
            return True
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.NONE,
            text="Save changes before closing?",
        )
        dialog.format_secondary_text(
            "Your document has unsaved edits. Save them now or discard them to continue."
        )
        dialog.add_button("Discard Changes", self.Gtk.ResponseType.REJECT)
        dialog.add_button("Cancel", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", self.Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(self.Gtk.ResponseType.ACCEPT)
        response = dialog.run()
        dialog.destroy()

        if response == self.Gtk.ResponseType.ACCEPT:
            return self.action_save()
        if response == self.Gtk.ResponseType.REJECT:
            self.controller.clear_active_recovery()
            return True
        return False

    def _build_file_filters(self, dialog) -> None:
        Gtk = self.Gtk
        supported = Gtk.FileFilter()
        supported.set_name("Supported Documents (*.docx, *.odt, *.html, *.rtf, *.md, *.txt)")
        for fmt in self.controller.registry.list_formats():
            for ext in fmt.extensions:
                supported.add_pattern(f"*{ext}")
        dialog.add_filter(supported)

        for fmt in self.controller.registry.list_formats():
            f = Gtk.FileFilter()
            patterns = ", ".join(f"*{ext}" for ext in fmt.extensions)
            f.set_name(f"{fmt.display_name} ({patterns})")
            for ext in fmt.extensions:
                f.add_pattern(f"*{ext}")
            dialog.add_filter(f)

    # ── Recovery Actions ──────────────────────────────────────────────────────

    def _recover_entry(self, recovery_id: str) -> None:
        outcome = self.controller.recover_snapshot(recovery_id)
        if outcome.ok:
            self._render_active_document()
            self._show_editor_view()
            self._show_banner("Recovered unsaved document. Save it to a permanent location.")
        elif outcome.error is not None:
            self._show_error(outcome.error)

    def _discard_entry(self, recovery_id: str) -> None:
        self.controller.discard_recovery(recovery_id)
        rebuild_recovery_screen(self)

    # ── File, Export & Print Actions ──────────────────────────────────────────

    def action_new(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self.controller.new_document()
        self._render_active_document()
        self._show_editor_view()
        return True

    def action_new_from_template(self, template_key: str) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        outcome = self.controller.new_from_template(template_key)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            return False
        self._render_active_document()
        self._show_editor_view()
        return True

    def _open_specific_path(self, path: Path) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        outcome = self.controller.open_document(path)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            return False
        self._render_active_document()
        self._show_editor_view()
        if outcome.warnings:
            self._show_banner(outcome.warnings[0].message, self.Gtk.MessageType.WARNING)
        return True

    def action_open(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Open Document",
            parent=self.window,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )
        self._build_file_filters(dialog)
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return False
        return self._open_specific_path(Path(filename))

    def action_save(self) -> bool:
        doc = self._flush_pending_edits()
        if self.controller.current_path is None:
            return self.action_save_as()
        warnings = self.controller.check_save_warnings(doc)
        if not self._confirm_lossy_warnings(warnings):
            return False
        outcome = self.controller.save_document(doc)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            self._refresh_chrome()
            return False
        self._refresh_chrome()
        if outcome.path is not None:
            self._show_banner(f"Saved '{outcome.path.name}'.")
        return True

    def action_save_as(self) -> bool:
        doc = self._flush_pending_edits()
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Save Document As",
            parent=self.window,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK
        )
        self._build_file_filters(dialog)
        suggested = (
            self.controller.current_path.name
            if self.controller.current_path is not None
            else f"{doc.metadata.title or 'Untitled Document'}.odt"
        )
        dialog.set_current_name(suggested)
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return False

        target = Path(filename)
        if not target.suffix:
            target = target.with_suffix(".odt")

        warnings = self.controller.check_save_warnings(doc, target)
        if not self._confirm_lossy_warnings(warnings):
            return False

        outcome = self.controller.save_document(doc, path=target)
        if not outcome.ok:
            if outcome.error is not None:
                self._show_error(outcome.error)
            self._refresh_chrome()
            return False
        self._refresh_chrome()
        if outcome.path is not None:
            self._show_banner(f"Saved '{outcome.path.name}'.")
        return True

    def action_export_pdf(self) -> bool:
        doc = self._flush_pending_edits()
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Export as PDF",
            parent=self.window,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK
        )
        pdf_filter = Gtk.FileFilter()
        pdf_filter.set_name("PDF Document (*.pdf)")
        pdf_filter.add_pattern("*.pdf")
        dialog.add_filter(pdf_filter)
        dialog.set_current_name(f"{doc.metadata.title or 'Untitled Document'}.pdf")
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return False
        target = Path(filename)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        try:
            export_document_to_pdf(doc, target)
            self._show_banner(f"Exported PDF to '{target.name}'.")
        except AdapterError as exc:
            self._show_error(format_actionable_error(exc, action="export", path=target))
            return False
        return True

    def action_print(self) -> bool:
        doc = self._flush_pending_edits()
        try:
            return run_print_dialog(doc, self.window)
        except AdapterError as exc:
            self._show_error(format_actionable_error(exc, action="print"))
            return False

    def action_print_preview(self) -> bool:
        doc = self._flush_pending_edits()
        try:
            return run_print_preview(doc, self.window)
        except AdapterError as exc:
            self._show_error(format_actionable_error(exc, action="preview"))
            return False

    def action_open_in_advanced_editor(self) -> bool:
        if self.controller.current_path is None or self.controller.is_dirty:
            if not self.action_save():
                return False
        if self.controller.current_path is None:
            return False
        ok, message = open_in_advanced_editor(self.controller.current_path)
        if not ok:
            self._show_banner(message, self.Gtk.MessageType.WARNING)
            return False
        self._show_banner(message)
        return True

    def action_close(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self.controller.new_document()
        self._render_active_document()
        self._show_start_view()
        return True

    def action_quit(self) -> bool:
        if not self._confirm_unsaved_changes():
            return False
        self._cancel_debounce()
        self._stop_autosave_timer()
        self._save_geometry()
        self.window.destroy()
        self.Gtk.main_quit()
        return True

    def _on_delete_event(self, _widget, _event) -> bool:
        if not self._confirm_unsaved_changes():
            return True
        self._cancel_debounce()
        self._stop_autosave_timer()
        self._save_geometry()
        self.Gtk.main_quit()
        return False

    # ── Editing, Formatting, Insert & Find Actions ────────────────────────────

    def action_undo(self) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.undo()
            return
        self._cancel_debounce()
        prev = self.controller.undo()
        if prev is not None:
            self._render_active_document()

    def action_redo(self) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.redo()
            return
        self._cancel_debounce()
        nxt = self.controller.redo()
        if nxt is not None:
            self._render_active_document()

    def toggle_tag(self, tag_name: str) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.toggle_inline(tag_name)
            return
        bounds = self.text_buffer.get_selection_bounds()
        if not bounds:
            self._sync_toolbar_state()
            return
        start, end = bounds
        tag = self.text_buffer.get_tag_table().lookup(tag_name)
        if tag is None:
            return
        if start.has_tag(tag):
            self.text_buffer.remove_tag(tag, start, end)
        else:
            self.text_buffer.apply_tag(tag, start, end)
        self._record_immediate_edit()

    def action_block_style(self, block_type: BlockType) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.set_block_style(block_type)
            return
        apply_block_style(self.text_buffer, block_type, self.Gtk, self.Pango)
        self._record_immediate_edit()

    def action_align(self, alignment: TextAlignment) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.set_alignment(alignment)
            return
        apply_alignment(self.text_buffer, alignment, self.Gtk, self.Pango)
        self._record_immediate_edit()

    def action_indent(self, delta: int) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.adjust_indent(delta)
            return
        adjust_indent(self.text_buffer, delta, self.Gtk, self.Pango)
        self._record_immediate_edit()

    def action_font_size(self, size_pt: int) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.set_font_size(size_pt)
            return
        if apply_font_size(self.text_buffer, size_pt, self.Gtk, self.Pango):
            self._record_immediate_edit()

    def _on_color_selected(self, button) -> None:
        rgba = button.get_rgba()
        hex_color = (
            f"#{int(rgba.red * 255):02x}{int(rgba.green * 255):02x}{int(rgba.blue * 255):02x}"
        )
        if self.webkit_canvas is not None:
            self.webkit_canvas.set_text_color(hex_color)
            return
        if apply_text_color(self.text_buffer, hex_color, self.Gtk, self.Pango):
            self._record_immediate_edit()

    def action_insert_table(self) -> None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Insert Table", transient_for=self.window, flags=0)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK
        )
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(12)
        rows_spin = Gtk.SpinButton.new_with_range(1, 20, 1)
        rows_spin.set_value(3)
        cols_spin = Gtk.SpinButton.new_with_range(1, 10, 1)
        cols_spin.set_value(3)
        area.pack_start(Gtk.Label(label="Rows:", xalign=0.0), False, False, 0)
        area.pack_start(rows_spin, False, False, 0)
        area.pack_start(Gtk.Label(label="Columns:", xalign=0.0), False, False, 0)
        area.pack_start(cols_spin, False, False, 0)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            rows_val, cols_val = int(rows_spin.get_value()), int(cols_spin.get_value())
            if self.webkit_canvas is not None:
                self.webkit_canvas.insert_table(rows_val, cols_val)
            else:
                insert_table(self.text_buffer, rows_val, cols_val)
                self._record_immediate_edit()
        dialog.destroy()

    def action_insert_image(self) -> None:
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title="Insert Image",
            parent=self.window,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )
        img_filter = Gtk.FileFilter()
        img_filter.set_name("Images (*.png, *.jpg, *.jpeg, *.webp, *.svg)")
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.svg"):
            img_filter.add_pattern(pat)
        dialog.add_filter(img_filter)
        response = dialog.run()
        filename = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        if not filename:
            return
        try:
            if self.webkit_canvas is not None:
                self.webkit_canvas.insert_image(Path(filename))
            else:
                pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(filename, 480, 320, True)
                ins = self.text_buffer.get_iter_at_mark(self.text_buffer.get_insert())
                self.text_buffer.insert_pixbuf(ins, pixbuf)
                self._record_immediate_edit()
        except Exception as exc:
            self._show_error(
                format_actionable_error(exc, action="insert image", path=Path(filename))
            )

    def action_insert_link(self) -> None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Insert Hyperlink", transient_for=self.window, flags=0)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK
        )
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(12)

        label_entry = Gtk.Entry()
        label_entry.set_placeholder_text("Link text")
        if self.text_buffer is not None:
            bounds = self.text_buffer.get_selection_bounds()
            if bounds:
                label_entry.set_text(self.text_buffer.get_text(bounds[0], bounds[1], False))
        url_entry = Gtk.Entry()
        url_entry.set_placeholder_text("https://example.org")

        content.pack_start(Gtk.Label(label="Text:", xalign=0.0), False, False, 0)
        content.pack_start(label_entry, False, False, 0)
        content.pack_start(
            Gtk.Label(label="URL (http://, https://, mailto:):", xalign=0.0), False, False, 0
        )
        content.pack_start(url_entry, False, False, 0)
        dialog.show_all()

        response = dialog.run()
        label_val = label_entry.get_text()
        url_val = url_entry.get_text()
        dialog.destroy()

        if response == Gtk.ResponseType.OK and url_val.strip():
            if self.webkit_canvas is not None:
                self.webkit_canvas.insert_link(label_val, url_val)
            elif insert_hyperlink(self.text_buffer, label_val, url_val, self.Gtk, self.Pango):
                self._record_immediate_edit()

    def action_insert_page_break(self) -> None:
        if self.webkit_canvas is not None:
            self.webkit_canvas.insert_page_break()
            return
        insert_page_break(self.text_buffer)
        self._record_immediate_edit()

    def action_show_find(self) -> None:
        self._show_editor_view()
        self.find_revealer.set_reveal_child(True)
        self.toolbar._syncing = True
        try:
            self.toolbar.find_btn.set_active(True)
        finally:
            self.toolbar._syncing = False
        self.find_entry.grab_focus()
        self._update_find_matches()

    def action_hide_find(self) -> None:
        self.find_revealer.set_reveal_child(False)
        self.toolbar._syncing = True
        try:
            self.toolbar.find_btn.set_active(False)
        finally:
            self.toolbar._syncing = False
        if self.webkit_canvas is not None:
            self.webkit_canvas.find_finish()
            self.webkit_canvas.grab_focus()
        elif self.text_view is not None:
            self.text_view.grab_focus()

    def _on_find_key_press(self, _widget, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            self.action_hide_find()
            return True
        return False

    def _update_find_matches(self) -> None:
        query = self.find_entry.get_text()
        if self.webkit_canvas is not None:
            self.webkit_canvas.find_start(query)
            self.find_status.set_text("" if not query else "Searching")
            return
        self._find_matches = find_matches(self.text_buffer, query)
        if not query:
            self._find_index = -1
            self.find_status.set_text("")
        elif not self._find_matches:
            self._find_index = -1
            self.find_status.set_text("No matches")
        else:
            self._find_index = 0
            self._select_find_match(0)

    def _step_find(self, delta: int) -> None:
        if self.webkit_canvas is not None:
            if delta >= 0:
                self.webkit_canvas.find_next()
            else:
                self.webkit_canvas.find_prev()
            return
        if not self._find_matches:
            self._update_find_matches()
            return
        self._find_index = (self._find_index + delta) % len(self._find_matches)
        self._select_find_match(self._find_index)

    def _select_find_match(self, idx: int) -> None:
        start_off, end_off = self._find_matches[idx]
        s_it = self.text_buffer.get_iter_at_offset(start_off)
        e_it = self.text_buffer.get_iter_at_offset(end_off)
        self.text_buffer.select_range(s_it, e_it)
        self.text_view.scroll_to_iter(s_it, 0.15, False, 0.0, 0.0)
        self.find_status.set_text(f"{idx + 1} of {len(self._find_matches)}")

    def show(self) -> None:
        self.window.show_all()


def run_writer_window(paths: list[str] | None = None, *, check_only: bool = False) -> int:
    """Launch the redesigned Kali UX Writer window (or run --check)."""
    if check_only:
        payload = check_writer_environment()
        st = SpellCheckService().status()
        adv = discover_advanced_editor()
        payload["phase"] = "phase-8-rc"
        payload["templates"] = [tpl.key for tpl in BUILT_IN_TEMPLATES]
        payload["pdf_export"] = True
        payload["spellcheck_available"] = st.available
        payload["spellcheck_backend"] = st.backend
        payload["advanced_editor"] = adv.display_name if adv is not None else None
        payload["canvas_engine"] = "webkit2gtk" if is_webkit2_available() else "gtk3-textview-fallback"
        payload["webkit2_available"] = is_webkit2_available()
        print(json.dumps(payload, indent=2))
        return 0

    _, _, _, Gtk, _ = _load_gtk3_app()
    initial = Path(paths[0]).expanduser() if paths else None
    app = WriterWindow(initial_path=initial)
    app.show()
    Gtk.main()
    return 0
