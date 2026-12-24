import sys
from types import ModuleType, SimpleNamespace

from kali_ux.features.window_peek.service import WindowPeek


class FakePixbuf:
    def __init__(self, width=1000, height=500):
        self.width = width
        self.height = height

    def get_width(self):
        return self.width

    def get_height(self):
        return self.height

    def scale_simple(self, width, height, interpolation):
        return (width, height, interpolation)


class FakeWindow:
    def is_minimized(self):
        return False

    def get_xid(self):
        return 123


def install_fake_gi(monkeypatch, *, minimized=False, pixbuf=None):
    gi = ModuleType("gi")
    gi.require_version = lambda *_args: None
    repository = ModuleType("gi.repository")
    native = SimpleNamespace(get_width=lambda: 1000, get_height=lambda: 500)
    display = object()
    gdk = SimpleNamespace(
        Display=SimpleNamespace(get_default=lambda: display),
        pixbuf_get_from_window=lambda *_args: pixbuf or FakePixbuf(),
    )
    gdkx11 = SimpleNamespace(
        X11Window=SimpleNamespace(
            foreign_new_for_display=lambda _display, xid: native if xid == 123 else None
        )
    )
    gdkpixbuf = SimpleNamespace(InterpType=SimpleNamespace(BILINEAR=7))
    repository.Gdk = gdk
    repository.GdkX11 = gdkx11
    repository.GdkPixbuf = gdkpixbuf
    gi.repository = repository
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)

    window = FakeWindow()
    window.is_minimized = lambda: minimized
    return window


def test_window_peek_captures_and_scales_x11_thumbnail(monkeypatch):
    from kali_ux.features.window_switcher.engine.thumbs import clear_thumbnail_cache

    clear_thumbnail_cache()
    window = install_fake_gi(monkeypatch)
    result = WindowPeek().capture_pixbuf(window)
    assert result == (420, 210, 7)


def test_window_peek_skips_minimized_windows(monkeypatch):
    from kali_ux.features.window_switcher.engine.thumbs import clear_thumbnail_cache

    clear_thumbnail_cache()
    window = install_fake_gi(monkeypatch, minimized=True)
    assert WindowPeek().capture_pixbuf(window) is None


def test_thumbs_rejects_blank_frames_and_reuses_cache_when_minimized(monkeypatch):
    from kali_ux.features.window_switcher.engine.thumbs import (
        _is_blank_pixbuf,
        capture_thumbnail,
        clear_thumbnail_cache,
    )

    clear_thumbnail_cache()

    class PixelPixbuf(FakePixbuf):
        def __init__(self, rgba_bytes, width=100, height=100):
            super().__init__(width, height)
            self._data = bytes(rgba_bytes) * (width * height)

        def get_n_channels(self):
            return 4

        def get_rowstride(self):
            return self.width * 4

        def get_pixels(self):
            return self._data

        def get_has_alpha(self):
            return True

    black = PixelPixbuf((0, 0, 0, 255))
    transparent = PixelPixbuf((255, 255, 255, 0))
    content = PixelPixbuf((40, 120, 200, 255))
    assert _is_blank_pixbuf(black) is True
    assert _is_blank_pixbuf(transparent) is True
    assert _is_blank_pixbuf(content) is False

    # Capture once while active -> cached; then minimize -> reuses cached frame
    traps = []
    window = install_fake_gi(monkeypatch, minimized=False, pixbuf=content)
    import sys

    gdk = sys.modules["gi.repository"].Gdk
    gdk.Display.get_default = lambda: SimpleNamespace(
        error_trap_push=lambda: traps.append("push"),
        error_trap_pop_ignored=lambda: traps.append("pop"),
    )
    sys.modules["gi.repository"].GdkPixbuf.InterpType.HYPER = 9

    first = capture_thumbnail(window, gdk)
    assert first == (420, 210, 9)
    assert traps == ["push", "pop"]

    window.is_minimized = lambda: True
    cached = capture_thumbnail(window, gdk)
    assert cached == (420, 210, 9)
