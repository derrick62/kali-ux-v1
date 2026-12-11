from kali_ux.cli import build_parser, main as cli_main
from kali_ux.features.snap_assist.drag_bar import (
    TopDragBarTracker,
    is_in_top_drag_zone,
    top_bar_position,
)
from kali_ux.features.snap_assist.hover_zone import Rect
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


def test_top_drag_bar_tracker_opens_only_on_top_center_drag():
    wa = (0, 28, 1920, 1052)
    assert is_in_top_drag_zone((960, 32), wa) is True
    assert is_in_top_drag_zone((100, 32), wa) is False  # top-left corner is not top-center
    assert top_bar_position((600, 90), wa) == (660, 34)

    tracker = TopDragBarTracker()
    # Normal pointer hover at top-center without dragging does NOT open
    assert tracker.update((960, 32), False, wa) == "none"
    # Dragging into top-center opens Snap Bar
    assert tracker.update((960, 32), True, wa) == "show"
    bar_rect = Rect(660, 34, 600, 90)
    # Dragging down into the bar keeps it open
    assert tracker.update((800, 80), True, wa, bar_rect) == "none"
    # Releasing outside hides it
    assert tracker.update((200, 400), False, wa, bar_rect) == "hide"
