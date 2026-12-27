"""Shared user-session notification helper (no root, optional DND callback)."""

from __future__ import annotations

from collections.abc import Callable

from kali_ux.platform.commands import CommandResult, run_command


class NotificationService:
    """Sends lightweight desktop notifications via notify-send when available."""

    def __init__(
        self,
        runner: Callable[..., CommandResult] | None = None,
        *,
        is_dnd: Callable[[], bool] | None = None,
    ):
        self._run = runner or run_command
        self._is_dnd = is_dnd

    def send(
        self,
        summary: str,
        body: str = "",
        *,
        urgency: str = "normal",
        icon: str = "preferences-desktop",
    ) -> bool:
        if self._is_dnd is not None and self._is_dnd() and urgency != "critical":
            return False
        argv = ["notify-send", "-a", "Kali UX", "-u", urgency, "-i", icon, summary]
        if body:
            argv.append(body)
        result = self._run(argv)
        return result.available and result.returncode == 0
