import os

from kali_ux.cli import build_parser, main
from kali_ux.features.window_switcher.autostart import (
    AUTOSTART_FILENAME,
    autostart_desktop_path,
    disable_autostart,
    enable_autostart,
    is_autostart_enabled,
    resolve_swipeswitch_exec,
    set_autostart_enabled,
)
from kali_ux.features.window_switcher.process import SwipeSwitchProcess


def test_autostart_enable_disable_roundtrip(tmp_path):
    autostart_dir = tmp_path / "autostart"
    assert not is_autostart_enabled(autostart_dir)

    path = enable_autostart(
        autostart_dir,
        which=lambda _name: "/usr/bin/kali-ux-swipeswitch",
    )
    assert path == autostart_dir / AUTOSTART_FILENAME
    assert path.is_file()
    assert is_autostart_enabled(autostart_dir)

    content = path.read_text(encoding="utf-8")
    assert "Exec=/usr/bin/kali-ux-swipeswitch" in content
    assert "X-GNOME-Autostart-enabled=true" in content
    assert "NoDisplay=true" in content

    assert disable_autostart(autostart_dir) is True
    assert not path.exists()
    assert not is_autostart_enabled(autostart_dir)
    assert disable_autostart(autostart_dir) is False


def test_autostart_respects_hidden_and_gnome_disabled_flags(tmp_path):
    autostart_dir = tmp_path / "autostart"
    path = enable_autostart(autostart_dir, which=lambda _name: "/usr/bin/kali-ux-swipeswitch")
    assert is_autostart_enabled(autostart_dir)

    path.write_text("[Desktop Entry]\nType=Application\nHidden=true\n", encoding="utf-8")
    assert not is_autostart_enabled(autostart_dir)

    path.write_text(
        "[Desktop Entry]\nType=Application\nX-GNOME-Autostart-enabled=false\n",
        encoding="utf-8",
    )
    assert not is_autostart_enabled(autostart_dir)


def test_resolve_swipeswitch_exec_falls_back_to_python_module():
    cmd = resolve_swipeswitch_exec(which=lambda _name: None, python_executable="/usr/bin/python3")
    assert cmd == "/usr/bin/python3 -m kali_ux swipeswitch"


def test_set_autostart_enabled_toggles_state(tmp_path):
    autostart_dir = tmp_path / "autostart"
    assert set_autostart_enabled(True, autostart_dir, which=lambda _n: "/usr/bin/kali-ux-swipeswitch")
    assert is_autostart_enabled(autostart_dir)
    assert not set_autostart_enabled(False, autostart_dir)
    assert not is_autostart_enabled(autostart_dir)


def test_cli_swipeswitch_autostart_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    args = build_parser().parse_args(["swipeswitch", "--autostart", "on"])
    assert args.autostart == "on"

    assert main(["swipeswitch", "--autostart", "on"]) == 0
    assert "enabled" in capsys.readouterr().out
    assert autostart_desktop_path().is_file()

    assert main(["swipeswitch", "--autostart", "status"]) == 0
    assert "enabled" in capsys.readouterr().out

    assert main(["swipeswitch", "--autostart", "off"]) == 0
    assert "disabled" in capsys.readouterr().out
    assert not autostart_desktop_path().exists()


def test_swipeswitch_process_detects_and_cleans_stale_external_pid(tmp_path, monkeypatch):
    pid_path = tmp_path / "swipeswitch.pid"
    pid_path.write_text("999999\n", encoding="utf-8")
    manager = SwipeSwitchProcess(
        log_path=tmp_path / "swipeswitch.log",
        pid_path=pid_path,
        which=lambda _name: "/usr/bin/kali-ux-swipeswitch",
    )
    monkeypatch.setattr(SwipeSwitchProcess, "_is_swipeswitch_pid", staticmethod(lambda _pid: False))
    assert not manager.running
    assert not pid_path.exists()

    pid_path.write_text(f"{os.getpid()}\n", encoding="utf-8")
    monkeypatch.setattr(SwipeSwitchProcess, "_is_swipeswitch_pid", staticmethod(lambda _pid: True))
    assert manager.running
    assert not manager.owns_process
