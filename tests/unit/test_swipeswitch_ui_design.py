from types import SimpleNamespace

from kali_ux.features.window_switcher.engine.animations import _ease_out_cubic, _spring_ease
from kali_ux.features.window_switcher.engine.helpers import LayoutEngine
from kali_ux.features.window_switcher.engine.task_view import _solve_grid
from kali_ux.features.window_switcher.engine.theme import DARK_CSS, LIGHT_CSS


def test_animation_curves_stay_bounded_and_settle_at_one():
    assert _ease_out_cubic(0.0) == 0.0
    assert _ease_out_cubic(1.0) == 1.0
    assert 0.8 < _ease_out_cubic(0.5) < 1.0

    assert _spring_ease(0.0) == 0.0
    assert abs(_spring_ease(1.0) - 1.0) < 0.01
    assert _spring_ease(0.5) > 0.9


def test_layout_engine_fits_single_row_within_bounds():
    geo = SimpleNamespace(width=1920, height=1080)
    two = LayoutEngine.compute(geo, 2)
    assert two.card_w == 362

    many = LayoutEngine.compute(geo, 20)
    assert 90 <= many.card_w <= 362

    forty = LayoutEngine.compute(SimpleNamespace(width=1024, height=768), 40)
    assert forty.card_w == 90


def test_solve_grid_respects_preferred_rows_and_card_width_bounds():
    cols, card_w, pv_w, pv_h = _solve_grid(6, 1920, 1080)
    assert cols >= 2
    assert 160 <= card_w <= 320
    assert pv_w > 0 and pv_h > 0

    cols_many, card_w_many, _, _ = _solve_grid(12, 1280, 720)
    assert 160 <= card_w_many <= 320
    assert cols_many >= 4


def test_unified_theme_css_covers_both_overlays_and_card_states():
    for css in (DARK_CSS, LIGHT_CSS):
        assert "window#swipeswitch-overlay" in css
        assert "window#swipeswitch-task-view" in css
        assert "window#kali-ux-popup" in css
        assert "window#snap-assist-overlay" in css
        assert ".card.selected" in css
        assert ".card.attention" in css
        assert ".card.minimized" in css
        assert "button.task-card" in css
        assert ".counter" in css
        assert "{{" not in css and "}}" not in css
