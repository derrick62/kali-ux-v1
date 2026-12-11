from kali_ux.cli import main as cli_main
from kali_ux.features.focus_tools import service as focus_service
from kali_ux.features.launcher import service as launcher_service
from kali_ux.features.layout_memory.service import LayoutMemory
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.platform.commands import CommandResult
from kali_ux.platform.window_manager import WindowGeometry


def test_launcher_terminal_fallback_when_gio_unavailable(tmp_path, monkeypatch):
    apps = tmp_path / ".local/share/applications"
    apps.mkdir(parents=True)
    (apps / "htop.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Htop\n"
        "Exec=htop %F\n"
        "Terminal=true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "sys"))
    monkeypatch.setattr(launcher_service.Path, "home", lambda: tmp_path)

    started = []

    def fake_start(argv):
        started.append(argv)
        if argv[0] == "gio":
            return CommandResult(False, 127)
        return CommandResult(True, 0, started=True)

    monkeypatch.setattr(launcher_service, "start_command", fake_start)
    monkeypatch.setattr(
        launcher_service.shutil,
        "which",
        lambda name: "/usr/bin/xfce4-terminal" if name == "xfce4-terminal" else None,
    )

    launcher = launcher_service.ApplicationLauncher(frecency_path=tmp_path / "frec.json")
    entry = launcher.search("htop")[0]
    assert launcher.launch(entry) is True
    assert started[-1] == ["xfce4-terminal", "-e", "htop"]


def test_quick_panel_volume_brightness_and_bluetooth():
    calls = []

    def runner(argv):
        calls.append(argv)
        if argv == ["bluetoothctl", "show"]:
            return CommandResult(True, 0, "Controller AA:BB\n\tPowered: yes\n")
        return CommandResult(True, 0)

    panel = QuickPanelService(runner)
    assert panel.set_volume(75) is True
    assert panel.set_brightness(60) is True
    assert panel.bluetooth_status() is True
    assert panel.set_bluetooth(False) is True
    assert ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "75%"] in calls
    assert ["brightnessctl", "set", "60%"] in calls
    assert ["bluetoothctl", "power", "off"] in calls


def test_quick_panel_presentation_mode_and_power_profile():
    calls = []

    def runner(argv):
        calls.append(argv)
        if argv[:2] == ["xfconf-query", "-c"] and "-s" not in argv:
            return CommandResult(True, 0, "false\n")
        if argv == ["powerprofilesctl", "get"]:
            return CommandResult(True, 0, "balanced\n")
        return CommandResult(True, 0)

    panel = QuickPanelService(runner)
    assert panel.presentation_mode_status() is False
    assert panel.set_presentation_mode(True) is True
    assert panel.cycle_power_profile() == "performance"
    assert ["powerprofilesctl", "set", "performance"] in calls


def test_focus_mode_records_timed_session_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(
        focus_service,
        "run_command",
        lambda argv: CommandResult(True, 0, "false\n") if "-s" not in argv else CommandResult(True, 0),
    )
    fm = focus_service.FocusMode(recovery_path=tmp_path / "focus.json")
    assert fm.enable(duration_minutes=25) is True
    rem = fm.remaining_seconds()
    assert rem is not None and 1400 <= rem <= 1500
    assert fm.disable() is True
    assert fm.remaining_seconds() is None


def test_focus_mode_sync_from_recovery_restores_active_session(tmp_path, monkeypatch):
    dnd = {"val": "false"}

    def fake_run(argv):
        if "-s" in argv:
            dnd["val"] = argv[-1]
            return CommandResult(True, 0)
        if argv == ["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"]:
            return CommandResult(True, 0, f"{dnd['val']}\n")
        return CommandResult(True, 0)

    monkeypatch.setattr(focus_service, "run_command", fake_run)
    rec = tmp_path / "focus.json"
    first = focus_service.FocusMode(recovery_path=rec)
    assert first.enable(duration_minutes=15) is True

    second = focus_service.FocusMode(recovery_path=rec)
    assert second.active is False
    assert second.sync_from_recovery() is True
    assert second.active is True
    assert second.duration_minutes == 15
    assert second.remaining_seconds() is not None


def test_layout_memory_snap_group_capture_and_restore(tmp_path):
    class FakeBackend:
        def __init__(self):
            self.moves = []

        def list_windows(self):
            return [
                WindowGeometry("0x1", 0, 10, 0, 28, 960, 1052, "term.Term"),
                WindowGeometry("0x2", 0, 20, 960, 28, 960, 1052, "code.Code"),
                WindowGeometry("0x3", 0, 30, 100, 100, 400, 300, "other.App"),
            ]

        def list_monitors(self):
            return []

        def activate(self, wid):
            return True

        def set_geometry(self, wid, x, y, w, h):
            self.moves.append((wid, x, y, w, h))
            return True

        def set_workspace(self, wid, d):
            return True

        def snap_active(self, x, y, w, h):
            return True

    backend = FakeBackend()
    mem = LayoutMemory(tmp_path / "layouts.json", backend)
    assert mem.capture_snap_group("coding-pair", ["0x1", "0x2"]) is True
    assert mem.snap_groups() == ["coding-pair"]
    assert mem.restore("coding-pair") == 2
    assert [m[0] for m in backend.moves] == ["0x1", "0x2"]


def test_cli_panel_clipboard_and_focus_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "kali_ux.features.quick_panel.popup.run_quick_panel_popup",
        lambda: calls.append("panel") or 0,
    )
    monkeypatch.setattr(
        "kali_ux.features.clipboard_history.popup.run_clipboard_popup",
        lambda: calls.append("clipboard") or 0,
    )
    monkeypatch.setattr(
        focus_service.FocusMode,
        "enable",
        lambda _self, duration_minutes=None: calls.append("focus_on") or True,
    )
    monkeypatch.setattr(focus_service.FocusMode, "disable", lambda _self: calls.append("focus_off") or True)
    monkeypatch.setattr(
        focus_service.FocusMode, "recover_if_needed", lambda _self: calls.append("focus_rec") or True
    )

    assert cli_main(["panel"]) == 0
    assert cli_main(["clipboard"]) == 0
    assert cli_main(["focus"]) == 0
    assert cli_main(["focus", "--off"]) == 0
    assert cli_main(["focus", "--recover"]) == 0
    assert calls == ["panel", "clipboard", "focus_on", "focus_off", "focus_rec"]
