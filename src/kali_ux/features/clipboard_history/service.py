"""Privacy-first clipboard history model. Monitoring is opt-in and backend-driven."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from hashlib import sha256
from time import time


DEFAULT_EXCLUDED_CLASSES = ("keepassxc", "1password", "bitwarden", "pass")


@dataclass(frozen=True)
class Clip:
    digest: str
    text: str
    captured_at: float
    pinned: bool = False


class ClipboardHistory:
    def __init__(
        self,
        max_items: int = 50,
        max_item_bytes: int = 65536,
        excluded_classes: tuple[str, ...] = DEFAULT_EXCLUDED_CLASSES,
    ):
        self.max_items = max(1, min(max_items, 500))
        self.max_item_bytes = max(1, min(max_item_bytes, 1048576))
        self.excluded_classes = tuple(cls.casefold() for cls in excluded_classes if cls)
        self._items: deque[Clip] = deque()

    def is_excluded_source(self, source_class: str | None) -> bool:
        if not source_class:
            return False
        normalized = source_class.casefold()
        return any(excluded in normalized for excluded in self.excluded_classes)

    def add(
        self,
        text: str,
        *,
        sensitive: bool = False,
        source_class: str | None = None,
    ) -> bool:
        if (
            sensitive
            or self.is_excluded_source(source_class)
            or not isinstance(text, str)
            or not text
            or len(text.encode("utf-8")) > self.max_item_bytes
        ):
            return False
        digest = sha256(text.encode()).hexdigest()
        existing = next((x for x in self._items if x.digest == digest), None)
        was_pinned = existing.pinned if existing is not None else False
        if self._items and self._items[0].digest == digest:
            return False
        self._items = deque(x for x in self._items if x.digest != digest)
        self._items.appendleft(Clip(digest, text, time(), pinned=was_pinned))
        while len(self._items) > self.max_items:
            # Prefer evicting oldest unpinned item
            evicted = False
            for idx in range(len(self._items) - 1, -1, -1):
                if not self._items[idx].pinned:
                    del self._items[idx]
                    evicted = True
                    break
            if not evicted:
                self._items.pop()
        return True

    def pin(self, digest: str, pinned: bool = True) -> bool:
        updated: list[Clip] = []
        found = False
        for item in self._items:
            if item.digest == digest:
                found = True
                updated.append(Clip(item.digest, item.text, item.captured_at, pinned=pinned))
            else:
                updated.append(item)
        if found:
            self._items = deque(updated)
        return found

    def search(self, query: str = "") -> list[Clip]:
        needle = query.casefold()
        matches = [x for x in self._items if needle in x.text.casefold()]
        return sorted(matches, key=lambda item: (not item.pinned,))

    def clear(self, *, keep_pinned: bool = False) -> None:
        if keep_pinned:
            self._items = deque(x for x in self._items if x.pinned)
        else:
            self._items.clear()

    def snapshot(self) -> list[dict[str, object]]:
        return [
            {"text": x.text, "captured_at": x.captured_at, "pinned": x.pinned}
            for x in self._items
        ]
