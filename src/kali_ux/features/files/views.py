"""GTK3 standalone navigation shell for Kali UX Files.

Composes focused UI mixins for rendering, menus/popovers, dialogs, and input
handling around ``FilesShellController``, while re-exporting public shell
helpers for backward compatibility.
"""

from __future__ import annotations

from kali_ux.design.tokens import DesignTokens
from kali_ux.features.files.controller import FilesShellController
from kali_ux.features.files.gio_backend import (
    enumerate_directory_async,
    watch_directory,
)
from kali_ux.features.files.model import (
    HOME_URI,
    FilesWindowModel,
    SortKey,
    TabLoadState,
    ViewMode,
)
from kali_ux.features.files.session import (
    DEFAULT_FILES_HEIGHT,
    DEFAULT_FILES_WIDTH,
    GNOME_COPIED_FILES_MIME,
    MIN_FILES_HEIGHT,
    MIN_FILES_WIDTH,
    TAB_DRAG_MIME,
    URI_LIST_MIME,
    build_default_home_provider,
    build_initial_window_model,
    default_sidebar_places,
    files_session_path,
    format_modified_ts,
    format_size,
    load_files_session,
    load_files_session_raw,
    load_local_directory_preview,
    parse_startup_location,
    save_files_session,
)
from kali_ux.features.files.shell_dialogs import FilesDialogsMixin
from kali_ux.features.files.shell_input import FilesInputMixin
from kali_ux.features.files.shell_menus import FilesMenusMixin
from kali_ux.features.files.shell_render import FilesRenderMixin
from kali_ux.features.files.styles import (
    GtkDesktopClipboardBridge,
    _load_files_gtk3,
    build_files_css,
)
from kali_ux.ui.window_state import (
    clamp_geometry_to_workareas,
    parse_window_geometry,
    update_window_geometry_config,
)


