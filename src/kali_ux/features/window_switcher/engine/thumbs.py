"""Best-effort X11 window previews using GDK foreign-window support.

Previews are local, on-demand snapshots held only in memory. Obscured, unmapped,
minimized (without a prior cached snapshot), protected, or destroyed windows fall
back to their application icon. Capture failures never block window switching.
"""

from __future__ import annotations

import logging
import time
from collections import OrderedDict

log = logging.getLogger(__name__)

_CACHE_TTL_SEC = 2.0
_CACHE_MAX_ITEMS = 64
_THUMB_CACHE: OrderedDict[tuple[int, int, int], tuple[float, object]] = OrderedDict()


def clear_thumbnail_cache(xid: int | None = None) -> None:
    """Clear all cached thumbnails or those belonging to *xid*."""
    if xid is None:
        _THUMB_CACHE.clear()
        return
    for key in [k for k in _THUMB_CACHE if k[0] == xid]:
        _THUMB_CACHE.pop(key, None)


def _is_blank_pixbuf(pixbuf) -> bool:
    """Return True if a real GdkPixbuf appears solid-black or fully transparent."""
    if not (
        hasattr(pixbuf, "get_pixels")
        and hasattr(pixbuf, "get_rowstride")
        and hasattr(pixbuf, "get_n_channels")
    ):
        return False
    try:
        w = int(pixbuf.get_width())
        h = int(pixbuf.get_height())
        if w <= 0 or h <= 0:
            return True
        n_ch = int(pixbuf.get_n_channels())
        stride = int(pixbuf.get_rowstride())
        pixels = pixbuf.get_pixels()
        has_alpha = bool(getattr(pixbuf, "get_has_alpha", lambda: False)())
        if not pixels or n_ch < 3:
            return False

        samples = []
        any_visible = False
        for gy in range(4):
            py = min(h - 1, (gy * h) // 4 + h // 8)
            for gx in range(4):
                px = min(w - 1, (gx * w) // 4 + w // 8)
                offset = py * stride + px * n_ch
                if offset + n_ch > len(pixels):
                    continue
                r, g, b = pixels[offset], pixels[offset + 1], pixels[offset + 2]
                a = pixels[offset + 3] if has_alpha and n_ch >= 4 else 255
                if a > 8:
                    any_visible = True
                samples.append((r, g, b))
        if not samples or not any_visible:
            return True
        # Reject solid-black frames (common when XGetImage reads an unmapped/redirected window)
        return all(r <= 2 and g <= 2 and b <= 2 for r, g, b in samples)
    except Exception:
        return False


def _cache_get(key: tuple[int, int, int], *, allow_stale: bool = False):
    entry = _THUMB_CACHE.get(key)
    if entry is None:
        return None
    ts, pixbuf = entry
    if not allow_stale and (time.monotonic() - ts) > _CACHE_TTL_SEC:
        return None
    _THUMB_CACHE.move_to_end(key)
    return pixbuf


def _cache_put(key: tuple[int, int, int], pixbuf) -> None:
    _THUMB_CACHE[key] = (time.monotonic(), pixbuf)
    _THUMB_CACHE.move_to_end(key)
    while len(_THUMB_CACHE) > _CACHE_MAX_ITEMS:
        _THUMB_CACHE.popitem(last=False)


def capture_thumbnail(
    window,
    Gdk,
    max_width: int = 420,
    max_height: int = 236,
    *,
    use_cache: bool = True,
):
    """Return an aspect-preserving GdkPixbuf snapshot for a Wnck window."""
    try:
        import gi

        gi.require_version("GdkX11", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GdkX11

        xid = int(window.get_xid())
        if xid <= 0:
            return None
        cache_key = (xid, int(max_width), int(max_height))

        if window.is_minimized():
            return _cache_get(cache_key, allow_stale=True) if use_cache else None

        if use_cache:
            cached = _cache_get(cache_key, allow_stale=False)
            if cached is not None:
                return cached

        display = Gdk.Display.get_default()
        if display is None:
            return None

        trap_push = getattr(display, "error_trap_push", None)
        trap_pop = getattr(display, "error_trap_pop_ignored", None)
        if callable(trap_push):
            trap_push()
        try:
            foreign = GdkX11.X11Window.foreign_new_for_display(display, xid)
            if foreign is None:
                return _cache_get(cache_key, allow_stale=True) if use_cache else None
            is_viewable = getattr(foreign, "is_viewable", None)
            if callable(is_viewable) and not is_viewable():
                return _cache_get(cache_key, allow_stale=True) if use_cache else None
            width, height = int(foreign.get_width()), int(foreign.get_height())
            if width < 48 or height < 36:
                return None
            pixbuf = Gdk.pixbuf_get_from_window(foreign, 0, 0, width, height)
        finally:
            if callable(trap_pop):
                trap_pop()

        if pixbuf is None or _is_blank_pixbuf(pixbuf):
            return _cache_get(cache_key, allow_stale=True) if use_cache else None

        scale = min(max_width / width, max_height / height)
        target_width = max(1, int(width * scale))
        target_height = max(1, int(height * scale))
        if target_width != width or target_height != height:
            interp = getattr(
                GdkPixbuf.InterpType,
                "HYPER",
                getattr(GdkPixbuf.InterpType, "BILINEAR", 2),
            )
            pixbuf = pixbuf.scale_simple(target_width, target_height, interp)
        if pixbuf is not None and use_cache:
            _cache_put(cache_key, pixbuf)
        return pixbuf
    except Exception as exc:
        log.debug("Preview unavailable for window %s: %s", _safe_xid(window), exc)
        return None


def _safe_xid(window):
    try:
        return int(window.get_xid())
    except Exception:
        return "unknown"
