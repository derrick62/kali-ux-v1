from kali_ux.features.snap_assist.hover_zone import (
    ButtonMetrics,
    HoverIntent,
    HoverTarget,
    Rect,
    Signal,
    WindowCandidate,
    flyout_position,
    maximize_button_rect,
    pick_target,
)


def test_maximize_button_rect_right_side_layout():
    frame = Rect(100, 50, 800, 600)
    btn = maximize_button_rect(frame, 28, "O|HMC", ButtonMetrics(edge_inset=4))
    assert btn is not None
    # C is rightmost (900 - 4 - 28 = 868), M is next left (868 - 28 = 840)
    assert btn == Rect(840, 50, 28, 28)


def test_maximize_button_rect_left_side_layout():
    frame = Rect(100, 50, 800, 600)
    btn = maximize_button_rect(frame, 28, "CMH|O", ButtonMetrics(edge_inset=4))
    assert btn is not None
    # C at 104, M at 132
    assert btn == Rect(132, 50, 28, 28)


def test_maximize_button_rect_center_from_right_override_wins():
    frame = Rect(100, 50, 800, 600)
    btn = maximize_button_rect(
        frame, 28, "O|HMC", ButtonMetrics(width=24, center_from_right=40)
    )
    # frame.right = 900; cx = 860; x = 860 - 12 = 848
    assert btn == Rect(848, 50, 24, 28)


def test_maximize_button_rect_returns_none_without_m_or_titlebar():
    frame = Rect(0, 0, 500, 400)
    assert maximize_button_rect(frame, 28, "O|HC") is None
    assert maximize_button_rect(frame, 0, "O|HMC") is None


def test_pick_target_respects_topmost_occlusion():
    bottom = WindowCandidate(1, Rect(100, 50, 800, 600), Rect(102, 78, 796, 570))
    # Top window covers bottom's maximize button (840..868, 50..78)
    top = WindowCandidate(2, Rect(700, 20, 400, 300), Rect(702, 48, 396, 270))
    assert pick_target((850, 60), [top, bottom], "O|HMC") is None


def test_pick_target_skips_csd_windows():
    csd = WindowCandidate(1, Rect(100, 50, 800, 600), Rect(100, 50, 800, 600), is_csd=True)
    assert pick_target((850, 60), [csd], "O|HMC") is None


def test_pick_target_skips_non_maximizable_windows():
    fixed = WindowCandidate(
        1, Rect(100, 50, 800, 600), Rect(102, 78, 796, 570), can_maximize=False
    )
    assert pick_target((850, 60), [fixed], "O|HMC") is None


def test_flyout_position_centers_and_clamps_to_workarea():
    workarea = Rect(0, 28, 1920, 1052)
    # Near right edge: clamped to workarea.right - width
    pos = flyout_position(Rect(1840, 40, 28, 28), (380, 180), workarea, gap=6)
    assert pos == (1540, 74)
    # Near left edge: clamped to workarea.x
    pos_left = flyout_position(Rect(10, 40, 28, 28), (380, 180), workarea, gap=6)
    assert pos_left == (0, 74)


def test_hover_intent_dwell_triggers_show_after_450ms():
    intent = HoverIntent(dwell_ms=450, grace_ms=300, hit_padding=3)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    assert intent.update(0, (850, 60), target) == Signal.NONE
    assert intent.phase == "dwell"
    assert intent.update(449, (850, 60), target) == Signal.NONE
    assert intent.update(450, (850, 60), target) == Signal.SHOW
    assert intent.phase == "open"


def test_hover_intent_cancels_dwell_when_pointer_leaves():
    intent = HoverIntent(dwell_ms=450)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    intent.update(0, (850, 60), target)
    assert intent.update(200, (700, 60), target) == Signal.NONE
    assert intent.phase == "idle"


def test_hover_intent_cancels_dwell_when_frame_changes_on_maximize_click():
    intent = HoverIntent(dwell_ms=450)
    t1 = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    t2 = HoverTarget(1, Rect(0, 28, 1920, 1052), Rect(1860, 28, 28, 28))
    intent.update(0, (850, 60), t1)
    assert intent.update(200, (850, 60), t2) == Signal.NONE
    assert intent.phase == "idle"


def test_hover_intent_grace_corridor_keeps_flyout_open():
    intent = HoverIntent(dwell_ms=450, grace_ms=300)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    flyout = Rect(660, 84, 380, 180)
    intent.update(0, (850, 60), target)
    assert intent.update(450, (850, 60), target) == Signal.SHOW
    # Pointer travels through gap (y=80 between button bottom 78 and flyout top 84)
    assert intent.update(500, (800, 80), None, flyout) == Signal.NONE
    # Pointer enters flyout
    assert intent.update(550, (750, 120), None, flyout) == Signal.NONE
    assert intent.phase == "open"


def test_hover_intent_grace_expires_after_300ms_outside():
    intent = HoverIntent(dwell_ms=450, grace_ms=300)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    flyout = Rect(660, 84, 380, 180)
    intent.update(0, (850, 60), target)
    intent.update(450, (850, 60), target)
    assert intent.update(500, (200, 200), None, flyout) == Signal.NONE
    assert intent.update(799, (200, 200), None, flyout) == Signal.NONE
    assert intent.update(800, (200, 200), None, flyout) == Signal.HIDE
    assert intent.phase == "idle"


def test_hover_intent_grace_timer_resets_when_pointer_returns():
    intent = HoverIntent(dwell_ms=450, grace_ms=300)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    flyout = Rect(660, 84, 380, 180)
    intent.update(0, (850, 60), target)
    intent.update(450, (850, 60), target)
    intent.update(500, (200, 200), None, flyout)
    # Return inside flyout at 700ms resets outside timer
    assert intent.update(700, (750, 120), None, flyout) == Signal.NONE
    # Leave again at 750ms -> must wait full 300ms from 750ms
    assert intent.update(750, (200, 200), None, flyout) == Signal.NONE
    assert intent.update(950, (200, 200), None, flyout) == Signal.NONE
    assert intent.update(1050, (200, 200), None, flyout) == Signal.HIDE


def test_hover_intent_notify_closed_requires_pointer_to_leave_before_rearm():
    intent = HoverIntent(dwell_ms=450)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    intent.update(0, (850, 60), target)
    assert intent.update(450, (850, 60), target) == Signal.SHOW
    intent.notify_closed()
    # Resting on button does NOT re-arm
    assert intent.update(500, (850, 60), target) == Signal.NONE
    assert intent.update(1000, (850, 60), target) == Signal.NONE
    # Moving off button re-arms
    assert intent.update(1100, (700, 60), target) == Signal.NONE
    # Now hovering again works
    assert intent.update(1200, (850, 60), target) == Signal.NONE
    assert intent.update(1650, (850, 60), target) == Signal.SHOW


def test_hover_intent_active_tracks_idle_vs_busy():
    intent = HoverIntent(dwell_ms=450)
    target = HoverTarget(1, Rect(100, 50, 800, 600), Rect(840, 50, 28, 28))
    assert intent.active is False
    intent.update(0, (850, 60), target)
    assert intent.active is True
    intent.update(450, (850, 60), target)
    assert intent.active is True
    intent.notify_closed()
    assert intent.active is True  # waiting for pointer to leave
    intent.update(500, (700, 60), target)
    assert intent.active is False
