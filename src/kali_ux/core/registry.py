"""Static feature registry; intentionally not a third-party plugin loader."""

from dataclasses import dataclass

from kali_ux.core.lifecycle import FeatureLifecycleManager, OnDemandLifecycleHandler


@dataclass(frozen=True)
class Feature:
    key: str
    title: str
    description: str
    status: str
    requires: tuple[str, ...] = ()
    lifecycle_mode: str = "on_demand"


FEATURES = (
    Feature(
        "window_switcher",
        "SwipeSwitch",
        "Gesture-driven MRU window switching and desktop actions",
        "prototype",
        ("X11", "GTK3", "libwnck", "libinput", "input access"),
        lifecycle_mode="process",
    ),
    Feature(
        "window_overview",
        "Task View",
        "Overview of open windows with selection and dismissal",
        "prototype",
        ("X11", "GTK3", "libwnck"),
    ),
    Feature(
        "snap_assist",
        "Snap Assist",
        "Native window placement presets and snap suggestions",
        "prototype",
        ("X11", "xfwm4", "wmctrl"),
    ),
    Feature(
        "clipboard_history",
        "Clipboard History",
        "Opt-in, bounded, session-only clipboard text history",
        "prototype",
        ("X11", "GTK clipboard"),
        lifecycle_mode="session",
    ),
    Feature(
        "quick_panel", "Quick Panel", "Shortcuts to existing XFCE controls", "prototype", ("XFCE",)
    ),
    Feature(
        "focus_tools",
        "Focus Tools",
        "Optional do-not-disturb and focus session controls",
        "prototype",
        ("XFCE", "xfconf-query"),
        lifecycle_mode="session",
    ),
    Feature(
        "launcher", "Application Launcher", "Desktop-entry search and launch", "prototype", ("gio",)
    ),
    Feature(
        "window_peek",
        "Window Peek",
        "Best-effort window preview capability",
        "prototype",
        ("X11", "GTK3", "libwnck", "GdkX11"),
    ),
    Feature(
        "layout_memory",
        "Layout Memory",
        "Save and restore best-effort window geometry",
        "prototype",
        ("X11", "wmctrl"),
    ),
)


def build_default_lifecycle_manager() -> FeatureLifecycleManager:
    """Create a lifecycle manager pre-populated with default on-demand handlers."""
    manager = FeatureLifecycleManager()
    for feature in FEATURES:
        if feature.lifecycle_mode == "on_demand":
            manager.register(feature.key, OnDemandLifecycleHandler(feature.key))
    return manager
