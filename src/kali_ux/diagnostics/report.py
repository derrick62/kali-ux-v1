"""Read-only diagnostic report; excludes environment values and user data."""

from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.registry import FEATURES
from kali_ux.features.focus_tools.service import FocusMode
from kali_ux.features.gesture_control.conflicts import inspect_gesture_providers
from kali_ux.platform.capabilities import detect


def _remediation_hints(platform: dict, providers: list[dict], pending_focus: bool) -> list[str]:
    hints: list[str] = []
    if not platform.get("input_access"):
        hints.append(
            "Touchpad device is not readable by this user. To use SwipeSwitch without root, "
            "add your user to the 'input' group (sudo usermod -aG input $USER) and re-login."
        )
    conflicting = [p["name"] for p in providers if p.get("may_conflict")]
    if conflicting:
        hints.append(
            "Active/autostart gesture handlers detected ("
            + ", ".join(conflicting)
            + "). Disable them manually if gestures trigger twice."
        )
    if pending_focus:
        hints.append(
            "An unrecovered Focus Mode session marker was found. Open Kali UX or run "
            "FocusMode.recover_if_needed() to restore notification settings."
        )
    return hints


def build_report() -> dict:
    platform = detect()
    try:
        model = ControlCenterModel()
        features = model.rows()
        config_error = None
    except (OSError, ValueError) as exc:
        # Keep diagnostics usable when a user's config is malformed. Do not
        # overwrite or silently repair it; report the issue for manual recovery.
        features = [
            {
                "key": feature.key,
                "title": feature.title,
                "implementation": feature.status,
                "requirements": list(feature.requires),
                "state": "configuration unavailable",
            }
            for feature in FEATURES
        ]
        config_error = str(exc)

    providers = [
        {
            "name": item.name,
            "installed": item.installed,
            "running": item.running,
            "autostart_entries": list(item.autostart_entries),
            "may_conflict": item.may_conflict,
        }
        for item in inspect_gesture_providers()
    ]
    pending_focus = FocusMode().has_pending_recovery()
    remediation = _remediation_hints(platform, providers, pending_focus)
    report = {
        "platform": platform,
        "features": features,
        "gesture_providers": providers,
        "pending_focus_recovery": pending_focus,
        "remediation": remediation,
        "notes": [
            "No system settings were changed.",
            "Feature preferences do not start background services.",
            "Gesture input is not started automatically.",
            "Window thumbnails are captured on demand in the local X11 session "
            "and are not persisted.",
            "Other gesture handlers are reported but never disabled or reconfigured automatically.",
        ],
    }
    if config_error:
        report["configuration_error"] = config_error
    return report
