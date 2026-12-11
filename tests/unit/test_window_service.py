from kali_ux.platform.window_manager import WindowGeometry
from kali_ux.services.windows import (
    MonitorInfo,
    WindowInfo,
    WindowService,
    WorkArea,
    WorkspaceInfo,
)


class FakeBackend:
    def __init__(self, windows=None):
        self.windows = list(windows or [])
        self.calls = []

    def list_windows(self):
        return list(self.windows)

    def activate(self, window_id: str) -> bool:
        self.calls.append(("activate", window_id))
        return any(w.window_id == window_id for w in self.windows)

    def set_geometry(self, window_id: str, x: int, y: int, width: int, height: int) -> bool:
        self.calls.append(("set_geometry", window_id, x, y, width, height))
        return True

    def set_workspace(self, window_id: str, desktop: int) -> bool:
        self.calls.append(("set_workspace", window_id, desktop))
        return True

    def snap_active(self, x: int, y: int, width: int, height: int) -> bool:
        self.calls.append(("snap_active", x, y, width, height))
        return True


class ExtendedFakeBackend(FakeBackend):
    def list_workspaces(self):
        return [WorkspaceInfo(0, "Main", current=True), WorkspaceInfo(1, "Work")]

    def list_monitors(self):
        return [
            MonitorInfo(
                name="eDP-1",
                x=0,
                y=0,
                width=1920,
                height=1080,
                work_area=WorkArea(0, 28, 1920, 1052),
                primary=True,
            )
        ]


def test_window_service_discovers_and_verifies_identity():
    backend = FakeBackend(
        [
            WindowGeometry("0x1001", 0, 4242, 10, 20, 800, 600, "xfce4-terminal.Xfce4-terminal"),
            WindowGeometry("0x1002", 1, 5151, 50, 60, 900, 700, "firefox.Firefox"),
        ]
    )
    service = WindowService(backend)

    windows = service.list_windows()
    assert len(windows) == 2
    assert isinstance(windows[0], WindowInfo)
    assert windows[0].identity.pid == 4242

    assert service.verify_identity("0x1001", pid=4242, wm_class="xfce4-terminal.Xfce4-terminal")
    assert service.verify_identity("0x1001", pid=9999) is None
    assert service.verify_identity("0x1001", wm_class="other.App") is None
    assert service.verify_identity("0x9999") is None


def test_window_service_routes_activation_geometry_and_state_queries():
    backend = FakeBackend([WindowGeometry("0x2001", 2, 100, 0, 0, 640, 480, "code.Code")])
    service = WindowService(backend)

    assert service.is_available() is True
    assert service.activate("0x2001") is True
    assert service.set_workspace("0x2001", 1) is True
    assert service.set_geometry("0x2001", 10, 20, 800, 600) is True
    assert service.snap_active(0, 0, 960, 1080) is True
    assert service.window_state("0x2001") == {
        "active": False,
        "minimized": False,
        "maximized": False,
    }
    assert service.window_state("0x0000") is None
    assert [w.index for w in service.list_workspaces()] == [2]


def test_window_service_uses_optional_workspace_and_monitor_providers():
    service = WindowService(ExtendedFakeBackend([]))
    workspaces = service.list_workspaces()
    monitors = service.list_monitors()

    assert [w.name for w in workspaces] == ["Main", "Work"]
    assert len(monitors) == 1
    assert service.work_area(0) == WorkArea(0, 28, 1920, 1052)
    assert service.work_area(3) is None
