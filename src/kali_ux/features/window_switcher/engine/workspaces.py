"""XFCE/X11 virtual-workspace navigation through libwnck."""

from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)


class WorkspaceManager:
    def __init__(
        self,
        screen,
        timestamp: int = 0,
        wrap: bool = False,
        timestamp_provider: Callable[[], int] | None = None,
    ):
        self.screen = screen
        self.timestamp = timestamp
        self.wrap = wrap
        self._timestamp_provider = timestamp_provider

    def _timestamp(self) -> int:
        if self._timestamp_provider is not None:
            return int(self._timestamp_provider())
        return self.timestamp

    def navigate(self, direction: str) -> bool:
        if direction not in {"left", "right"}:
            log.warning("Ignoring invalid workspace direction: %r", direction)
            return False
        self.screen.force_update()
        workspaces = list(self.screen.get_workspaces() or [])
        current = self.screen.get_active_workspace()
        if not workspaces or current not in workspaces:
            return False
        index = workspaces.index(current)
        # Product mapping: four-finger left = next; right = previous.
        target_index = index + (1 if direction == "left" else -1)
        if self.wrap:
            target_index %= len(workspaces)
        elif not 0 <= target_index < len(workspaces):
            return False
        target = workspaces[target_index]
        if target == current:
            return False
        try:
            target.activate(self._timestamp())
            return True
        except Exception:
            log.exception("Workspace activation failed")
            return False