class FilesWindowShell(
    FilesRenderMixin,
    FilesMenusMixin,
    FilesDialogsMixin,
    FilesInputMixin,
):
    """Standalone GTK3 navigation shell wired to async GIO browsing."""

    def __init__(
        self,
        model: FilesWindowModel | None = None,
        *,
        controller: FilesShellController | None = None,
        tokens: DesignTokens | None = None,
        gtk_stack=None,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self._gtk_stack = gtk_stack
        self.window = None
        self._dir_monitor = None
        self._watched_uri: str | None = None
        self._monitor_debounce_id: int | None = None
        self._preview_seq = 0
        self._icons_thumb_seq = 0
        self._render_seq = 0
        self._last_content_render_key = None
        self._notice_timer_id: int | None = None
        self._type_ahead_buf = ""
        self._type_ahead_timer_id: int | None = None
        self._window_geometry_cfg: dict[str, object] = {}
        self._window_maximized = False
        self._last_normal_geometry: tuple[int | None, int | None, int, int] | None = None
        self._geometry_save_timer_id: int | None = None
        self._restoring_geometry = True
        self._rubber_band_start: tuple[float, float] | None = None
        self._rubber_band_current: tuple[float, float] | None = None
        self._list_rubber_start: tuple[float, float] | None = None
        self._list_rubber_current: tuple[float, float] | None = None
        self._selection_anchor_index: int | None = None
        self._pending_single_select: tuple[object, bool] | None = None
        self._context_popover = None
        self.controller = controller or FilesShellController(
            model=model,
            async_loader=enumerate_directory_async,
            defer_initial_load=True,
            on_state_changed=self._on_controller_state_changed,
        )
        self.model = self.controller.model

    def build_window(self):
        """Construct and wire the GTK3 window without starting the main loop."""
        Gdk, GLib, Gtk, Pango = self._gtk_stack or _load_files_gtk3()
        self._Gdk, self._GLib, self._Gtk, self._Pango = Gdk, GLib, Gtk, Pango
        if self.controller._clipboard_bridge is None:
            self.controller._clipboard_bridge = GtkDesktopClipboardBridge(Gdk, Gtk)
        self._syncing_search = False

        win = Gtk.Window(title="Kali UX Files")
        win.get_style_context().add_class("files-window")
        win.set_resizable(True)
        win.set_default_size(DEFAULT_FILES_WIDTH, DEFAULT_FILES_HEIGHT)
        win.set_size_request(MIN_FILES_WIDTH, MIN_FILES_HEIGHT)
        win.set_icon_name("system-file-manager")
        if hasattr(win, "set_wmclass"):
            win.set_wmclass("kali-ux-files", "Kali UX Files")
        win.connect("key-press-event", self._on_key_press)
        win.connect("button-press-event", self._on_window_button_press)
        win.connect("configure-event", self._on_window_configure)
        win.connect("window-state-event", self._on_window_state)
        win.connect("delete-event", self._on_window_delete)
        win.connect("destroy", self._on_window_destroy)
        self.window = win
        self._restore_window_geometry()

        self._install_css()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        win.add(root)

        # 1. Scrollable tab strip (handles 10+ open tabs cleanly without widening window)
        tab_scroll = Gtk.ScrolledWindow()
        tab_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        tab_scroll.set_shadow_type(Gtk.ShadowType.NONE)
        self._tab_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._tab_strip.get_style_context().add_class("files-tab-strip")
        tab_scroll.add(self._tab_strip)
        root.pack_start(tab_scroll, False, False, 0)

        # 2. Navigation + Breadcrumb / Ctrl+L address bar
        nav_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        nav_bar.get_style_context().add_class("files-nav-bar")
        root.pack_start(nav_bar, False, False, 0)

        self._back_btn = Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON)
        self._back_btn.set_tooltip_text("Back (Alt+Left)")
        self._back_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._back_btn.connect("clicked", lambda *_: self._go_back())
        nav_bar.pack_start(self._back_btn, False, False, 0)

        self._fwd_btn = Gtk.Button.new_from_icon_name("go-next-symbolic", Gtk.IconSize.BUTTON)
        self._fwd_btn.set_tooltip_text("Forward (Alt+Right)")
        self._fwd_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._fwd_btn.connect("clicked", lambda *_: self._go_forward())
        nav_bar.pack_start(self._fwd_btn, False, False, 0)

        self._up_btn = Gtk.Button.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON)
        self._up_btn.set_tooltip_text("Up to Parent (Alt+Up)")
        self._up_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._up_btn.connect("clicked", lambda *_: self._go_up())
        nav_bar.pack_start(self._up_btn, False, False, 0)

        self._refresh_btn = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic", Gtk.IconSize.BUTTON
        )
        self._refresh_btn.set_tooltip_text("Refresh (F5)")
        self._refresh_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._refresh_btn.connect("clicked", lambda *_: self.controller.refresh_active_tab())
        nav_bar.pack_start(self._refresh_btn, False, False, 0)

        address_frame = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        address_frame.get_style_context().add_class("files-address-box")
        nav_bar.pack_start(address_frame, True, True, 0)

        self._address_stack = Gtk.Stack()
        self._address_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._address_stack.set_hhomogeneous(False)
        self._address_stack.set_vhomogeneous(False)
        address_frame.pack_start(self._address_stack, True, True, 0)

        crumb_scroll = Gtk.ScrolledWindow()
        crumb_scroll.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        crumb_scroll.set_shadow_type(Gtk.ShadowType.NONE)
        crumb_scroll.set_propagate_natural_height(True)
        crumb_event_box = Gtk.EventBox()
        crumb_event_box.connect("button-press-event", self._on_address_area_click)
        self._crumbs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        crumb_event_box.add(self._crumbs_box)
        crumb_scroll.add(crumb_event_box)
        self._address_stack.add_named(crumb_scroll, "breadcrumbs")

        self._address_entry = Gtk.Entry()
        self._address_entry.set_placeholder_text(
            "Enter path or URI (e.g. /home/user or kali-ux://home)"
        )
        self._address_entry.connect("activate", self._on_address_activate)
        self._address_entry.connect("key-press-event", self._on_address_entry_key)
        self._address_stack.add_named(self._address_entry, "entry")

        edit_path_btn = Gtk.Button.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON)
        edit_path_btn.set_tooltip_text("Edit path (Ctrl+L)")
        edit_path_btn.set_relief(Gtk.ReliefStyle.NONE)
        edit_path_btn.connect("clicked", lambda *_: self._begin_address_edit())
        address_frame.pack_end(edit_path_btn, False, False, 0)

        # Folder-scoped live search box (Ctrl+F)
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.get_style_context().add_class("files-search-entry")
        self._search_entry.set_placeholder_text("Search folder (Ctrl+F)")
        self._search_entry.set_width_chars(12)
        self._search_entry.set_max_width_chars(24)
        self._search_entry.connect("search-changed", self._on_search_changed)
        self._search_entry.connect("key-press-event", self._on_search_key_press)
        nav_bar.pack_end(self._search_entry, False, False, 0)

        # Inline error banner (address errors or file-open/operation errors)
        self._error_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._error_banner.get_style_context().add_class("files-error-banner")
        self._error_label = Gtk.Label(xalign=0.0)
        self._error_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._error_banner.pack_start(self._error_label, True, True, 0)
        dismiss_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        dismiss_btn.set_relief(Gtk.ReliefStyle.NONE)
        dismiss_btn.connect("clicked", lambda *_: self._dismiss_error())
        self._error_banner.pack_end(dismiss_btn, False, False, 0)
        root.pack_start(self._error_banner, False, False, 0)

        # 2b. Command bar (New Folder, New Tab, Cut/Copy/Paste/Rename/Trash, Sort, View, Details, Overflow)
        action_scroll = Gtk.ScrolledWindow()
        action_scroll.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        action_scroll.set_shadow_type(Gtk.ShadowType.NONE)
        action_scroll.set_propagate_natural_height(True)
        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        action_bar.get_style_context().add_class("files-command-bar")
        action_scroll.add(action_bar)
        root.pack_start(action_scroll, False, False, 0)

        self._new_folder_btn = self._make_cmd_button(
            "folder-new-symbolic", "New Folder", "Create folder (Ctrl+Shift+N)"
        )
        self._new_folder_btn.connect("clicked", lambda *_: self._prompt_new_folder())
        action_bar.pack_start(self._new_folder_btn, False, False, 0)

        new_tab_cmd_btn = self._make_cmd_button(
            "tab-new-symbolic", None, "New tab (Ctrl+T)"
        )
        new_tab_cmd_btn.connect("clicked", lambda *_: self._new_tab())
        action_bar.pack_start(new_tab_cmd_btn, False, False, 0)

        action_bar.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4
        )

        self._cut_btn = self._make_cmd_button("edit-cut-symbolic", None, "Cut (Ctrl+X)")
        self._cut_btn.connect("clicked", lambda *_: self.controller.cut_selected())
        action_bar.pack_start(self._cut_btn, False, False, 0)

        self._copy_btn = self._make_cmd_button("edit-copy-symbolic", None, "Copy (Ctrl+C)")
        self._copy_btn.connect("clicked", lambda *_: self.controller.copy_selected())
        action_bar.pack_start(self._copy_btn, False, False, 0)

        self._paste_btn = self._make_cmd_button("edit-paste-symbolic", None, "Paste (Ctrl+V)")
        self._paste_btn.connect("clicked", lambda *_: self._start_paste())
        action_bar.pack_start(self._paste_btn, False, False, 0)

        self._rename_btn = self._make_cmd_button("document-edit-symbolic", None, "Rename (F2)")
        self._rename_btn.connect("clicked", lambda *_: self._prompt_rename())
        action_bar.pack_start(self._rename_btn, False, False, 0)

        self._trash_btn = self._make_cmd_button("user-trash-symbolic", None, "Move to Trash (Delete)")
        self._trash_btn.connect("clicked", lambda *_: self.controller.trash_selected_async())
        action_bar.pack_start(self._trash_btn, False, False, 0)

        self._restore_trash_btn = self._make_cmd_button(
            "edit-undo-symbolic", "Restore", "Restore selected items from Trash"
        )
        self._restore_trash_btn.connect(
            "clicked", lambda *_: self.controller.restore_selected_from_trash_async()
        )
        action_bar.pack_start(self._restore_trash_btn, False, False, 0)

        self._empty_trash_btn = self._make_cmd_button(
            "edit-clear-all-symbolic", "Empty Trash", "Permanently empty Trash"
        )
        self._empty_trash_btn.connect("clicked", lambda *_: self._confirm_empty_trash())
        action_bar.pack_start(self._empty_trash_btn, False, False, 0)

        # Right-aligned controls: Overflow, Details toggle, View mode, Sort
        overflow_btn = Gtk.MenuButton()
        overflow_btn.set_relief(Gtk.ReliefStyle.NONE)
        overflow_btn.get_style_context().add_class("files-cmd-btn")
        overflow_btn.set_tooltip_text("More options")
        overflow_btn.add(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.BUTTON))
        overflow_btn.set_popover(self._build_overflow_popover(overflow_btn))
        action_bar.pack_end(overflow_btn, False, False, 0)

        self._details_btn = self._make_cmd_button(
            "sidebar-show-right-symbolic", "Details", "Toggle Details pane (Alt+P)"
        )
        self._details_btn.connect("clicked", lambda *_: self.controller.toggle_preview_pane())
        action_bar.pack_end(self._details_btn, False, False, 0)

        self._view_icons_btn = self._make_cmd_button(
            "view-grid-symbolic", None, "Icons view"
        )
        self._view_icons_btn.connect(
            "clicked", lambda *_: self.controller.set_view_mode(ViewMode.ICONS)
        )
        action_bar.pack_end(self._view_icons_btn, False, False, 0)

        self._view_list_btn = self._make_cmd_button(
            "view-list-symbolic", None, "Detailed list view"
        )
        self._view_list_btn.connect(
            "clicked", lambda *_: self.controller.set_view_mode(ViewMode.LIST)
        )
        action_bar.pack_end(self._view_list_btn, False, False, 0)

        sort_btn = Gtk.MenuButton()
        sort_btn.set_relief(Gtk.ReliefStyle.NONE)
        sort_btn.get_style_context().add_class("files-cmd-btn")
        sort_btn.set_tooltip_text("Sort items")
        sort_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        sort_box.pack_start(
            Gtk.Image.new_from_icon_name("view-sort-ascending-symbolic", Gtk.IconSize.MENU),
            False,
            False,
            0,
        )
        sort_box.pack_start(Gtk.Label(label="Sort"), False, False, 0)
        sort_btn.add(sort_box)
        sort_btn.set_popover(self._build_sort_popover(sort_btn))
        action_bar.pack_end(sort_btn, False, False, 0)

        # Modern Transfer Card (percentage, bytes, speed, ETA, rounded progress bar, Cancel)
        self._progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._progress_box.get_style_context().add_class("files-transfer-card")
        prog_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prog_top.pack_start(
            Gtk.Image.new_from_icon_name("document-send-symbolic", Gtk.IconSize.MENU),
            False,
            False,
            0,
        )
        self._progress_label = Gtk.Label(xalign=0.0)
        self._progress_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._progress_stats_label = Gtk.Label(xalign=1.0)
        self._progress_stats_label.get_style_context().add_class("kali-ux-muted")
        cancel_op_btn = Gtk.Button(label="Cancel")
        cancel_op_btn.set_relief(Gtk.ReliefStyle.NONE)
        cancel_op_btn.get_style_context().add_class("files-cmd-btn")
        cancel_op_btn.connect("clicked", lambda *_: self.controller.cancel_active_operation())
        prog_top.pack_start(self._progress_label, True, True, 0)
        prog_top.pack_end(cancel_op_btn, False, False, 0)
        prog_top.pack_end(self._progress_stats_label, False, False, 6)

        self._progress_bar = Gtk.ProgressBar()
        self._progress_bar.get_style_context().add_class("files-transfer-bar")
        self._progress_bar.set_valign(Gtk.Align.CENTER)
        self._progress_box.pack_start(prog_top, False, False, 0)
        self._progress_box.pack_start(self._progress_bar, False, False, 0)
        root.pack_start(self._progress_box, False, False, 0)

        # 3. Body: Sidebar + Resizable Content / Details Pane
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        root.pack_start(body, True, True, 0)

        sidebar_scroll = Gtk.ScrolledWindow()
        sidebar_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sidebar_scroll.set_size_request(180, -1)
        body.pack_start(sidebar_scroll, False, False, 0)

        self._sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._sidebar_box.get_style_context().add_class("files-sidebar")
        sidebar_scroll.add(self._sidebar_box)

        self._content_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        body.pack_start(self._content_paned, True, True, 0)

        self._content_stack = Gtk.Stack()
        self._content_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._content_stack.set_hhomogeneous(False)
        self._content_stack.set_vhomogeneous(False)
        self._content_paned.pack1(self._content_stack, True, True)

        # Optional resizable Details / Preview pane (off by default)
        self._details_scroll = Gtk.ScrolledWindow()
        self._details_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._details_scroll.set_size_request(200, -1)
        self._details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._details_box.get_style_context().add_class("files-details-pane")
        self._details_scroll.add(self._details_box)
        self._content_paned.pack2(self._details_scroll, False, True)

        # Home page
        home_scroll = Gtk.ScrolledWindow()
        home_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._home_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self._home_box.set_border_width(20)
        home_scroll.add(self._home_box)
        self._content_stack.add_named(home_scroll, "home")

        # Directory page (Detailed List view) with clickable sort column headers
        dir_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._col_header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._col_header_box.get_style_context().add_class("files-col-header")
        self._col_header_buttons: dict[SortKey, object] = {}
        for key, title, expand, width_chars in (
            (SortKey.NAME, "Name", True, 0),
            (SortKey.MODIFIED, "Date Modified", False, 16),
            (SortKey.TYPE, "Type", False, 16),
            (SortKey.SIZE, "Size", False, 10),
        ):
            col_btn = Gtk.Button(label=title)
            col_btn.set_relief(Gtk.ReliefStyle.NONE)
            col_btn.get_style_context().add_class("files-crumb-btn")
            if width_chars:
                col_btn.set_size_request(width_chars * 8, -1)
            col_btn.connect("clicked", lambda _w, k=key: self.controller.set_sort(k))
            self._col_header_buttons[key] = col_btn
            self._col_header_box.pack_start(col_btn, expand, expand, 0)
        dir_container.pack_start(self._col_header_box, False, False, 0)

        self._dir_scroll = Gtk.ScrolledWindow()
        self._dir_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self._dir_listbox = Gtk.ListBox()
        self._dir_listbox.get_style_context().add_class("files-listbox")
        self._dir_listbox.set_vexpand(True)
        self._dir_listbox.set_activate_on_single_click(False)
        self._dir_listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._dir_listbox.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self._dir_listbox.connect("row-activated", self._on_dir_row_activated)
        self._dir_listbox.connect("selected-rows-changed", self._on_dir_selection_changed)
        self._dir_listbox.connect("button-press-event", self._on_list_bg_button_press)
        self._dir_listbox.connect("motion-notify-event", self._on_list_motion)
        self._dir_listbox.connect("button-release-event", self._on_list_release)
        self._dir_listbox.connect_after("draw", self._on_list_rubber_draw)
        self._install_file_drop_target(self._dir_listbox, lambda: self._active_dir_uri())
        self._dir_scroll.add(self._dir_listbox)
        dir_container.pack_start(self._dir_scroll, True, True, 0)
        self._content_stack.add_named(dir_container, "directory")

        # Directory page (Icons / Grid view) wrapped in a full-canvas EventBox
        # Drawing the rubber-band in connect_after("draw") avoids any overlay GdkWindow blocking clicks.
        self._icons_scroll = Gtk.ScrolledWindow()
        self._icons_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._icons_canvas = Gtk.EventBox()
        self._icons_canvas.get_style_context().add_class("files-flowbox")
        self._icons_canvas.set_hexpand(True)
        self._icons_canvas.set_vexpand(True)
        self._icons_canvas.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self._icons_canvas.connect("button-press-event", self._on_icons_canvas_button_press)
        self._icons_canvas.connect("motion-notify-event", self._on_icons_motion)
        self._icons_canvas.connect("button-release-event", self._on_icons_release)
        self._icons_canvas.connect_after("draw", self._on_rubber_band_draw)
        self._install_file_drop_target(self._icons_canvas, lambda: self._active_dir_uri())

        self._icons_flowbox = Gtk.FlowBox()
        self._icons_flowbox.get_style_context().add_class("files-flowbox")
        self._icons_flowbox.set_activate_on_single_click(False)
        self._icons_flowbox.set_valign(Gtk.Align.START)
        self._icons_flowbox.set_halign(Gtk.Align.START)
        self._icons_flowbox.set_homogeneous(True)
        self._icons_flowbox.set_min_children_per_line(1)
        self._icons_flowbox.set_max_children_per_line(24)
        self._icons_flowbox.set_border_width(10)
        self._icons_flowbox.set_column_spacing(6)
        self._icons_flowbox.set_row_spacing(6)
        self._icons_flowbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._icons_flowbox.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self._icons_flowbox.connect("child-activated", self._on_icon_child_activated)
        self._icons_flowbox.connect("selected-children-changed", self._on_icon_selection_changed)
        self._icons_flowbox.connect("button-press-event", self._on_icons_bg_button_press)
        self._icons_flowbox.connect("motion-notify-event", self._on_icons_motion)
        self._icons_flowbox.connect("button-release-event", self._on_icons_release)
        self._icons_scroll.connect("scroll-event", self._on_icons_scroll_event)
        self._install_file_drop_target(self._icons_flowbox, lambda: self._active_dir_uri())
        self._icons_canvas.add(self._icons_flowbox)
        self._icons_scroll.add(self._icons_canvas)
        self._content_stack.add_named(self._icons_scroll, "icons")

        # Loading / Empty / No-Search-Match / Error state page
        self._state_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._state_box.set_valign(Gtk.Align.CENTER)
        self._state_box.set_halign(Gtk.Align.CENTER)
        self._state_title = Gtk.Label()
        self._state_title.get_style_context().add_class("kali-ux-title")
        self._state_detail = Gtk.Label()
        self._state_detail.get_style_context().add_class("kali-ux-muted")
        self._state_clear_search_btn = Gtk.Button(label="Clear Search")
        self._state_clear_search_btn.connect("clicked", lambda *_: self._clear_search_and_focus())
        self._state_box.pack_start(self._state_title, False, False, 0)
        self._state_box.pack_start(self._state_detail, False, False, 0)
        self._state_box.pack_start(self._state_clear_search_btn, False, False, 4)
        self._content_stack.add_named(self._state_box, "state")

        # 4. Status bar
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_bar.get_style_context().add_class("files-status-bar")
        self._status_label = Gtk.Label(xalign=0.0)
        self._status_label.set_ellipsize(Pango.EllipsizeMode.END)
        status_bar.pack_start(self._status_label, True, True, 0)
        root.pack_end(status_bar, False, False, 0)

        self._render_all()
        self._sync_directory_monitor()
        return win

    def _on_controller_state_changed(self) -> None:
        if self.window is None:
            return
        self._render_all()
        self._sync_directory_monitor()

    def _sync_directory_monitor(self) -> None:
        tab = self.model.active_tab
        target_uri = None
        if tab is not None and tab.location.uri != HOME_URI and tab.load_state in (
            TabLoadState.READY,
            TabLoadState.EMPTY,
        ):
            target_uri = tab.location.uri

        if target_uri == self._watched_uri:
            return

        self._stop_directory_monitor()
        if target_uri is None:
            return

        def _schedule_refresh() -> None:
            if self._monitor_debounce_id is not None:
                return
            self._monitor_debounce_id = self._GLib.timeout_add(120, _fire_refresh)

        def _fire_refresh() -> bool:
            self._monitor_debounce_id = None
            if self.model.active_tab and self.model.active_tab.location.uri == target_uri:
                self.controller.refresh_active_tab()
            return False

        def _on_deleted() -> None:
            if self.model.active_tab and self.model.active_tab.location.uri == target_uri:
                self.controller.mark_active_disappeared()

        self._dir_monitor = watch_directory(
            target_uri,
            on_changed=_schedule_refresh,
            on_deleted=_on_deleted,
        )
        self._watched_uri = target_uri

    def _stop_directory_monitor(self) -> None:
        if self._monitor_debounce_id is not None:
            try:
                self._GLib.source_remove(self._monitor_debounce_id)
            except Exception:
                pass
            self._monitor_debounce_id = None
        if self._dir_monitor is not None:
            try:
                self._dir_monitor.cancel()
            except Exception:
                pass
            self._dir_monitor = None
        self._watched_uri = None

    def _restore_window_geometry(self) -> None:
        if self.window is None:
            return
        self._restoring_geometry = True
        raw = load_files_session_raw()
        geom = parse_window_geometry(raw)
        if geom is None:
            self.window.set_default_size(DEFAULT_FILES_WIDTH, DEFAULT_FILES_HEIGHT)
            self.window.set_position(self._Gtk.WindowPosition.CENTER)
            self._last_normal_geometry = None
            return
        self._window_geometry_cfg = dict(raw)
        workareas: list[tuple[int, int, int, int]] = []
        try:
            display = self._Gdk.Display.get_default()
            if display is not None:
                for idx in range(display.get_n_monitors()):
                    mon = display.get_monitor(idx)
                    if mon is not None:
                        wa = mon.get_workarea()
                        workareas.append((int(wa.x), int(wa.y), int(wa.width), int(wa.height)))
        except Exception:
            pass
        clamped = clamp_geometry_to_workareas(geom, workareas)
        self._window_maximized = bool(clamped["maximized"])
        self._last_normal_geometry = (
            clamped["x"],
            clamped["y"],
            clamped["width"],
            clamped["height"],
        )
        self.window.set_position(self._Gtk.WindowPosition.NONE)
        self.window.set_default_size(clamped["width"], clamped["height"])
        self.window.resize(clamped["width"], clamped["height"])
        if clamped["x"] is not None and clamped["y"] is not None:
            self.window.move(clamped["x"], clamped["y"])
        else:
            self.window.set_position(self._Gtk.WindowPosition.CENTER)
        if clamped["maximized"]:
            self.window.maximize()

    def finish_geometry_restore(self) -> bool:
        """Re-apply saved X11 coordinates once mapped (for xfwm4) and enable live tracking."""
        if (
            self.window is not None
            and not self._window_maximized
            and self._last_normal_geometry is not None
        ):
            x, y, _w, _h = self._last_normal_geometry
            if x is not None and y is not None:
                try:
                    self.window.move(x, y)
                except Exception:
                    pass
        self._restoring_geometry = False
        return False

    def _on_window_configure(self, win, _event) -> bool:
        if self._restoring_geometry or self._window_maximized:
            return False
        try:
            x, y = win.get_position()
            w, h = win.get_size()
        except Exception:
            return False
        if w >= MIN_FILES_WIDTH and h >= MIN_FILES_HEIGHT:
            self._last_normal_geometry = (int(x), int(y), int(w), int(h))
            self._schedule_geometry_save()
        return False

    def _on_window_state(self, _win, event) -> bool:
        self._window_maximized = bool(
            event.new_window_state & self._Gdk.WindowState.MAXIMIZED
        )
        if not self._restoring_geometry:
            self._schedule_geometry_save()
        return False

    def _schedule_geometry_save(self) -> None:
        if self._geometry_save_timer_id is not None:
            try:
                self._GLib.source_remove(self._geometry_save_timer_id)
            except Exception:
                pass
        self._geometry_save_timer_id = self._GLib.timeout_add(
            400, self._flush_debounced_geometry_save
        )

    def _flush_debounced_geometry_save(self) -> bool:
        self._geometry_save_timer_id = None
        self._save_session_and_geometry()
        return False

    def _save_session_and_geometry(self, *, capture_live: bool = True) -> None:
        if self._geometry_save_timer_id is not None:
            try:
                self._GLib.source_remove(self._geometry_save_timer_id)
            except Exception:
                pass
            self._geometry_save_timer_id = None
        if capture_live and self.window is not None and not self._window_maximized:
            try:
                x, y = self.window.get_position()
                w, h = self.window.get_size()
                if w >= MIN_FILES_WIDTH and h >= MIN_FILES_HEIGHT:
                    self._last_normal_geometry = (int(x), int(y), int(w), int(h))
            except Exception:
                pass
        geom: dict[str, object] | None = None
        if self._last_normal_geometry is not None:
            x, y, w, h = self._last_normal_geometry
            geom = update_window_geometry_config(
                self._window_geometry_cfg,
                x=x,
                y=y,
                width=w,
                height=h,
                maximized=self._window_maximized,
            )
        save_files_session(self.model, window_geometry=geom)

    def _on_window_delete(self, _win, _event) -> bool:
        if self.controller.active_progress is not None:
            Gtk = self._Gtk
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.NONE,
                text="File operation in progress",
            )
            dialog.format_secondary_text(
                "A file transfer is still running. Do you want to cancel it and close Kali UX Files?"
            )
            dialog.add_button("Keep Open", Gtk.ResponseType.CANCEL)
            dialog.add_button("Cancel Operation & Close", Gtk.ResponseType.OK)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            resp = dialog.run()
            dialog.destroy()
            if resp != Gtk.ResponseType.OK:
                return True
        self._restoring_geometry = False
        self._save_session_and_geometry(capture_live=True)
        return False

    def _on_window_button_press(self, _win, event) -> bool:
        if event.button == 8:
            self._go_back()
            return True
        if event.button == 9:
            self._go_forward()
            return True
        return False

    def _on_window_destroy(self, *_args) -> None:
        self.controller.cancel_pending_load()
        self.controller.cancel_active_operation()
        self._stop_directory_monitor()
        if self._notice_timer_id is not None:
            try:
                self._GLib.source_remove(self._notice_timer_id)
            except Exception:
                pass
            self._notice_timer_id = None
        # Save without querying get_position() on an already-unmapped window.
        self._save_session_and_geometry(capture_live=False)

    def _install_css(self) -> None:
        Gdk, Gtk = self._Gdk, self._Gtk
        provider = Gtk.CssProvider()
        provider.load_from_data(build_files_css(self.tokens).encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )


