from kali_ux.cli import build_parser, main as cli_main
from kali_ux.features.snap_assist.overlay import compute_snap_overlay_rect
from kali_ux.features.snap_assist.service import SnapService
from kali_ux.platform.commands import CommandResult
from kali_ux.platform.window_manager import X11WindowManager


def test_compute_snap_overlay_rect_places_picker_in_complementary_region():
    work_area = (0, 28, 1920, 1052)

    chosen, rect = compute_snap_overlay_rect("left", work_area)
    assert chosen == "right"
    x, y, w, h = rect
    assert x >= 960
    assert y >= 28
    assert w > 260 and h > 220

    # Quarter-tile override inside complementary presets
    chosen_q, rect_q = compute_snap_overlay_rect("left", work_area, target_preset="bottom-right")
    assert chosen_q == "bottom-right"
    assert rect_q[0] >= 960
    assert rect_q[1] >= 28 + 526

    assert compute_snap_overlay_rect("invalid", work_area) is None


def test_snap_window_unmaximizes_before_setting_geometry():
    calls = []
    manager = X11WindowManager(lambda argv: calls.append(argv) or CommandResult(True, 0))
    snap = SnapService(manager)

    assert snap.snap_window("0x1234", "right", 1920, 1080) is True
    assert calls == [
        ["wmctrl", "-ir", "0x1234", "-b", "remove,maximized_vert,maximized_horz"],
        ["xprop", "-id", "0x1234", "_NET_FRAME_EXTENTS"],
        ["xprop", "-id", "0x1234", "_GTK_FRAME_EXTENTS"],
        ["wmctrl", "-ir", "0x1234", "-e", "0,960,0,960,1080"],
    ]


def test_set_geometry_subtracts_net_frame_extents_for_exact_side_by_side_snap():
    calls = []

    def runner(argv):
        calls.append(argv)
        if argv == ["xprop", "-id", "0x1234", "_NET_FRAME_EXTENTS"]:
            return CommandResult(True, 0, "_NET_FRAME_EXTENTS(CARDINAL) = 4, 4, 28, 4\n")
        return CommandResult(True, 0)

    manager = X11WindowManager(runner)
    snap = SnapService(manager)
    assert snap.snap_window("0x1234", "left", 1920, 1052, 0, 28) is True
    # 960 - 4 - 4 = 952 client width; 1052 - 28 - 4 = 1020 client height
    assert calls[-1] == ["wmctrl", "-ir", "0x1234", "-e", "0,0,28,952,1020"]


def test_snap_active_subtracts_net_frame_extents_when_xprop_available():
    calls = []

    def runner(argv):
        calls.append(argv)
        if argv == ["xprop", "-root", "_NET_ACTIVE_WINDOW"]:
            return CommandResult(True, 0, "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x5678\n")
        if argv == ["xprop", "-id", "0x00005678", "_NET_FRAME_EXTENTS"]:
            return CommandResult(True, 0, "_NET_FRAME_EXTENTS(CARDINAL) = 2, 2, 26, 2\n")
        return CommandResult(True, 0)

    manager = X11WindowManager(runner)
    snap = SnapService(manager)
    assert snap.snap_active("right", 1920, 1052, 0, 28) is True
    assert calls[-1] == ["wmctrl", "-ir", "0x00005678", "-e", "0,960,28,956,1024"]


def test_cli_snap_subcommand_parses_and_dispatches(monkeypatch):
    args = build_parser().parse_args(["snap", "left", "--no-assist"])
    assert args.command == "snap"
    assert args.preset == "left"
    assert args.no_assist is True

    called = []
    monkeypatch.setattr(
        "kali_ux.features.snap_assist.overlay.run_snap_command",
        lambda preset, assist=True: called.append((preset, assist)) or 0,
    )
    assert cli_main(["snap", "right", "--no-assist"]) == 0
    assert called == [("right", False)]

    # Omitting preset opens SnapLayoutPicker
    args_none = build_parser().parse_args(["snap"])
    assert args_none.preset is None
    assert cli_main(["snap"]) == 0
    assert called[-1] == (None, True)


def test_order_snap_candidates_prioritizes_mru_and_non_minimized():
    from kali_ux.features.snap_assist.overlay import order_snap_candidates

    class FakeWin:
        def __init__(self, xid, minimized=False):
            self._xid = xid
            self._min = minimized

        def get_xid(self):
            return self._xid

        def is_minimized(self):
            return self._min

    w1, w2, w3, w4 = FakeWin(1), FakeWin(2, minimized=True), FakeWin(3), FakeWin(4)
    ordered = order_snap_candidates([w1, w2, w3, w4], mru_xids=[3, 2, 1])
    assert [w.get_xid() for w in ordered] == [3, 1, 4, 2]


def test_next_quarter_preset_chains_remaining_quarter():
    from kali_ux.features.snap_assist.overlay import next_quarter_preset

    assert next_quarter_preset("left", "top-right") == "bottom-right"
    assert next_quarter_preset("left", "bottom-right") == "top-right"
    assert next_quarter_preset("right", "top-left") == "bottom-left"
    assert next_quarter_preset("left", "right") is None
