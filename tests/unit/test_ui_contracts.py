from pathlib import Path

from kali_ux.ui.app import KaliUXWindow, main
from kali_ux.ui.pages import applications, clipboard, productivity, settings, windows


def test_control_center_implements_every_callback_used_by_page_builders():
    required = {
        "refresh_apps",
        "render_apps",
        "_launch_first_app",
        "_launch_app_row",
        "launch_app",
        "_clipboard_changed",
        "_on_clipboard_text",
        "render_clipboard",
        "clear_clipboard",
        "copy_clipboard",
        "start_focus_session",
        "disable_focus",
        "capture_layout",
        "restore_layout",
        "delete_layout",
        "show_task_view",
        "refresh_windows",
        "snap_active",
        "snap_target_window",
        "_render_snap_suggestions",
        "bind_snap_shortcuts",
        "bind_launcher_shortcut",
        "bind_clipboard_shortcut",
        "bind_quick_panel_shortcut",
        "open_quick_panel",
        "update_clipboard_exclusions",
        "refresh_quick_status",
        "toggle_quick_mute",
        "toggle_quick_wifi",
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
            (applications, "launcher"),
            (clipboard, "clipboard"),
            (productivity, "productivity"),
            (settings, "gestures"),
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
