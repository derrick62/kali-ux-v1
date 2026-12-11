"""Unprivileged Quick Panel inline controls + XFCE settings launchers."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from kali_ux.features.quick_panel.actions import action_available, open_action
from kali_ux.platform.commands import CommandResult, run_command


@dataclass(frozen=True)
class QuickStatus:
    volume_percent: int | None = None
    muted: bool | None = None
    wifi_enabled: bool | None = None
    bluetooth_enabled: bool | None = None
    brightness_percent: int | None = None
    presentation_mode: bool | None = None
    power_profile: str | None = None


class QuickPanelService:
    """Provides read-only status, inline toggles, and XFCE settings launchers."""

    def __init__(self, runner: Callable[..., CommandResult] | None = None):
        self._run = runner or run_command

    def action_available(self, name: str) -> bool:
        return action_available(name)

    def open_action(self, name: str) -> bool:
        return open_action(name)

    def volume_status(self) -> tuple[int | None, bool | None]:
        wp = self._run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if wp.available and wp.returncode == 0:
            match = re.search(r"Volume:\s*([0-9.]+)", wp.stdout)
            if match:
                pct = round(float(match.group(1)) * 100)
                return pct, "[MUTED]" in wp.stdout
        pa = self._run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        if pa.available and pa.returncode == 0:
            match = re.search(r"(\d+)%", pa.stdout)
            if match:
                mute_res = self._run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
                muted = "yes" in mute_res.stdout.lower() if mute_res.available else None
                return int(match.group(1)), muted
        return None, None

    def toggle_mute(self) -> bool:
        wp = self._run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        if wp.available and wp.returncode == 0:
            return True
        pa = self._run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
        return pa.available and pa.returncode == 0

    def set_volume(self, percent: int) -> bool:
        clamped = max(0, min(100, int(percent)))
        wp = self._run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{clamped}%"])
        if wp.available and wp.returncode == 0:
            return True
        pa = self._run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{clamped}%"])
        return pa.available and pa.returncode == 0

    def bluetooth_status(self) -> bool | None:
        res = self._run(["bluetoothctl", "show"])
        if not res.available or res.returncode != 0:
            return None
        for line in res.stdout.splitlines():
            if "Powered:" in line:
                return "yes" in line.lower()
        return None

    def set_bluetooth(self, enabled: bool) -> bool:
        res = self._run(["bluetoothctl", "power", "on" if enabled else "off"])
        return res.available and res.returncode == 0

    def set_brightness(self, percent: int) -> bool:
        clamped = max(5, min(100, int(percent)))
        res = self._run(["brightnessctl", "set", f"{clamped}%"])
        return res.available and res.returncode == 0

    def presentation_mode_status(self) -> bool | None:
        res = self._run(
            [
                "xfconf-query",
                "-c",
                "xfce4-power-manager",
                "-p",
                "/xfce4-power-manager/presentation-mode",
            ]
        )
        if not res.available or res.returncode != 0:
            return None
        val = res.stdout.strip().lower()
        if val in {"true", "1", "yes"}:
            return True
        if val in {"false", "0", "no"}:
            return False
        return None

    def set_presentation_mode(self, enabled: bool) -> bool:
        res = self._run(
            [
                "xfconf-query",
                "-c",
                "xfce4-power-manager",
                "-p",
                "/xfce4-power-manager/presentation-mode",
                "-n",
                "-t",
                "bool",
                "-s",
                "true" if enabled else "false",
            ]
        )
        return res.available and res.returncode == 0

    def power_profile(self) -> str | None:
        res = self._run(["powerprofilesctl", "get"])
        if not res.available or res.returncode != 0:
            return None
        val = res.stdout.strip()
        return val or None

    def cycle_power_profile(self) -> str | None:
        order = ("power-saver", "balanced", "performance")
        current = self.power_profile()
        if current not in order:
            return None
        nxt = order[(order.index(current) + 1) % len(order)]
        res = self._run(["powerprofilesctl", "set", nxt])
        return nxt if res.available and res.returncode == 0 else None

    def wifi_status(self) -> bool | None:
        res = self._run(["nmcli", "radio", "wifi"])
        if not res.available or res.returncode != 0:
            return None
        val = res.stdout.strip().lower()
        if val == "enabled":
            return True
        if val == "disabled":
            return False
        return None

    def set_wifi(self, enabled: bool) -> bool:
        state = "on" if enabled else "off"
        res = self._run(["nmcli", "radio", "wifi", state])
        return res.available and res.returncode == 0

    def brightness_percent(self) -> int | None:
        res = self._run(["brightnessctl", "-m"])
        if not res.available or res.returncode != 0:
            return None
        parts = res.stdout.strip().split(",")
        if len(parts) >= 4 and parts[3].endswith("%"):
            try:
                return int(parts[3].rstrip("%"))
            except ValueError:
                return None
        return None

    def status(self) -> QuickStatus:
        vol, muted = self.volume_status()
        return QuickStatus(
            volume_percent=vol,
            muted=muted,
            wifi_enabled=self.wifi_status(),
            bluetooth_enabled=self.bluetooth_status(),
            brightness_percent=self.brightness_percent(),
            presentation_mode=self.presentation_mode_status(),
            power_profile=self.power_profile(),
        )
