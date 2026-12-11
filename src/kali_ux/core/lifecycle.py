"""GTK-free feature lifecycle contract and five-state status model.

Every feature is described along five independent axes:
  implemented -> code exists for the feature
  available   -> current system satisfies platform requirements
  enabled     -> user enabled the feature in configuration
  running     -> background service/process is currently active
  healthy     -> service is operating without detected error

These axes are never conflated: an enabled preference does not imply running.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class FeatureState:
    """Honest five-axis runtime state for a single feature."""

    key: str
    implemented: bool
    available: bool
    enabled: bool
    running: bool
    healthy: bool
    owner: str | None = None
    detail: str = ""

    def summary_label(self) -> str:
        """Return a concise status label that never conflates enabled with running."""
        if not self.implemented:
            return "planned"
        if not self.available:
            return "enabled · unavailable" if self.enabled else "unavailable"
        if self.running:
            return "running" if self.healthy else "running · unhealthy"
        if not self.healthy:
            return "unhealthy"
        if self.enabled:
            return "enabled"
        return "available"

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "implemented": self.implemented,
            "available": self.available,
            "enabled": self.enabled,
            "running": self.running,
            "healthy": self.healthy,
            "owner": self.owner,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class LifecycleResult:
    """Outcome of a start, stop, or recover lifecycle operation."""

    ok: bool
    action: str
    message: str
    state: FeatureState | None = None


@runtime_checkable
class FeatureLifecycleHandler(Protocol):
    """Explicit owner contract for a feature's runtime lifecycle."""

    @property
    def owner_name(self) -> str: ...

    def start(self) -> tuple[bool, str]: ...

    def stop(self) -> tuple[bool, str]: ...

    def status(self) -> tuple[bool, bool, str]:
        """Return (running, healthy, detail)."""
        ...

    def recover(self) -> tuple[bool, str]: ...


class OnDemandLifecycleHandler:
    """Default lifecycle handler for features invoked on demand (no daemon)."""

    def __init__(self, key: str, *, owner_name: str = "on_demand"):
        self.key = key
        self._owner_name = owner_name

    @property
    def owner_name(self) -> str:
        return self._owner_name

    def start(self) -> tuple[bool, str]:
        return True, f"{self.key} runs on demand and needs no background service."

    def stop(self) -> tuple[bool, str]:
        return True, f"{self.key} has no background service to stop."

    def status(self) -> tuple[bool, bool, str]:
        return False, True, "on-demand"

    def recover(self) -> tuple[bool, str]:
        return True, f"{self.key} is stateless and ready."


class ManagedProcessProtocol(Protocol):
    """Minimal process-supervisor interface (satisfied by SwipeSwitchProcess)."""

    @property
    def running(self) -> bool: ...

    def start(self) -> tuple[bool, str]: ...

    def shutdown(self, timeout: float = 1.5) -> int | None: ...

    def collect_exit_code(self) -> int | None: ...


class ProcessLifecycleHandler:
    """Lifecycle handler wrapping a supervised child process."""

    def __init__(
        self,
        key: str,
        process: ManagedProcessProtocol,
        *,
        owner_name: str = "process_supervisor",
    ):
        self.key = key
        self._process = process
        self._owner_name = owner_name
        self._last_error: str = ""

    @property
    def owner_name(self) -> str:
        return self._owner_name

    def start(self) -> tuple[bool, str]:
        ok, message = self._process.start()
        self._last_error = "" if ok else message
        return ok, message

    def stop(self) -> tuple[bool, str]:
        if not self._process.running:
            self._process.collect_exit_code()
            return True, f"{self.key} is not running."
        code = self._process.shutdown()
        self._last_error = ""
        return True, f"{self.key} stopped (exit code {code})."

    def status(self) -> tuple[bool, bool, str]:
        if self._process.running:
            return True, True, "process active"
        code = self._process.collect_exit_code()
        if code is not None and code != 0:
            self._last_error = f"exited with status {code}"
            return False, False, self._last_error
        if self._last_error:
            return False, False, self._last_error
        return False, True, "stopped"

    def recover(self) -> tuple[bool, str]:
        if self._process.running:
            self._process.shutdown()
        else:
            self._process.collect_exit_code()
        self._last_error = ""
        return self.start()