def run_files_window(initial_locations: list[str] | str | None = None) -> int:
    """Launch the standalone Kali UX Files GTK3 window."""
    Gdk, GLib, Gtk, Pango = _load_files_gtk3()
    if initial_locations:
        model = build_initial_window_model(initial_locations)
        saved_session = load_files_session_raw()
        if "show_recent_on_home" in saved_session:
            model.show_recent_on_home = bool(saved_session["show_recent_on_home"])
    else:
        model = load_files_session()
    try:
        from kali_ux.core.config import load_config

        cfg = load_config()
        files_cfg = cfg.get("features", {}).get("files", {})
        if isinstance(files_cfg, dict) and "show_recent_on_home" in files_cfg:
            model.show_recent_on_home = bool(files_cfg["show_recent_on_home"])
    except Exception:
        pass
    shell = FilesWindowShell(model=model, gtk_stack=(Gdk, GLib, Gtk, Pango))
    window = shell.build_window()
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    if not model.address_bar.error_message and not shell.controller.transient_error:
        shell._error_banner.hide()
    if shell.controller.active_progress is None:
        shell._progress_box.hide()
    if not model.preview_pane_visible:
        shell._details_scroll.hide()
    GLib.idle_add(shell.finish_geometry_restore)
    GLib.idle_add(lambda: (shell.controller.refresh_active_tab(), False)[1])
    Gtk.main()
    return 0
