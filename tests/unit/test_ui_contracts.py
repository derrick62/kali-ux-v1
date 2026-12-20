from pathlib import Path

from kali_ux.ui.app import KaliUXWindow, main
from kali_ux.ui.pages import settings, windows


def test_control_center_implements_every_callback_used_by_page_builders():
    required = {
        "_on_feature_switch",
        "show_task_view",
        "refresh_windows",
        "snap_active",
        "snap_target_window",
        "_render_snap_suggestions",
        "bind_snap_shortcuts",
        "toggle_snap_watcher",
        "toggle_snap_autostart",
        "bind_quick_panel_shortcut",
        "toggle_panel_tray",
        "toggle_panel_tray_autostart",
        "open_quick_panel",
        "refresh_quick_status",
        "start_focus_session",
        "disable_focus",
        "_update_focus_status_label",
        "show_gesture_conflicts",
        "show_diagnostics",
        "refresh_diagnostics",
        "show_status",
        "open_config_folder",
        "start_swipeswitch",
        "toggle_swipeswitch",
        "stop_swipeswitch",
        "restart_swipeswitch",
        "toggle_swipeswitch_autostart",
        "save_swipeswitch_settings",
        "reset_swipeswitch_settings",
        "available_touchpad_devices",
        "check_swipeswitch_environment",
        "show_swipeswitch_log",
    }
    assert all(callable(getattr(KaliUXWindow, name, None)) for name in required)
    assert all(
        callable(getattr(module, name, None))
        for module, name in (
            (settings, "gestures"),
            (settings, "quick_panel_focus"),
            (settings, "diagnostics_page"),
            (settings, "about"),
            (windows, "windows"),
        )
    )


def test_control_center_exposes_system_app_integration_hooks():
    assert callable(getattr(KaliUXWindow, "_detect_design_tokens", None))
    assert callable(getattr(KaliUXWindow, "_install_accelerators", None))
    assert callable(main)
    desktop_entry = Path("packaging/kali-ux.desktop").read_text(encoding="utf-8")
    assert "StartupWMClass=kali-ux" in desktop_entry
    assert "Icon=kali-ux" in desktop_entry
    assert Path("packaging/icons/kali-ux.svg").exists()