class FeatureLifecycleManager:
    """Coordinates registered feature lifecycle handlers and builds FeatureState."""

    def __init__(self) -> None:
        self._handlers: dict[str, FeatureLifecycleHandler] = {}

    def register(self, key: str, handler: FeatureLifecycleHandler) -> None:
        self._handlers[key] = handler

    def unregister(self, key: str) -> None:
        self._handlers.pop(key, None)

    def get_handler(self, key: str) -> FeatureLifecycleHandler | None:
        return self._handlers.get(key)

    def status(
        self,
        key: str,
        *,
        implemented: bool = True,
        available: bool = True,
        enabled: bool = False,
    ) -> FeatureState:
        handler = self._handlers.get(key)
        if not implemented:
            return FeatureState(
                key=key,
                implemented=False,
                available=False,
                enabled=enabled,
                running=False,
                healthy=False,
                owner=handler.owner_name if handler else None,
                detail="not implemented",
            )
        if handler is None:
            return FeatureState(
                key=key,
                implemented=True,
                available=available,
                enabled=enabled,
                running=False,
                healthy=available,
                owner=None,
                detail="no lifecycle handler" if available else "requirements missing",
            )
        running, healthy, detail = handler.status()
        if not available and not running:
            healthy = False
            if detail in ("", "on-demand", "stopped"):
                detail = "requirements missing"
        return FeatureState(
            key=key,
            implemented=True,
            available=available,
            enabled=enabled,
            running=running,
            healthy=healthy,
            owner=handler.owner_name,
            detail=detail,
        )

    def start(
        self,
        key: str,
        *,
        implemented: bool = True,
        available: bool = True,
        enabled: bool = True,
    ) -> LifecycleResult:
        if not implemented:
            state = self.status(key, implemented=False, available=False, enabled=enabled)
            return LifecycleResult(False, "start", f"{key} is not implemented.", state)
        if not available:
            state = self.status(key, implemented=True, available=False, enabled=enabled)
            return LifecycleResult(
                False, "start", f"Cannot start {key}: platform requirements are missing.", state
            )
        if not enabled:
            state = self.status(key, implemented=True, available=available, enabled=False)
            return LifecycleResult(
                False, "start", f"Cannot start {key}: feature is disabled in configuration.", state
            )
        handler = self._handlers.get(key)
        if handler is None:
            state = self.status(key, implemented=True, available=available, enabled=enabled)
            return LifecycleResult(
                False, "start", f"No lifecycle handler registered for {key}.", state
            )
        ok, message = handler.start()
        state = self.status(key, implemented=True, available=available, enabled=enabled)
        return LifecycleResult(ok, "start", message, state)

    def stop(
        self,
        key: str,
        *,
        implemented: bool = True,
        available: bool = True,
        enabled: bool = True,
    ) -> LifecycleResult:
        handler = self._handlers.get(key)
        if handler is None:
            state = self.status(key, implemented=implemented, available=available, enabled=enabled)
            return LifecycleResult(
                True, "stop", f"No lifecycle handler registered for {key}.", state
            )
        ok, message = handler.stop()
        state = self.status(key, implemented=implemented, available=available, enabled=enabled)
        return LifecycleResult(ok, "stop", message, state)

    def recover(
        self,
        key: str,
        *,
        implemented: bool = True,
        available: bool = True,
        enabled: bool = True,
    ) -> LifecycleResult:
        if not implemented or not available or not enabled:
            state = self.status(key, implemented=implemented, available=available, enabled=enabled)
            return LifecycleResult(
                False,
                "recover",
                f"Cannot recover {key}: feature must be implemented, available, and enabled.",
                state,
            )
        handler = self._handlers.get(key)
        if handler is None:
            state = self.status(key, implemented=implemented, available=available, enabled=enabled)
            return LifecycleResult(
                False, "recover", f"No lifecycle handler registered for {key}.", state
            )
        ok, message = handler.recover()
        state = self.status(key, implemented=implemented, available=available, enabled=enabled)
        return LifecycleResult(ok, "recover", message, state)

    def shutdown_all(self) -> list[LifecycleResult]:
        """Stop all registered handlers during application shutdown."""
        results: list[LifecycleResult] = []
        for key, handler in list(self._handlers.items()):
            running, _, _ = handler.status()
            if running:
                ok, message = handler.stop()
                results.append(LifecycleResult(ok, "stop", message, None))
        return results
