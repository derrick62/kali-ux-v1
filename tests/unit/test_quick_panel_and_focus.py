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
    focus_args = build_parser().parse_args(["focus", "--timer", "25"])
    assert focus_args.command == "focus"
    assert focus_args.timer == 25
    assert cli_main(["focus", "--timer", "0"]) == 2
