from kali_ux.control_center.controller import ControlCenterController
from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.events import EventBus
from kali_ux.design.tokens import DesignTokens, build_css
from kali_ux.diagnostics.report import build_report
from kali_ux.features.window_overview.service import filter_windows, group_by_workspace
from kali_ux.features.window_peek.service import WindowPeek
from kali_ux.platform.commands import CommandResult
from kali_ux.platform.window_manager import X11WindowManager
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

    ctrl = ControlCenterController(
        model=ControlCenterModel(tmp_path / "config.json"),
        config_path=tmp_path / "config.json",
    )
    assert ctrl.is_first_run() is True
    checklist = {item.key: item.completed for item in ctrl.onboarding_checklist()}
    assert checklist == {"config": False, "x11_xfce": True, "touchpad_access": False}

    report = build_report()
    assert any("input" in hint for hint in report["remediation"])
