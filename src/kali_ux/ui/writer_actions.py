"""Kali UX Writer control-center integration actions mixin for KaliUXWindow."""

from __future__ import annotations

from kali_ux.core.config import save_config
from kali_ux.features.writer.integration import (
    is_kali_ux_writer_default,
    launch_writer_detached,
    set_writer_file_associations,
)


class WriterActionsMixin:
    """Handles launching Writer and toggling reversible document file associations."""

    def launch_writer(self):
        ok, err = launch_writer_detached()
        if ok:
            self.notify("Launched Kali UX Writer.")
        else:
            self.notify(f"Could not launch Kali UX Writer: {err}", self.Gtk.MessageType.ERROR)

    def toggle_writer_associations(self, switch):
        if getattr(self, "_updating_writer_assoc", False):
            return
        want = bool(switch.get_active())
        currently = is_kali_ux_writer_default()
        if want == currently:
            return
        writer_cfg = self.config.setdefault("features", {}).setdefault("writer", {})
        prev = writer_cfg.get("previous_document_handlers")
        ok, msg, recorded = set_writer_file_associations(want, previous_defaults=prev)
        if ok:
            if want and recorded:
                writer_cfg["previous_document_handlers"] = recorded
                save_config(self.config, self.model.config_path)
            self._set_writer_assoc_pill(want)
            self.notify(msg)
        else:
            self._updating_writer_assoc = True
            try:
                switch.set_active(currently)
            finally:
                self._updating_writer_assoc = False
            self.notify(msg, self.Gtk.MessageType.ERROR)

    def _set_writer_assoc_pill(self, is_default: bool):
        pill = getattr(self, "writer_assoc_pill", None)
        if pill is None:
            return
        self._update_pill(
            pill,
            "Kali UX Writer" if is_default else "System default",
            "running" if is_default else "stopped",
        )
