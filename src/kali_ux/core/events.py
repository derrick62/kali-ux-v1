"""Lightweight synchronous in-process event bus (no GTK dependency)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Event:
    """Normalized internal event published on EventBus."""

    topic: str
    payload: dict[str, Any] = field(default_factory=dict)


EventHandler = Callable[[Event], None]


class EventBus:
    """Simple topic-based pub/sub bus for decoupling services and UI."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: EventHandler) -> Callable[[], None]:
        handlers = self._subscribers[topic]
        if handler not in handlers:
            handlers.append(handler)
        return lambda: self.unsubscribe(topic, handler)

    def unsubscribe(self, topic: str, handler: EventHandler) -> None:
        handlers = self._subscribers.get(topic)
        if not handlers:
            return
        try:
            handlers.remove(handler)
        except ValueError:
            pass

    def publish(self, topic: str, **payload: Any) -> int:
        event = Event(topic=topic, payload=payload)
        delivered = 0
        for handler in list(self._subscribers.get(topic, ())):
            handler(event)
            delivered += 1
        return delivered
