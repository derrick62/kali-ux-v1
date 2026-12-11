"""Unprivileged action shortcut registry and read-only XFCE conflict check."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from kali_ux.platform.commands import CommandResult, run_command


@dataclass(frozen=True)
class ShortcutBinding:
    action: str
    accelerator: str
    description: str
    handler: Callable[[], object] | None = None


class ShortcutRegistry:
    """In-session shortcut/action registry that never overwrites XFCE bindings."""

    def __init__(self, runner: Callable[..., CommandResult] | None = None):
        self._run = runner or run_command
        self._bindings: dict[str, ShortcutBinding] = {}

    def register(
        self,
        action: str,
        accelerator: str,
        description: str,
        handler: Callable[[], object] | None = None,
    ) -> None:
        self._bindings[action] = ShortcutBinding(action, accelerator, description, handler)

    def list_bindings(self) -> list[ShortcutBinding]:
        return list(self._bindings.values())

    def trigger(self, action: str) -> bool:
        binding = self._bindings.get(action)
        if binding is None or binding.handler is None:
            return False
        binding.handler()
        return True

    def xfce_bindings(self) -> dict[str, str]:
        """Read-only inspection of existing XFCE keyboard shortcuts."""
        result = self._run(
            ["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-l", "-v"]
        )
        if not result.available or result.returncode != 0:
            return {}
        mappings: dict[str, str] = {}
        for line in result.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and "/" in parts[0]:
                mappings[parts[0].strip()] = parts[1].strip()
        return mappings

    def conflicts(self) -> list[tuple[ShortcutBinding, str]]:
        """Return registered Kali UX shortcuts whose accelerator exists in XFCE."""
        existing = self.xfce_bindings()
        found: list[tuple[ShortcutBinding, str]] = []
        for binding in self._bindings.values():
            accel_lower = binding.accelerator.lower()
            for prop, command in existing.items():
                if prop.lower().endswith(f"/{accel_lower}"):
                    found.append((binding, command))
        return found
