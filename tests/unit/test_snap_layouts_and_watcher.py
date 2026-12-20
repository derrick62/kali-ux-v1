from kali_ux.cli import build_parser, main as cli_main
from kali_ux.features.snap_assist.layouts import (
    SNAP_TEMPLATES,
    complementary_zones,
    templates_for_work_area,
    zone_geometry,
)
from kali_ux.features.snap_assist.watcher import SnapEdgeWatcher, detect_tiled_preset


def test_snap_templates_cover_windows11_layouts_and_complementary_zones():
    assert len(SNAP_TEMPLATES) == 6
    work_area = (0, 28, 1920, 1052)

    priority = next(t for t in SNAP_TEMPLATES if t.template_id == "priority")
    left_zone, right_zone = priority.zones
    assert zone_geometry(left_zone, work_area) == (0, 28, 1248, 1052)
    assert zone_geometry(right_zone, work_area) == (1248, 28, 672, 1052)
    assert complementary_zones(priority, left_zone) == (right_zone,)

    grid = next(t for t in SNAP_TEMPLATES if t.template_id == "grid")
    assert len(grid.zones) == 4
    assert len(complementary_zones(grid, grid.zones[0])) == 3


def test_detect_tiled_preset_and_edge_watcher_trigger_once_per_tile():
    work_area = (0, 28, 1920, 1052)

    assert detect_tiled_preset((0, 28, 960, 1052), work_area) == "left"
    assert detect_tiled_preset((960, 28, 960, 526), work_area) == "top-right"
    # Maximized or untiled windows are ignored
    assert detect_tiled_preset((0, 28, 1920, 1052), work_area) is None
    assert detect_tiled_preset((120, 120, 800, 600), work_area) is None

    events = []
    watcher = SnapEdgeWatcher(lambda xid, preset, wa: events.append((xid, preset)))
    assert watcher.observe(101, (120, 120, 800, 600), work_area) is None
    assert watcher.observe(101, (0, 28, 960, 1052), work_area) == "left"
    # Repeated poll at the same tiled geometry does not re-trigger
    assert watcher.observe(101, (0, 28, 960, 1052), work_area) is None
    assert events == [(101, "left")]

    # suppress_next skips the programmatic Snap Assist pick
    watcher.suppress_next()
    assert watcher.observe(102, (960, 28, 960, 1052), work_area) is None


def test_cli_snap_watch_dispatches(monkeypatch):
    args = build_parser().parse_args(["snap", "--watch"])
    assert args.watch is True

    called = []
    monkeypatch.setattr(
        "kali_ux.features.snap_assist.overlay.run_snap_watcher",
        lambda: called.append(True) or 0,
    )
    assert cli_main(["snap", "--watch"]) == 0
    assert called == [True]


def test_templates_for_work_area_adapts_to_portrait_compact_and_full_displays():
    # Full landscape (>= 1400px) gets all 6
    full = templates_for_work_area((0, 28, 1920, 1052))
    assert len(full) == 6

    # Compact laptop (< 1400px) omits 3-column and center-focus rails
    compact_ids = {t.template_id for t in templates_for_work_area((0, 28, 1366, 740))}
    assert "columns" not in compact_ids
    assert "focus-center" not in compact_ids
    assert {"halves", "priority", "split-right", "grid"} == compact_ids

    # Portrait (h > w) prioritizes stacked top/bottom
    portrait_ids = [t.template_id for t in templates_for_work_area((0, 28, 1080, 1892))]
    assert portrait_ids[0] == "stacked"


def test_snap_edge_watcher_waits_for_drop_and_triggers_consistently():
    wa = (0, 28, 1920, 1052)
    tiled = []
    watcher = SnapEdgeWatcher(lambda xid, preset, area: tiled.append((xid, preset, area)))

    # Seed existing floating window 101 and already-tiled window 202
    watcher.seed_missing(
        [(101, (200, 100, 800, 600)), (202, (960, 28, 960, 1052))],
        wa,
    )
    # Focusing already-tiled window 202 does NOT trigger Snap Assist
    assert watcher.observe(202, (960, 28, 960, 1052), wa, pointer_dragging=False) is None
    assert tiled == []

    # While mouse button is still held (dragging), do not trigger
    assert watcher.observe(101, (0, 28, 960, 1052), wa, pointer_dragging=True) is None
    assert tiled == []

    # Pure border resize does NOT trigger Snap Assist
    assert watcher.observe(101, (0, 28, 960, 1052), wa, resize_only=True) is None
    assert tiled == []

    # Reset 101 to floating, then snap and drop -> triggers once
    assert watcher.observe(101, (200, 100, 800, 600), wa) is None
    assert watcher.observe(101, (0, 28, 960, 1052), wa, pointer_dragging=False) == "left"
    assert tiled == [(101, "left", wa)]

    # Re-snapping the same window to the opposite side triggers again
    assert watcher.observe(101, (960, 28, 960, 1052), wa, pointer_dragging=False) == "right"
    assert tiled[-1] == (101, "right", wa)

    # First observation of a brand-new already-tiled window 102 does NOT fire on focus
    assert watcher.observe(102, (0, 28, 960, 1052), wa, pointer_dragging=False) is None
    # Moving 102 to right side DOES fire
    assert watcher.observe(102, (960, 28, 960, 1052), wa, pointer_dragging=False) == "right"
    assert tiled[-1] == (102, "right", wa)


