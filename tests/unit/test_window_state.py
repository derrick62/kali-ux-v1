from __future__ import annotations

from kali_ux.core.config import load_config, save_config
from kali_ux.ui.window_state import (
    MIN_HEIGHT,
    MIN_WIDTH,
    clamp_geometry_to_workareas,
    parse_window_geometry,
    update_window_geometry_config,
)


def test_parse_window_geometry_validates_bounds_and_types() -> None:
    assert parse_window_geometry(None) is None
    assert parse_window_geometry({}) is None
    assert parse_window_geometry({"window": {"width": 300, "height": 300}}) is None
    assert parse_window_geometry({"window": {"width": True, "height": 700}}) is None

    parsed = parse_window_geometry(
        {"window": {"x": 120, "y": 80, "width": 1024, "height": 700, "maximized": True}}
    )
    assert parsed == {
        "x": 120,
        "y": 80,
        "width": 1024,
        "height": 700,
        "maximized": True,
    }


def test_clamp_geometry_recenters_offscreen_window_to_primary() -> None:
    workareas = [(0, 24, 1920, 1056)]
    geom = {"x": 3200, "y": 400, "width": 1000, "height": 700, "maximized": False}

    clamped = clamp_geometry_to_workareas(geom, workareas)

    assert clamped["width"] == 1000
    assert clamped["height"] == 700
    assert clamped["x"] == (1920 - 1000) // 2
    assert clamped["y"] == 24 + (1056 - 700) // 2


def test_clamp_geometry_keeps_window_on_second_monitor_and_clamps_edges() -> None:
    workareas = [(0, 0, 1920, 1080), (1920, 0, 1280, 1024)]
    geom = {"x": 2800, "y": 900, "width": 900, "height": 600, "maximized": False}

    clamped = clamp_geometry_to_workareas(geom, workareas)

    assert clamped["x"] == 1920 + (1280 - 900)
    assert clamped["y"] == 1024 - 600
    assert clamped["width"] == 900
    assert clamped["height"] == 600


def test_update_window_geometry_preserves_normal_bounds_when_maximized(tmp_path) -> None:
    cfg = load_config(tmp_path / "config.json")
    update_window_geometry_config(
        cfg, x=150, y=90, width=1040, height=720, maximized=False
    )
    update_window_geometry_config(
        cfg, x=0, y=24, width=1920, height=1056, maximized=True
    )

    path = save_config(cfg, tmp_path / "config.json")
    reloaded = load_config(path)

    assert reloaded["window"] == {
        "x": 150,
        "y": 90,
        "width": 1040,
        "height": 720,
        "maximized": True,
    }
    assert MIN_WIDTH == 720 and MIN_HEIGHT == 480
