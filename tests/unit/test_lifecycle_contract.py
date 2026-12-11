from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.lifecycle import (
    FeatureLifecycleManager,
    FeatureState,
    OnDemandLifecycleHandler,
    ProcessLifecycleHandler,
)


class FakeManagedProcess:
    def __init__(self, *, exit_code: int | None = None):
        self.running = False
        self.exit_code = exit_code
        self.starts = 0
        self.shutdowns = 0

    def start(self):
        self.starts += 1
        self.running = True
        self.exit_code = None
        return True, "started"

    def shutdown(self, timeout: float = 1.5):
        self.shutdowns += 1
        self.running = False
        self.exit_code = 0
        return 0

    def collect_exit_code(self):
        return self.exit_code


def test_five_state_summary_never_conflates_enabled_with_running():
    enabled_stopped = FeatureState(
        key="window_switcher",
        implemented=True,
        available=True,
        enabled=True,
        running=False,
        healthy=True,
    )
    assert enabled_stopped.summary_label() == "enabled"

    running_ok = FeatureState(
        key="window_switcher",
        implemented=True,
        available=True,
        enabled=True,
        running=True,
        healthy=True,
    )
    assert running_ok.summary_label() == "running"

    crashed = FeatureState(
        key="window_switcher",
        implemented=True,
        available=True,
        enabled=True,
        running=False,
        healthy=False,
        detail="exited with status 1",
    )
    assert crashed.summary_label() == "unhealthy"


def test_lifecycle_manager_enforces_start_stop_recover_and_shutdown():
    manager = FeatureLifecycleManager()
    proc = FakeManagedProcess()
    manager.register(
        "window_switcher",
        ProcessLifecycleHandler("window_switcher", proc, owner_name="control_center"),
    )
    manager.register("snap_assist", OnDemandLifecycleHandler("snap_assist"))

    # Refuses start when disabled or unavailable
    assert not manager.start("window_switcher", available=True, enabled=False).ok
    assert not manager.start("window_switcher", available=False, enabled=True).ok

    # Starts cleanly when available + enabled
    res = manager.start("window_switcher", available=True, enabled=True)
    assert res.ok is True
    assert res.state is not None
    assert res.state.running is True
    assert res.state.healthy is True
    assert res.state.owner == "control_center"

    # Simulate unexpected crash
    proc.running = False
    proc.exit_code = 2
    crashed = manager.status("window_switcher", available=True, enabled=True)
    assert crashed.running is False
    assert crashed.healthy is False
    assert "2" in crashed.detail

    # Recover restarts cleanly
    rec = manager.recover("window_switcher", available=True, enabled=True)
    assert rec.ok is True
    assert rec.state is not None
    assert rec.state.running is True
    assert rec.state.healthy is True

    # shutdown_all stops running handlers
    stopped = manager.shutdown_all()
    assert len(stopped) == 1
    assert proc.running is False


def test_control_center_model_exposes_honest_five_states(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "kali_ux.control_center.model.detect",
        lambda: {
            "x11": True,
            "gtk3": True,
            "libwnck": True,
            "libinput": True,
            "input_access": True,
            "wmctrl": True,
            "xfwm4": True,
        },
    )
    proc = FakeManagedProcess()
    model = ControlCenterModel(tmp_path / "config.json")
    model.register_lifecycle_handler(
        "window_switcher",
        ProcessLifecycleHandler("window_switcher", proc, owner_name="control_center"),
    )

    model.set_enabled("window_switcher", True)
    # Enabled does NOT imply running
    before = model.feature_state("window_switcher")
    assert before.enabled is True
    assert before.running is False

    started = model.start_feature("window_switcher")
    assert started.ok is True
    assert started.state is not None
    assert started.state.running is True

    rows = {row["key"]: row for row in model.rows()}
    assert rows["window_switcher"]["running"] is True
    assert rows["window_switcher"]["healthy"] is True
    assert rows["window_switcher"]["owner"] == "control_center"
    assert rows["snap_assist"]["running"] is False
    assert rows["snap_assist"]["owner"] == "on_demand"

    model.stop_feature("window_switcher")
    assert model.feature_state("window_switcher").running is False
