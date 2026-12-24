"""Window activation with X11 server timestamp resolution and wmctrl fallback."""

from __future__ import annotations

import logging

from kali_ux.platform.commands import run_command
from kali_ux.platform.window_manager import X11WindowManager

log = logging.getLogger(__name__)


def x11_timestamp(Gdk=None) -> int:
    """Return a non-zero X11 server timestamp when running under GdkX11/GTK3."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk

        event_time = int(Gtk.get_current_event_time() or 0)
        if event_time > 0:
            return event_time
    except Exception:
        pass
    try:
        import gi

        gi.require_version("GdkX11", "3.0")
        from gi.repository import GdkX11

        screen = Gdk.Screen.get_default() if Gdk is not None else None
        root = screen.get_root_window() if screen is not None else None
        if root is not None:
            server_time = int(GdkX11.x11_get_server_time(root) or 0)
            if server_time > 0:
                return server_time
    except Exception:
        pass
    return 0


def activate_window(window, Gdk, logger=None):
    logger = logger or log
    timestamp = x11_timestamp(Gdk)
    if timestamp > 0:
        try:
            if window.is_minimized():
                window.unminimize(timestamp)
            window.activate(timestamp)
            return True
        except Exception as exc:
            logger.warning("Wnck activation failed: %s", exc)
    try:
        if X11WindowManager().activate(hex(int(window.get_xid()))):
            return True
    except Exception as fallback_exc:
        logger.error("wmctrl fallback failed: %s", fallback_exc)
    if timestamp == 0:
        try:
            fallback_ts = int(getattr(Gdk, "CURRENT_TIME", 0))
            if window.is_minimized():
                window.unminimize(fallback_ts)
            window.activate(fallback_ts)
            return True
        except Exception as exc:
            logger.warning("Wnck CURRENT_TIME fallback failed: %s", exc)
    return False


def close_window(window, Gdk=None, *, runner=None, logger=None) -> bool:
    """Close a Wnck window using X11 server timestamp, falling back to wmctrl -ic."""
    logger = logger or log
    timestamp = x11_timestamp(Gdk)
    if timestamp > 0:
        try:
            window.close(timestamp)
            return True
        except Exception as exc:
            logger.warning("Wnck close failed: %s", exc)
    try:
        exec_cmd = runner or run_command
        res = exec_cmd(["wmctrl", "-ic", hex(int(window.get_xid()))])
        if res.available and res.returncode == 0:
            return True
    except Exception as fallback_exc:
        logger.error("wmctrl close fallback failed: %s", fallback_exc)
    if timestamp == 0:
        try:
            fallback_ts = int(getattr(Gdk, "CURRENT_TIME", 0)) if Gdk is not None else 0
            window.close(fallback_ts)
            return True
        except Exception as exc:
            logger.warning("Wnck CURRENT_TIME close fallback failed: %s", exc)
    return False
