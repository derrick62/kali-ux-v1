"""Kali UX Files control-center integration actions mixin for KaliUXWindow."""

from __future__ import annotations

from kali_ux.core.config import save_config
from kali_ux.features.files.integration import (
    get_default_file_manager,
    is_kali_ux_default_file_manager,
    is_super_e_bound_to_files,
    launch_files_detached,
    set_default_file_manager,
    set_super_e_shortcut,
)


class FilesActionsMixin:
    """Handles launching Files and toggling default file manager, Super+E, and Home recents."""

    def launch_files(self):
        ok, err = launch_files_detached()
        if ok:
            self.notify("Launched Kali UX Files.")
        else:
            self.notify(f"Could not launch Kali UX Files: {err}", self.Gtk.MessageType.ERROR)

    def toggle_files_default_manager(self, switch):
        if getattr(self, "_updating_files_default", False):
            return
        want = bool(switch.get_active())
        currently = is_kali_ux_default_file_manager()
        if want == currently:
            return
        files_cfg = self.config.setdefault("features", {}).setdefault("files", {})
        prev = files_cfg.get("previous_default_file_manager")
        ok, msg, recorded = set_default_file_manager(want, previous_default=prev)
        if ok:
            if want and recorded:
                files_cfg["previous_default_file_manager"] = recorded
                save_config(self.config)
            self._set_files_default_pill(want)
            self.notify(msg)
        else:
            self._updating_files_default = True
            try:
                switch.set_active(currently)
            finally:
                self._updating_files_default = False
            self.notify(msg, self.Gtk.MessageType.ERROR)

    def _set_files_default_pill(self, is_default: bool):
        pill = getattr(self, "files_default_pill", None)
        if pill is None:
            return
        current = get_default_file_manager() or "thunar.desktop"
        self._update_pill(
            pill,
            "Kali UX Files" if is_default else current,
            "running" if is_default else "stopped",
        )

    def toggle_files_super_e(self, switch):
        if getattr(self, "_updating_files_super_e", False):
            return
        want = bool(switch.get_active())
        currently = is_super_e_bound_to_files()
        if want == currently:
            return
        files_cfg = self.config.setdefault("features", {}).setdefault("files", {})
        prev = files_cfg.get("previous_super_e_command")
        ok, msg, recorded = set_super_e_shortcut(want, previous_command=prev)
        if ok:
            if want and recorded:
                files_cfg["previous_super_e_command"] = recorded
                save_config(self.config)
            self._set_files_super_e_pill(want)
            self.notify(msg)
        else:
            self._updating_files_super_e = True
            try:
                switch.set_active(currently)
            finally:
                self._updating_files_super_e = False
            self.notify(msg, self.Gtk.MessageType.ERROR)

    def _set_files_super_e_pill(self, bound: bool):
        pill = getattr(self, "files_super_e_pill", None)
        if pill is None:
            return
        self._update_pill(
            pill,
            "Bound" if bound else "Not bound",
            "running" if bound else "stopped",
        )

    def toggle_files_recent_on_home(self, switch):
        show = bool(switch.get_active())
        files_cfg = self.config.setdefault("features", {}).setdefault("files", {})
        files_cfg["show_recent_on_home"] = show
        try:
            save_config(self.config, self.model.config_path)
        except Exception:
            pass
        self.notify(
            "Recent files will be shown on Kali UX Files Home."
            if show
            else "Recent files hidden on Kali UX Files Home."
        )
