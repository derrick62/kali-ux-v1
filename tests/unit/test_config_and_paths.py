from kali_ux.core.config import load_config


def test_default_config_is_isolated_copy(tmp_path):
    missing = tmp_path / "missing.json"
    a = load_config(missing)
    b = load_config(missing)
    a["features"]["snap_assist"]["enabled"] = True
    assert b["features"]["snap_assist"]["enabled"] is False


def test_partial_feature_config_keeps_other_defaults(tmp_path):
    import json

    config_file = tmp_path / "config.json"
    config_file.write_text(json.dumps({"version": 1, "features": {"window_switcher": {"enabled": True}}}))
    config = load_config(config_file)
    assert config["features"]["window_switcher"]["enabled"] is True
    assert config["features"]["snap_assist"]["enabled"] is False


def test_invalid_config_section_is_rejected(tmp_path):
    import json

    import pytest

    config_file = tmp_path / "config.json"
    config_file.write_text(json.dumps({"version": 1, "features": []}))
    with pytest.raises(ValueError, match="features"):
        load_config(config_file)


def test_relative_xdg_override_is_ignored(monkeypatch):
    from pathlib import Path

    from kali_ux.core.paths import _xdg

    monkeypatch.setenv("KALI_UX_TEST_CONFIG_HOME", "relative/path")
    assert _xdg("KALI_UX_TEST_CONFIG_HOME", ".config") == Path.home() / ".config"


def test_feature_enabled_setting_must_be_boolean(tmp_path):
    import json

    import pytest

    config_file = tmp_path / "config.json"
    config_file.write_text(
        json.dumps({"version": 1, "features": {"window_switcher": {"enabled": "yes"}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="features.window_switcher.enabled"):
        load_config(config_file)
