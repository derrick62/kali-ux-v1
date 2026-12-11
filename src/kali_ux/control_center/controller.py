"""GTK-free Control Center application controller and onboarding helper."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from kali_ux.control_center.model import ControlCenterModel
from kali_ux.core.events import EventBus
from kali_ux.core.lifecycle import LifecycleResult
from kali_ux.core.paths import CONFIG_HOME
from kali_ux.features.focus_tools.service import FocusMode
from kali_ux.services.shortcuts import ShortcutRegistry


@dataclass(frozen=True)
class OnboardingItem:
    key: str
    title: str
    completed: bool
    hint: str


class ControlCenterController:
    """Owns non-GTK orchestration for the Control Center."""

    def __init__(
        self,
        model: ControlCenterModel | None = None,
        bus: EventBus | None = None,
        shortcuts: ShortcutRegistry | None = None,
        config_path: Path | None = None,
    ):
        self.model = model or ControlCenterModel(config_path)
        self.bus = bus or EventBus()
        self.shortcuts = shortcuts or ShortcutRegistry()
        self.config_path = config_path or (CONFIG_HOME / "config.json")

    def is_first_run(self) -> bool:
        return not self.config_path.exists()

    def recover_unclean_focus(self, focus: FocusMode) -> bool:
        if not focus.has_pending_recovery():
            return True
        recovered = focus.recover_if_needed()
        self.bus.publish("focus.recovered", ok=recovered)
        return recovered

    def start_feature(self, key: str) -> LifecycleResult:
        result = self.model.start_feature(key)
        self.bus.publish("feature.lifecycle", key=key, action="start", ok=result.ok)
        return result

    def stop_feature(self, key: str) -> LifecycleResult:
        result = self.model.stop_feature(key)
        self.bus.publish("feature.lifecycle", key=key, action="stop", ok=result.ok)
        return result

    def recover_feature(self, key: str) -> LifecycleResult:
        result = self.model.recover_feature(key)
        self.bus.publish("feature.lifecycle", key=key, action="recover", ok=result.ok)
        return result

    def onboarding_checklist(self) -> list[OnboardingItem]:
        caps = self.model.capabilities
        return [
            OnboardingItem(
                key="config",
                title="Initialize user configuration",
                completed=not self.is_first_run(),
                hint="Run `kali-ux init` or toggle a feature to save ~/.config/kali-ux/config.json.",
            ),
            OnboardingItem(
                key="x11_xfce",
                title="Verify X11 + XFCE session",
                completed=bool(caps.get("x11") and caps.get("xfwm4")),
                hint="Kali UX targets XFCE on X11 with xfwm4.",
            ),
            OnboardingItem(
                key="touchpad_access",
                title="Check touchpad input access (optional for gestures)",
                completed=bool(caps.get("libinput") and caps.get("input_access")),
                hint="Ensure libinput-tools is installed and your user can read /dev/input/event*.",
            ),
        ]
