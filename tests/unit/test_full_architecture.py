from kali_ux.control_center.controller import ControlCenterController
from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.events import EventBus
from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.diagnostics.report import build_report
from kali_ux.features.clipboard_history.service import ClipboardHistory
from kali_ux.features.focus_tools import service as focus_service
from kali_ux.features.launcher import service as launcher_service
from kali_ux.features.layout_memory.service import LayoutMemory
from kali_ux.features.quick_panel.service import QuickPanelService
from kali_ux.features.window_overview.service import filter_windows, group_by_workspace
from kali_ux.features.window_peek.service import WindowPeek
from kali_ux.platform.commands import CommandResult
from kali_ux.platform.window_manager import WindowGeometry, X11WindowManager
from kali_ux.services.notifications import NotificationService
from kali_ux.services.shortcuts import ShortcutRegistry
from kali_ux.services.windows import WindowService


def test_event_bus_and_design_tokens():
    bus = EventBus()
    seen = []
    unsub = bus.subscribe("window.snapped", lambda ev: seen.append(ev.payload["preset"]))
    assert bus.publish("window.snapped", preset="left") == 1
    unsub()
    assert bus.publish("window.snapped", preset="right") == 0
    assert seen == ["left"]

    tokens = DesignTokens(reduced_motion=True)
    assert tokens.effective_transition_ms == 0
    css = build_css(tokens)
    assert ".kali-ux-card" in css
    assert "@theme_base_color" in css


def test_x11_window_manager_extended_queries_and_active_flag():
    def runner(argv):
        if argv == ["wmctrl", "-lpGx"]:
            return CommandResult(
                True,
                0,
                "0x00000001  0 100 0 0 800 600 term.Term host Terminal\n"
                "0x00000002  1 200 10 10 900 700 code.Code host Editor\n",
            )
        if argv == ["xprop", "-root", "_NET_ACTIVE_WINDOW"]:
            return CommandResult(True, 0, "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x2\n")
        if argv == ["wmctrl", "-d"]:
            return CommandResult(
                True,
                0,
                "0  * DG: 1920x1080  VP: 0,0  WA: 0,28 1920x1052  Main\n"
                "1  - DG: 1920x1080  VP: 0,0  WA: 0,28 1920x1052  Work\n",
            )
        if argv == ["xrandr", "--query"]:
            return CommandResult(
                True,
                0,
                "eDP-1 connected primary 1920x1080+0+0 (normal left) 309mm x 174mm\n"
                "HDMI-1 disconnected (normal left)\n",
            )
        return CommandResult(False, 1)

    service = WindowService(X11WindowManager(runner))
    windows = service.list_windows()
    assert windows is not None
    assert [w.active for w in windows] == [False, True]

    workspaces = service.list_workspaces()
    assert [(w.index, w.current, w.name) for w in workspaces] == [
        (0, True, "Main"),
        (1, False, "Work"),
    ]
    monitors = service.list_monitors()
    assert len(monitors) == 1
    assert monitors[0].name == "eDP-1" and monitors[0].primary is True


def test_shortcuts_and_notifications_respect_xfce_and_dnd():
    triggered = []
    registry = ShortcutRegistry(
        lambda argv: CommandResult(
            True,
            0,
            "/commands/custom/<Super>l  xfce4-screensaver-command --lock\n",
        )
    )
    registry.register("lock_hint", "<Super>l", "Lock", lambda: triggered.append(True))
    assert registry.trigger("lock_hint") is True
    assert triggered == [True]
    conflicts = registry.conflicts()
    assert len(conflicts) == 1
    assert conflicts[0][0].action == "lock_hint"

    sent = []
    dnd = {"active": True}
    notifier = NotificationService(
        lambda argv: sent.append(argv) or CommandResult(True, 0),
        is_dnd=lambda: dnd["active"],
    )
    assert notifier.send("Normal", "suppressed") is False
    assert notifier.send("Alert", "critical", urgency="critical") is True
    assert len(sent) == 1


