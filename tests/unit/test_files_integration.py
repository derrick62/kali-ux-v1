"""Tests for Kali UX Files registry, Control Center model, and reversible XFCE/XDG integration."""

from __future__ import annotations

from kali_ux.control_center.model import ControlCenterModel
from kali_ux.features.files.integration import (
    FILES_DESKTOP_ID,
    SUPER_E_COMMAND,
    SUPER_E_PROPERTY,
    get_default_file_manager,
    get_super_e_binding,
    is_kali_ux_default_file_manager,
    is_super_e_bound_to_files,
    set_default_file_manager,
    set_super_e_shortcut,
)
from kali_ux.platform.commands import CommandResult


def test_files_feature_registered_in_control_center_model(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "kali_ux.control_center.model.detect",
        lambda: {"gtk3": True, "gio": True, "x11": True},
    )
    model = ControlCenterModel(tmp_path / "config.json")
    row = model.get_feature("files")
    assert row["title"] == "Kali UX Files"
    assert row["available"] is True
    assert row["enabled"] is False
    assert row["requirements"] == ["GTK3", "GIO"]

    updated = model.set_enabled("files", True)
    assert updated["enabled"] is True

    monkeypatch.setattr(
        "kali_ux.control_center.model.detect",
        lambda: {"gtk3": True, "gio": False},
    )
    model_no_gio = ControlCenterModel(tmp_path / "config2.json")
    row_no_gio = model_no_gio.get_feature("files")
    assert row_no_gio["available"] is False
    assert row_no_gio["missing_requirements"] == ["GIO"]


def test_default_file_manager_opt_in_and_clean_revert() -> None:
    state = {"default": "thunar.desktop"}
    calls: list[list[str]] = []

    def fake_runner(argv: list[str]) -> CommandResult:
        calls.append(argv)
        if argv[:3] == ["xdg-mime", "query", "default"]:
            return CommandResult(True, 0, state["default"] + "\n")
        if argv[:2] == ["xdg-mime", "default"]:
            state["default"] = argv[2]
            return CommandResult(True, 0, "")
        return CommandResult(False, 1, "", "unexpected command")

    assert get_default_file_manager(fake_runner) == "thunar.desktop"
    assert is_kali_ux_default_file_manager(fake_runner) is False

    ok, msg, recorded = set_default_file_manager(True, runner=fake_runner)
    assert ok is True
    assert recorded == "thunar.desktop"
    assert is_kali_ux_default_file_manager(fake_runner) is True
    assert FILES_DESKTOP_ID in state["default"]

    # Reverting restores the exact prior default.
    ok_rev, _msg_rev, target = set_default_file_manager(
        False, previous_default=recorded, runner=fake_runner
    )
    assert ok_rev is True
    assert target == "thunar.desktop"
    assert get_default_file_manager(fake_runner) == "thunar.desktop"


def test_super_e_shortcut_opt_in_restore_and_clear() -> None:
    binding = {"value": "exo-open --launch FileManager"}

    def fake_runner(argv: list[str]) -> CommandResult:
        if argv == ["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", SUPER_E_PROPERTY]:
            if binding["value"] is None:
                return CommandResult(False, 1, "", "Property does not exist")
            return CommandResult(True, 0, binding["value"] + "\n")
        if "-s" in argv:
            binding["value"] = argv[argv.index("-s") + 1]
            return CommandResult(True, 0, "")
        if "-r" in argv:
            binding["value"] = None
            return CommandResult(True, 0, "")
        return CommandResult(False, 1, "", "unexpected command")

    assert is_super_e_bound_to_files(fake_runner) is False
    ok, _msg, recorded = set_super_e_shortcut(True, runner=fake_runner)
    assert ok is True
    assert recorded == "exo-open --launch FileManager"
    assert get_super_e_binding(fake_runner) == SUPER_E_COMMAND
    assert "kali-ux-files.desktop" in SUPER_E_COMMAND
    assert "exec thunar" in SUPER_E_COMMAND
    assert is_super_e_bound_to_files(fake_runner) is True

    # Restores previous command when one was recorded.
    ok_restore, _, _ = set_super_e_shortcut(
        False, previous_command=recorded, runner=fake_runner
    )
    assert ok_restore is True
    assert get_super_e_binding(fake_runner) == "exo-open --launch FileManager"

    # Clears property when no previous command existed.
    set_super_e_shortcut(True, runner=fake_runner)
    ok_clear, _, _ = set_super_e_shortcut(False, previous_command=None, runner=fake_runner)
    assert ok_clear is True
    assert get_super_e_binding(fake_runner) is None


def test_control_center_files_page_module_imports() -> None:
    from kali_ux.ui.pages.files import files

    assert callable(files)
