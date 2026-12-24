from __future__ import annotations

from kali_ux.platform.commands import CommandResult
import kali_ux.features.window_switcher.engine.activator as activator
from kali_ux.features.window_switcher.engine import theme


class _FakeWindow:
    def __init__(self, xid: int = 0x123456) -> None:
        self._xid = xid
        self.closed_timestamps: list[int] = []

    def get_xid(self) -> int:
        return self._xid

    def close(self, timestamp: int) -> None:
        self.closed_timestamps.append(timestamp)


def test_close_window_uses_wnck_with_nonzero_timestamp(monkeypatch) -> None:
    monkeypatch.setattr(activator, "x11_timestamp", lambda _gdk=None: 98765)
    win = _FakeWindow(0x2A00001)
    called: list[list[str]] = []

    ok = activator.close_window(
        win,
        None,
        runner=lambda cmd, **_kw: called.append(cmd),
    )

    assert ok is True
    assert win.closed_timestamps == [98765]
    assert called == []


def test_close_window_falls_back_to_wmctrl_when_timestamp_zero(monkeypatch) -> None:
    monkeypatch.setattr(activator, "x11_timestamp", lambda _gdk=None: 0)
    win = _FakeWindow(0x2A0000F)
    called: list[list[str]] = []

    def _runner(cmd, **_kw):
        called.append(cmd)
        return CommandResult(available=True, returncode=0)

    ok = activator.close_window(win, None, runner=_runner)

    assert ok is True
    assert win.closed_timestamps == []
    assert called == [["wmctrl", "-ic", hex(0x2A0000F)]]


def test_theme_css_includes_task_close_button_rules() -> None:
    for css in (theme.DARK_CSS, theme.LIGHT_CSS):
        assert "button.task-close" in css
        assert "button.task-close:hover" in css