def test_launcher_localization_and_frecency_ranking(tmp_path, monkeypatch):
    apps = tmp_path / ".local/share/applications"
    apps.mkdir(parents=True)
    (apps / "alpha.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Alpha Tool\n"
        "Name[fr]=Outil Alpha\n"
        "Comment=First tool\n"
        "Comment[fr]=Premier outil\n"
        "Exec=alpha\n"
        "Terminal=true\n",
        encoding="utf-8",
    )
    (apps / "beta.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Beta Tool\n"
        "Comment=Second tool\n"
        "Exec=beta\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "sys-share"))
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
    monkeypatch.setattr(launcher_service.Path, "home", lambda: tmp_path)

    launcher = launcher_service.ApplicationLauncher(
        frecency_path=tmp_path / "frecency.json"
    )
    results = launcher.search("tool")
    # Beta Tool matches "Tool", Outil Alpha has localized Name[fr]="Outil Alpha"
    alpha = next(e for e in launcher.entries if e.desktop_id == "alpha.desktop")
    beta = next(e for e in launcher.entries if e.desktop_id == "beta.desktop")
    assert alpha.name == "Outil Alpha"
    assert alpha.description == "Premier outil"
    assert alpha.terminal is True

    launcher.record_launch(beta)
    launcher.record_launch(beta)
    ranked = launcher.search("outil")
    assert ranked[0].desktop_id == "alpha.desktop"
    all_entries = launcher.search("")
    assert all_entries[0].desktop_id == "beta.desktop"
    assert len(results) >= 1


def test_clipboard_exclusions_and_pinning():
    history = ClipboardHistory(max_items=2)
    assert history.add("secret", source_class="KeePassXC") is False
    assert history.add("first") is True
    first_digest = history.search()[0].digest
    assert history.pin(first_digest, True) is True
    assert history.add("second") is True
    assert history.add("third") is True
    # Pinned "first" survives eviction of unpinned "second"
    texts = [c.text for c in history.search()]
    assert "first" in texts and "third" in texts and "second" not in texts
    history.clear(keep_pinned=True)
    assert [c.text for c in history.search()] == ["first"]


def test_quick_panel_inline_controls():
    def runner(argv):
        if argv[:2] == ["wpctl", "get-volume"]:
            return CommandResult(True, 0, "Volume: 0.65 [MUTED]\n")
        if argv == ["nmcli", "radio", "wifi"]:
            return CommandResult(True, 0, "enabled\n")
        if argv == ["brightnessctl", "-m"]:
            return CommandResult(True, 0, "intel_backlight,backlight,400,50%,800\n")
        return CommandResult(True, 0)

    panel = QuickPanelService(runner)
    st = panel.status()
    assert st.volume_percent == 65
    assert st.muted is True
    assert st.wifi_enabled is True
    assert st.brightness_percent == 50
    assert panel.toggle_mute() is True
    assert panel.set_wifi(False) is True


def test_layout_memory_scales_resolution_and_disambiguates_instances(tmp_path):
    class FakeBackend:
        def __init__(self, windows, monitors):
            self._windows = windows
            self._monitors = monitors
            self.moves = []

        def list_windows(self):
            return self._windows

        def list_monitors(self):
            return self._monitors

        def activate(self, window_id):
            return True

        def set_geometry(self, window_id, x, y, width, height):
            self.moves.append((window_id, x, y, width, height))
            return True

        def set_workspace(self, window_id, desktop):
            return True

        def snap_active(self, x, y, width, height):
            return True

    capture_backend = FakeBackend(
        [
            WindowGeometry("0x1", 0, 101, 0, 0, 500, 500, "term.Term"),
            WindowGeometry("0x2", 1, 102, 500, 0, 500, 500, "term.Term"),
        ],
        [{"name": "eDP-1", "x": 0, "y": 0, "width": 1000, "height": 1000, "primary": True}],
    )
    layout_file = tmp_path / "layouts.json"
    LayoutMemory(layout_file, capture_backend).capture("work")

    # Simulate restarted instances (new XIDs/PIDs) on a 2000x1000 display
    restore_backend = FakeBackend(
        [
            WindowGeometry("0xa", 1, 201, 0, 0, 300, 300, "term.Term"),
            WindowGeometry("0xb", 0, 202, 0, 0, 300, 300, "term.Term"),
        ],
        [{"name": "eDP-1", "x": 0, "y": 0, "width": 2000, "height": 1000, "primary": True}],
    )
    restored = LayoutMemory(layout_file, restore_backend).restore("work")
    assert restored == 2
    # Desktop 0 saved window matched 0xb; desktop 1 saved window matched 0xa, x/width scaled 2x
    assert restore_backend.moves == [
        ("0xb", 0, 0, 1000, 500),
        ("0xa", 1000, 0, 1000, 500),
    ]


def test_overview_helpers_peek_fallback_controller_and_diagnostics(tmp_path, monkeypatch):
    service = WindowService(
        X11WindowManager(
            lambda argv: (
                CommandResult(
                    True,
                    0,
                    "0x00000001 0 1 0 0 800 600 term.Term h Term\n"
                    "0x00000002 1 2 0 0 800 600 code.Code h Code\n",
                )
                if argv == ["wmctrl", "-lpGx"]
                else CommandResult(False, 1)
            )
        )
    )
    wins = service.list_windows()
    assert wins is not None
    assert len(filter_windows(wins, "code")) == 1
    assert list(group_by_workspace(wins).keys()) == [0, 1]

    fallback = WindowPeek.describe_fallback(
        minimized=True, wm_class="Code.code", reduced_motion=True
    )
    assert fallback == {"badge": "Minimized", "icon_name": "code", "motion": "none"}

    monkeypatch.setattr("kali_ux.control_center.model.detect", lambda: {"x11": True, "xfwm4": True})
    monkeypatch.setattr("kali_ux.diagnostics.report.detect", lambda: {"input_access": False})
    monkeypatch.setattr(focus_service, "DATA_HOME", tmp_path)

    ctrl = ControlCenterController(
        model=ControlCenterModel(tmp_path / "config.json"),
        config_path=tmp_path / "config.json",
    )
    assert ctrl.is_first_run() is True
    checklist = {item.key: item.completed for item in ctrl.onboarding_checklist()}
    assert checklist == {"config": False, "x11_xfce": True, "touchpad_access": False}

    report = build_report()
    assert any("input" in hint for hint in report["remediation"])
