"""Theme styling, reusable GTK3 widget builders, diagnostics, and notifications for KaliUXWindow."""

from __future__ import annotations

import json

from kali_ux.core.paths import CONFIG_HOME
from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.diagnostics.report import build_report
from kali_ux.platform.commands import start_command


class WindowWidgetsMixin:
    """Provides styling, layout primitives, feature toggles, dialogs, and notifications."""

    def _detect_design_tokens(self):
        reduced = False
        settings = self.Gtk.Settings.get_default()
        if settings is not None:
            try:
                reduced = not bool(settings.get_property("gtk-enable-animations"))
            except Exception:
                reduced = False
        return DesignTokens(reduced_motion=reduced)

    def _install_accelerators(self):
        accel = self.Gtk.AccelGroup()
        self.window.add_accel_group(accel)
        key, mods = self.Gtk.accelerator_parse("<Control>q")
        if key:
            accel.connect(key, mods, self.Gtk.AccelFlags.VISIBLE, lambda *_: self.window.close())

    def _style(self):
        css = self.Gtk.CssProvider()
        base_css = build_css(self.tokens).encode("utf-8")
        css.load_from_data(base_css + b"""
            window { background-color: @theme_bg_color; color: @theme_fg_color; }
            stack { background-color: transparent; }
            .nav-sidebar {
                background-color: shade(@theme_bg_color, 0.94);
                border-right: 1px solid alpha(@theme_fg_color, 0.10);
                padding: 14px 10px;
            }
            .nav-list { background-color: transparent; }
            .nav-row {
                border-radius: 8px;
                padding: 9px 10px;
                margin-bottom: 2px;
            }
            .page-title { font-size: 20px; font-weight: 700; }
            .section-title { font-size: 13px; font-weight: 700; margin-top: 6px; }
            .settings-group {
                background-color: @theme_base_color;
                color: @theme_text_color;
                border: 1px solid alpha(@theme_fg_color, 0.13);
                border-radius: 12px;
            }
            .settings-row {
                padding: 11px 14px;
                border-bottom: 1px solid alpha(@theme_fg_color, 0.08);
            }
            .settings-group row:last-child .settings-row {
                border-bottom: none;
            }
            .status-pill {
                border-radius: 999px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            .status-running {
                background-color: rgba(46, 160, 67, 0.18);
                color: #3fb950;
                border: 1px solid rgba(46, 160, 67, 0.45);
            }
            .status-stopped {
                background-color: alpha(@theme_fg_color, 0.08);
                color: alpha(@theme_fg_color, 0.72);
                border: 1px solid alpha(@theme_fg_color, 0.15);
            }
            .status-warn {
                background-color: rgba(210, 153, 34, 0.18);
                color: #d29922;
                border: 1px solid rgba(210, 153, 34, 0.45);
            }
            button { padding: 7px 12px; border-radius: 8px; }
            entry, textview, treeview {
                background-color: @theme_base_color;
                color: @theme_text_color;
            }
            .panel {
                background-color: @theme_base_color;
                color: @theme_text_color;
                border: 1px solid alpha(@theme_fg_color, 0.13);
                border-radius: 12px;
                padding: 14px;
            }
            .muted { color: alpha(@theme_fg_color, 0.68); }
        """)
        self.Gtk.StyleContext.add_provider_for_screen(
            self.Gdk.Screen.get_default(), css, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _on_nav_selected(self, _listbox, row):
        if row is None:
            return
        for key, nav_row in self._nav_rows.items():
            if nav_row is row:
                self.stack.set_visible_child_name(key)
                break

    def _page(self, name, key=None, *, icon_name="preferences-system-symbolic", subtitle=None):
        page_key = key or name.lower().replace(" ", "-")
        outer = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_border_width(24)
        col = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=14)
        col.set_halign(self.Gtk.Align.CENTER)
        col.set_size_request(640, -1)
        outer.pack_start(col, False, False, 0)

        header = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=4)
        title_lbl = self.Gtk.Label(label=name)
        title_lbl.set_halign(self.Gtk.Align.START)
        title_lbl.get_style_context().add_class("page-title")
        header.pack_start(title_lbl, False, False, 0)
        if subtitle:
            sub_lbl = self.Gtk.Label(label=subtitle)
            sub_lbl.set_halign(self.Gtk.Align.START)
            sub_lbl.set_line_wrap(True)
            sub_lbl.get_style_context().add_class("muted")
            header.pack_start(sub_lbl, False, False, 0)
        col.pack_start(header, False, False, 0)

        self.stack.add_titled(outer, page_key, name)

        nav_row = self.Gtk.ListBoxRow()
        nav_box = self.Gtk.Box(spacing=10)
        nav_box.get_style_context().add_class("nav-row")
        nav_icon = self.Gtk.Image.new_from_icon_name(icon_name, self.Gtk.IconSize.MENU)
        nav_lbl = self.Gtk.Label(label=name)
        nav_lbl.set_halign(self.Gtk.Align.START)
        nav_box.pack_start(nav_icon, False, False, 0)
        nav_box.pack_start(nav_lbl, True, True, 0)
        nav_row.add(nav_box)
        self._nav_rows[page_key] = nav_row
        self.nav_list.add(nav_row)
        return col

    def show_page(self, key):
        self.stack.set_visible_child_name(key)
        row = self._nav_rows.get(key)
        if row is not None:
            self.nav_list.select_row(row)

    def _group(self, parent, title=None):
        if title:
            lbl = self.Gtk.Label(label=title)
            lbl.set_halign(self.Gtk.Align.START)
            lbl.get_style_context().add_class("section-title")
            parent.pack_start(lbl, False, False, 0)
        lb = self.Gtk.ListBox()
        lb.set_selection_mode(self.Gtk.SelectionMode.NONE)
        lb.get_style_context().add_class("settings-group")
        parent.pack_start(lb, False, False, 0)
        return lb

    def _row(self, group, title, subtitle=None, control=None):
        lb_row = self.Gtk.ListBoxRow()
        box = self.Gtk.Box(spacing=12)
        box.get_style_context().add_class("settings-row")
        text_box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=2)
        t_lbl = self.Gtk.Label(label=title)
        t_lbl.set_halign(self.Gtk.Align.START)
        text_box.pack_start(t_lbl, False, False, 0)
        if subtitle:
            s_lbl = self.Gtk.Label(label=subtitle)
            s_lbl.set_halign(self.Gtk.Align.START)
            s_lbl.set_line_wrap(True)
            s_lbl.get_style_context().add_class("muted")
            text_box.pack_start(s_lbl, False, False, 0)
        box.pack_start(text_box, True, True, 0)
        if control is not None:
            control.set_valign(self.Gtk.Align.CENTER)
            box.pack_end(control, False, False, 0)
        lb_row.add(box)
        group.add(lb_row)
        return box

    def _status_pill(self, text="Stopped", running=False):
        pill = self.Gtk.Label(label=f"● {text}")
        pill.set_valign(self.Gtk.Align.CENTER)
        ctx = pill.get_style_context()
        ctx.add_class("status-pill")
        ctx.add_class("status-running" if running else "status-stopped")
        return pill

    @staticmethod
    def _update_pill(pill, text, state="stopped"):
        if pill is None:
            return
        pill.set_text(f"● {text}")
        ctx = pill.get_style_context()
        ctx.remove_class("status-running")
        ctx.remove_class("status-stopped")
        ctx.remove_class("status-warn")
        ctx.add_class(f"status-{state}")

    @staticmethod
    def _style_toggle_action(btn, running):
        if btn is None:
            return
        ctx = btn.get_style_context()
        ctx.remove_class("suggested-action")
        ctx.remove_class("destructive-action")
        ctx.add_class("destructive-action" if running else "suggested-action")

    def _button(self, parent, label, callback, *args):
        button = self.Gtk.Button(label=label)
        button.connect("clicked", lambda *_: callback(*args))
        parent.pack_start(button, False, False, 0)
        return button

    def _bind_feature_control(self, key, widget):
        base_sensitive = bool(widget.get_sensitive())
        self._feature_controls.setdefault(key, []).append((widget, base_sensitive))
        feature = self.model.get_feature(key)
        widget.set_sensitive(base_sensitive and bool(feature["enabled"] and feature["available"]))
        return widget

    def _apply_feature_preferences(self):
        for key, widgets in self._feature_controls.items():
            feature = self.model.get_feature(key)
            active = bool(feature["enabled"] and feature["available"])
            for widget, base_sensitive in widgets:
                widget.set_sensitive(base_sensitive and active)

    def _card(self, parent, title, description):
        box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=7)
        box.get_style_context().add_class("panel")
        heading = self.Gtk.Label()
        heading.set_markup(f"<b>{title}</b>")
        heading.set_halign(self.Gtk.Align.START)
        body = self.Gtk.Label(label=description)
        body.set_line_wrap(True)
        body.set_halign(self.Gtk.Align.START)
        body.get_style_context().add_class("muted")
        box.pack_start(heading, False, False, 0)
        box.pack_start(body, False, False, 0)
        parent.pack_start(box, False, False, 0)
        return box

    def _on_feature_switch(self, widget, _pspec, key):
        self.set_feature_enabled(key, bool(widget.get_active()), widget)

    def set_feature_enabled(self, key, enabled, widget):
        try:
            self.model.set_enabled(key, enabled)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            current = self.model.get_feature(key)["enabled"]
            widget.set_active(current)
            self.notify(str(exc))
            return
        self.config = self.model.config
        if not enabled and key == "snap_assist" and self.snap_watcher_process.running:
            self.snap_watcher_process.stop()
            self._set_snap_watcher_button(False)
        if not enabled and key == "window_switcher":
            self.stop_swipeswitch()
        elif key in {"window_overview", "window_peek"} and self.swipeswitch_process.running:
            if not self.swipeswitch_process.reload():
                self.notify("SwipeSwitch could not reload the updated feature preferences.")
        self._apply_feature_preferences()
        self.notify("Feature preference saved.")

    def refresh_diagnostics(self):
        try:
            self.model.refresh_capabilities()
            self._apply_feature_preferences()
            if hasattr(self, "render_diagnostics"):
                self.render_diagnostics()
        except (OSError, ValueError) as exc:
            self.notify(f"Capability refresh failed: {exc}")
            return
        self.notify("Platform capability checks refreshed.")

    def open_config_folder(self):
        try:
            CONFIG_HOME.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.notify(f"Could not create the configuration folder: {exc}")
            return
        result = start_command(["xdg-open", str(CONFIG_HOME)])
        if not result.started:
            self.notify(
                "Could not open the configuration folder; check that xdg-open is installed."
            )

    def show_diagnostics(self, *_):
        try:
            report = build_report()
        except (OSError, ValueError) as exc:
            self.notify(f"Diagnostics unavailable: {exc}")
            return
        self._dialog("System diagnostics", json.dumps(report, indent=2))

    def show_status(self):
        self.show_diagnostics()

    def _dialog(self, title, content):
        dialog = self.Gtk.Dialog(
            title=title, transient_for=self.window, flags=self.Gtk.DialogFlags.MODAL
        )
        dialog.add_button("Close", self.Gtk.ResponseType.CLOSE)
        view = self.Gtk.TextView()
        view.set_editable(False)
        view.set_monospace(True)
        view.get_buffer().set_text(content)
        scroll = self.Gtk.ScrolledWindow()
        scroll.set_size_request(760, 480)
        scroll.add(view)
        dialog.get_content_area().pack_start(scroll, True, True, 8)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def copy_diagnostics(self):
        try:
            report = build_report()
            cb = self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD)
            cb.set_text(json.dumps(report, indent=2), -1)
            self.notify("Diagnostics report copied to clipboard.")
        except Exception as exc:
            self.notify(f"Could not copy diagnostics: {exc}")

    def notify(self, message, *, message_type=None):
        if getattr(self, "info_bar", None) is not None and getattr(self, "info_label", None) is not None:
            if getattr(self, "_notify_timer_id", None) is not None:
                self.GLib.source_remove(self._notify_timer_id)
                self._notify_timer_id = None
            self.info_bar.set_message_type(message_type or self.Gtk.MessageType.INFO)
            self.info_label.set_text(str(message))
            self.info_bar.show()
            self._notify_timer_id = self.GLib.timeout_add_seconds(
                4, lambda: (self.info_bar.hide(), setattr(self, "_notify_timer_id", None), False)[2]
            )
            return
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=message_type or self.Gtk.MessageType.INFO,
            buttons=self.Gtk.ButtonsType.OK,
            text=message,
        )
        dialog.run()
        dialog.destroy()