def test_gtk_frame_extents_compensation_for_csd_windows():
    from kali_ux.platform.commands import CommandResult
    from kali_ux.platform.window_manager import X11WindowManager

    calls = []

    def runner(argv):
        calls.append(argv)
        if argv == ["xprop", "-id", "0x00000042", "_NET_FRAME_EXTENTS"]:
            return CommandResult(True, 0, "_NET_FRAME_EXTENTS:  not found.\n")
        if argv == ["xprop", "-id", "0x00000042", "_GTK_FRAME_EXTENTS"]:
            return CommandResult(True, 0, "_GTK_FRAME_EXTENTS(CARDINAL) = 20, 20, 15, 25\n")
        return CommandResult(True, 0, "")

    wm = X11WindowManager(runner)
    assert wm.set_geometry("0x00000042", 960, 28, 960, 1052) is True
    assert ["wmctrl", "-ir", "0x00000042", "-e", "0,940,13,1000,1092"] in calls


def test_snap_autostart_toggle(tmp_path):
    from kali_ux.features.snap_assist.autostart import (
        is_snap_autostart_enabled,
        set_snap_autostart_enabled,
        snap_autostart_desktop_path,
    )

    autostart_dir = tmp_path / "autostart"
    assert not is_snap_autostart_enabled(autostart_dir)
    assert set_snap_autostart_enabled(True, autostart_dir, which=lambda _n: "/usr/bin/kali-ux")
    assert is_snap_autostart_enabled(autostart_dir)
    text = snap_autostart_desktop_path(autostart_dir).read_text(encoding="utf-8")
    assert "Exec=/usr/bin/kali-ux snap --watch" in text
    assert not set_snap_autostart_enabled(False, autostart_dir)
    assert not is_snap_autostart_enabled(autostart_dir)


def test_top_drag_bar_tracker_requires_window_move_and_handles_drop():
    from kali_ux.features.snap_assist.drag_bar import (
        Rect,
        TopDragBarTracker,
        is_in_top_drag_zone,
        top_bar_position,
    )

    wa = (0, 28, 1920, 1052)
    assert is_in_top_drag_zone((960, 32), wa) is True
    assert is_in_top_drag_zone((100, 32), wa) is False
    assert top_bar_position((600, 90), wa) == (660, 34)

    tracker = TopDragBarTracker(dwell_ms=150)
    # Holding Button1 without moving a window (e.g. text selection) does NOT open
    assert tracker.update((960, 32), True, wa, window_moved=False, now_ms=100) == "none"
    # Entering top-center starts dwell; quick flick before 150ms does NOT open
    assert tracker.update((960, 32), True, wa, window_moved=True, now_ms=200) == "none"
    assert tracker.update((960, 32), True, wa, window_moved=True, now_ms=300) == "none"
    # Holding >= 150ms opens the Snap Bar
    assert tracker.update((960, 32), True, wa, window_moved=True, now_ms=360) == "show"
    bar_rect = Rect(660, 34, 600, 90)
    # Still dragging -> stays open
    assert tracker.update((800, 80), True, wa, bar_rect, now_ms=400) == "none"
    # Releasing inside bar_rect -> drop
    assert tracker.update((800, 80), False, wa, bar_rect, now_ms=450) == "drop"

    # Re-open after dwell and release outside -> hide
    assert tracker.update((960, 32), True, wa, window_moved=True, now_ms=500) == "none"
    assert tracker.update((960, 32), True, wa, window_moved=True, now_ms=660) == "show"
    assert tracker.update((200, 400), False, wa, bar_rect, now_ms=700) == "hide"
