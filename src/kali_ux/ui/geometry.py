"""Multi-monitor window geometry persistence and lifecycle event handlers for KaliUXWindow."""

from __future__ import annotations

from kali_ux.core.config import save_config
from kali_ux.features.snap_assist.autostart import is_snap_autostart_enabled
from kali_ux.ui.window_state import (
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    MIN_HEIGHT,
    MIN_WIDTH,
    clamp_geometry_to_workareas,
    parse_window_geometry,
    update_window_geometry_config,
)


class WindowGeometryMixin:
    """Handles monitor workareas, geometry save/restore, and window close/destroy events."""

    def _monitor_workareas(self):
        workareas = []
        display = self.Gdk.Display.get_default()
        if display is None:
            return workareas
        n_monitors = display.get_n_monitors() if hasattr(display, "get_n_monitors") else 0
        for idx in range(n_monitors):
            mon = display.get_monitor(idx)
            if mon is None:
                continue
            wa = mon.get_workarea()
            workareas.append((int(wa.x), int(wa.y), int(wa.width), int(wa.height)))
        return workareas

    def _restore_window_geometry(self):
        saved = parse_window_geometry(self.config)
        if saved is None:
            self.window.set_default_size(DEFAULT_WIDTH, DEFAULT_HEIGHT)
            self.window.set_position(self.Gtk.WindowPosition.CENTER)
            return
        clamped = clamp_geometry_to_workareas(saved, self._monitor_workareas())
        self._window_maximized = bool(clamped["maximized"])
        self._last_normal_geometry = (
            clamped["x"],
            clamped["y"],
            clamped["width"],
            clamped["height"],
        )
        self.window.set_position(self.Gtk.WindowPosition.NONE)
        self.window.set_default_size(clamped["width"], clamped["height"])
        self.window.resize(clamped["width"], clamped["height"])
        if clamped["x"] is not None and clamped["y"] is not None:
            self.window.move(clamped["x"], clamped["y"])
        else:
            self.window.set_position(self.Gtk.WindowPosition.CENTER)
        if clamped["maximized"]:
            self.window.maximize()

    def _finish_geometry_restore(self):
        if (
            not self._window_maximized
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

    def _on_window_state(self, _widget, event):
        self._window_maximized = bool(
            event.new_window_state & self.Gdk.WindowState.MAXIMIZED
        )
        if not self._restoring_geometry:
            self._schedule_geometry_save()
        return False

    def _on_window_configure(self, _widget, _event):
        if self._restoring_geometry or self._window_maximized:
            return False
        try:
            x, y = self.window.get_position()
            w, h = self.window.get_size()
        except Exception:
            return False
        if w >= MIN_WIDTH and h >= MIN_HEIGHT:
            self._last_normal_geometry = (int(x), int(y), int(w), int(h))
            self._schedule_geometry_save()
        return False

    def _schedule_geometry_save(self):
        if self._geometry_save_timer_id is not None:
            self.GLib.source_remove(self._geometry_save_timer_id)
        self._geometry_save_timer_id = self.GLib.timeout_add(
            400, self._flush_debounced_geometry_save
        )

    def _flush_debounced_geometry_save(self):
        self._geometry_save_timer_id = None
        self._save_window_geometry()
        return False

    def _save_window_geometry(self, *, capture_live: bool = True):
        if self._geometry_save_timer_id is not None:
            self.GLib.source_remove(self._geometry_save_timer_id)
            self._geometry_save_timer_id = None
        if capture_live and not self._window_maximized:
            try:
                x, y = self.window.get_position()
                w, h = self.window.get_size()
                if w >= MIN_WIDTH and h >= MIN_HEIGHT:
                    self._last_normal_geometry = (int(x), int(y), int(w), int(h))
            except Exception:
                pass
        if self._last_normal_geometry is None:
            return
        x, y, w, h = self._last_normal_geometry
        update_window_geometry_config(
            self.config,
            x=x,
            y=y,
            width=w,
            height=h,
            maximized=self._window_maximized,
        )
        try:
            save_config(self.config, self.model.config_path)
        except Exception:
            pass

    def _on_delete_event(self, *_args):
        self._restoring_geometry = False
        self._save_window_geometry(capture_live=True)
        return False

    def _on_destroy(self, *_args):
        self._save_window_geometry(capture_live=False)
        self._stop_swipeswitch_on_exit()
        if self.snap_watcher_process.owns_process and not is_snap_autostart_enabled():
            self.snap_watcher_process.stop()
        self.Gtk.main_quit()
