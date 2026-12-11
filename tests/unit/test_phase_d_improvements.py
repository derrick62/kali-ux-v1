from kali_ux.core.lifecycle import FeatureLifecycleManager
from kali_ux.features.focus_tools import service as focus_service
from kali_ux.features.snap_assist.service import SnapService
from kali_ux.features.window_switcher.engine import activator
from kali_ux.platform.commands import CommandResult
from kali_ux.platform.window_manager import WindowGeometry


class FakeWindowBackend:
    def __init__(self, windows):
        self.windows = list(windows)
        self.calls = []

    def list_windows(self):
        return list(self.windows)

    def activate(self, window_id: str) -> bool:
        return True

    def set_geometry(self, window_id: str, x: int, y: int, width: int, height: int) -> bool:
        self.calls.append(("set_geometry", window_id, x, y, width, height))
        return True

    def set_workspace(self, window_id: str, desktop: int) -> bool:
        return True

    def snap_active(self, x: int, y: int, width: int, height: int) -> bool:
        self.calls.append(("snap_active", x, y, width, height))
        return True


def test_focus_mode_persists_and_recovers_after_unclean_exit(tmp_path, monkeypatch):
    dnd_state = {"value": "false"}
    commands = []

    def fake_run(argv):
        commands.append(argv)
        if argv == ["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"]:
            if dnd_state["value"] is None:
                return CommandResult(True, 1, "", "Property does not exist")
            return CommandResult(True, 0, f"{dnd_state['value']}\n")
        if "-s" in argv:
            dnd_state["value"] = argv[-1]
            return CommandResult(True, 0)
        if "-r" in argv:
            dnd_state["value"] = None
            return CommandResult(True, 0)
        return CommandResult(False, 1)

    monkeypatch.setattr(focus_service, "run_command", fake_run)
    recovery_file = tmp_path / "focus_recovery.json"

    # Session 1 enables DND and "crashes" without calling disable()
    first = focus_service.FocusMode(recovery_path=recovery_file)
    assert first.enable() is True
    assert dnd_state["value"] == "true"
    assert recovery_file.exists()
    assert recovery_file.stat().st_mode & 0o777 == 0o600

    # Session 2 detects pending recovery and restores previous value
    second = focus_service.FocusMode(recovery_path=recovery_file)
    assert second.has_pending_recovery() is True

    manager = FeatureLifecycleManager()
    manager.register("focus_tools", focus_service.FocusLifecycleHandler(second))
    status = manager.status("focus_tools", available=True, enabled=True)
    assert status.running is False
    assert status.healthy is False
    assert "recovery" in status.detail

    recovered = manager.recover("focus_tools", available=True, enabled=True)
    assert recovered.ok is True
    assert dnd_state["value"] == "false"
    assert not recovery_file.exists()
    assert second.has_pending_recovery() is False


def test_snap_service_suggests_complementary_presets_and_snaps_target_window():
    backend = FakeWindowBackend(
        [
            WindowGeometry("0x1", 0, 100, 0, 0, 800, 600, "term.Term"),
            WindowGeometry("0x2", 0, 200, 50, 50, 800, 600, "code.Code"),
            WindowGeometry("0x3", 1, 300, 0, 0, 800, 600, "notes.Notes"),
        ]
    )
    snap = SnapService(backend)

    presets, candidates = snap.suggest_complementary(
        "left", exclude_window_id="0x1", desktop=0
    )
    assert presets == ("right", "top-right", "bottom-right")
    assert [w.window_id for w in candidates] == ["0x2"]

    assert snap.snap_window("0x2", "right", 1920, 1080) is True
    assert backend.calls[-1] == ("set_geometry", "0x2", 960, 0, 960, 1080)


def test_activate_window_prefers_nonzero_timestamp_and_wmctrl_over_zero(monkeypatch):
    class FakeWindow:
        def __init__(self):
            self.activated_with = []
            self.unminimized_with = []

        def is_minimized(self):
            return True

        def unminimize(self, ts):
            self.unminimized_with.append(ts)

        def activate(self, ts):
            self.activated_with.append(ts)

        def get_xid(self):
            return 0x1234

    class FakeGdk:
        CURRENT_TIME = 0

    win = FakeWindow()
    monkeypatch.setattr(activator, "x11_timestamp", lambda _gdk=None: 987654)
    assert activator.activate_window(win, FakeGdk) is True
    assert win.unminimized_with == [987654]
    assert win.activated_with == [987654]

    # When timestamp is 0, wmctrl fallback runs before Wnck CURRENT_TIME
    win2 = FakeWindow()
    wmctrl_calls = []
    monkeypatch.setattr(activator, "x11_timestamp", lambda _gdk=None: 0)
    monkeypatch.setattr(
        activator.X11WindowManager,
        "activate",
        lambda _self, wid: wmctrl_calls.append(wid) or True,
    )
    assert activator.activate_window(win2, FakeGdk) is True
    assert wmctrl_calls == ["0x1234"]
    assert win2.activated_with == []
