from kali_ux.cli import build_parser, main as cli_main
from kali_ux.features.focus_tools import service as focus_service
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.platform.commands import CommandResult


def test_quick_panel_inline_controls():
    calls = []

    def runner(argv):
        calls.append(argv)
        if argv == ["pactl", "get-sink-volume", "@DEFAULT_SINK@"]:
            return CommandResult(True, 0, "Volume: front-left: 32768 /  50% / -18.0 dB")
        if argv == ["pactl", "get-sink-mute", "@DEFAULT_SINK@"]:
            return CommandResult(True, 0, "Mute: no")
        if argv[0] == "pactl":
            return CommandResult(True, 0, "")
        return CommandResult(False, 1)

    panel = QuickPanelService(runner)
    st = panel.status()
    assert st.volume_percent == 50
    assert st.muted is False
    assert panel.set_volume(75) is True
    assert panel.toggle_mute() is True
    assert ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "75%"] in calls
    assert ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"] in calls


def test_focus_mode_enable_sync_and_recovery(tmp_path, monkeypatch):
    state = {"dnd": "false"}

    def runner(argv):
        if argv == ["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"]:
            return CommandResult(True, 0, f"{state['dnd']}\n")
        if "-s" in argv:
            state["dnd"] = argv[argv.index("-s") + 1]
            return CommandResult(True, 0, "")
        return CommandResult(False, 1)

    monkeypatch.setattr(focus_service, "run_command", runner)
    recovery_file = tmp_path / "focus_recovery.json"
    fm = focus_service.FocusMode(recovery_path=recovery_file)
    assert fm.enable(duration_minutes=25) is True
    assert state["dnd"] == "true"
    assert recovery_file.is_file()
    assert fm.remaining_seconds() is not None

    fm2 = focus_service.FocusMode(recovery_path=recovery_file)
    assert fm2.sync_from_recovery() is True
    assert fm2.active is True
    assert fm2.disable() is True
    assert state["dnd"] == "false"
    assert not recovery_file.exists()


def test_cli_panel_and_focus_subcommands():
    assert build_parser().parse_args(["panel"]).command == "panel"
    focus_args = build_parser().parse_args(["focus", "--timer", "25", "--session", "abc123"])
    assert focus_args.command == "focus"
    assert focus_args.timer == 25
    assert focus_args.session == "abc123"
    assert cli_main(["focus", "--timer", "0"]) == 2


def test_focus_disable_if_session_prevents_stale_timer_race(tmp_path, monkeypatch):
    state = {"dnd": "false"}

    def runner(argv):
        if argv == ["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"]:
            return CommandResult(True, 0, f"{state['dnd']}\n")
        if "-s" in argv:
            state["dnd"] = argv[argv.index("-s") + 1]
            return CommandResult(True, 0, "")
        return CommandResult(False, 1)

    monkeypatch.setattr(focus_service, "run_command", runner)
    recovery_file = tmp_path / "focus_recovery.json"

    fm = focus_service.FocusMode(recovery_path=recovery_file)
    assert fm.enable(duration_minutes=25) is True
    old_session = fm.session_id
    assert old_session is not None
    assert fm.disable() is True

    # Start a second session; the old session token must not disable it
    assert fm.enable(duration_minutes=45) is True
    new_session = fm.session_id
    assert new_session != old_session

    stale = focus_service.FocusMode(recovery_path=recovery_file)
    assert stale.disable_if_session(old_session) is False
    assert state["dnd"] == "true"

    # Matching session token disables cleanly
    assert stale.disable_if_session(new_session) is True
    assert state["dnd"] == "false"


def test_spawn_focus_timer_passes_session_token(monkeypatch):
    launched = []

    def fake_popen(argv, **kwargs):
        launched.append((argv, kwargs))
        return object()

    monkeypatch.setattr(focus_service.shutil, "which", lambda _n: "/usr/bin/kali-ux")
    monkeypatch.setattr(focus_service.subprocess, "Popen", fake_popen)
    assert focus_service.spawn_focus_timer(25, "tok999") is True
    assert launched[0][0] == ["/usr/bin/kali-ux", "focus", "--timer", "25", "--session", "tok999"]
    assert launched[0][1]["start_new_session"] is True


def test_panel_tray_cli_and_autostart(tmp_path):
    from kali_ux.features.quick_panel.autostart import (
        QuickPanelTrayProcess,
        is_panel_tray_autostart_enabled,
        panel_tray_autostart_desktop_path,
        set_panel_tray_autostart_enabled,
    )

    tray_args = build_parser().parse_args(["panel", "--tray"])
    assert tray_args.command == "panel"
    assert tray_args.tray is True

    autostart_dir = tmp_path / "autostart"
    assert not is_panel_tray_autostart_enabled(autostart_dir)
    assert set_panel_tray_autostart_enabled(
        True, autostart_dir, which=lambda _n: "/usr/bin/kali-ux"
    )
    assert is_panel_tray_autostart_enabled(autostart_dir)
    text = panel_tray_autostart_desktop_path(autostart_dir).read_text(encoding="utf-8")
    assert "Exec=/usr/bin/kali-ux panel --tray" in text
    assert not set_panel_tray_autostart_enabled(False, autostart_dir)
    assert not is_panel_tray_autostart_enabled(autostart_dir)

    calls = []

    class FakeProc:
        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    proc = QuickPanelTrayProcess(
        log_path=tmp_path / "tray.log",
        popen=lambda argv, **_kw: calls.append(argv) or FakeProc(),
        which=lambda _n: "/usr/bin/kali-ux",
    )
    started, _msg = proc.start()
    assert started is True
    assert proc.running is True
    assert calls[0] == ["/usr/bin/kali-ux", "panel", "--tray"]
    assert proc.stop() is True
