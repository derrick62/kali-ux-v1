"""Recent document tracking via local XDG data storage and optional Gtk.RecentManager."""

from __future__ import annotations

import json
import mimetypes
import os
import time
from dataclasses import dataclass
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.features.writer.adapters import atomic_write_bytes


@dataclass(frozen=True)
class RecentDocument:
    """A recently opened or saved Writer document."""

    path: Path
    title: str
    mime_type: str
    accessed_at: float

    @property
    def uri(self) -> str:
        return self.path.resolve().as_uri()


def register_with_gtk_recent_manager(
    path: Path,
    *,
    title: str | None = None,
    mime_type: str | None = None,
) -> bool:
    """Best-effort registration with XDG/GTK Gtk.RecentManager (recently-used.xbel)."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk

        manager = Gtk.RecentManager.get_default()
        if manager is None:
            return False
        resolved = path.resolve()
        guessed_mime = mime_type or mimetypes.guess_type(str(resolved))[0] or "text/plain"
        data = Gtk.RecentData()
        data.display_name = title or resolved.name
        data.mime_type = guessed_mime
        data.app_name = "Kali UX Writer"
        data.app_exec = "kali-ux writer %u"
        data.groups = ["kali-ux-writer", "Office"]
        return bool(manager.add_full(resolved.as_uri(), data))
    except Exception:
        return False


class RecentDocumentsStore:
    """Bounded, private recent-documents list backed by XDG data dir."""

    def __init__(
        self,
        store_path: Path | None = None,
        *,
        max_items: int = 15,
        sync_gtk_recent: bool = False,
    ) -> None:
        self.store_path = store_path or (DATA_HOME / "writer" / "recent.json")
        self.max_items = max(1, max_items)
        self.sync_gtk_recent = sync_gtk_recent

    def _load_raw(self) -> list[RecentDocument]:
        if not self.store_path.is_file():
            return []
        try:
            payload = json.loads(self.store_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            return []
        items: list[RecentDocument] = []
        for entry in payload["items"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                continue
            try:
                items.append(
                    RecentDocument(
                        path=Path(entry["path"]),
                        title=str(entry.get("title") or Path(entry["path"]).name),
                        mime_type=str(entry.get("mime_type") or "text/plain"),
                        accessed_at=float(entry.get("accessed_at") or 0.0),
                    )
                )
            except (ValueError, TypeError):
                continue
        return items

    def _save_raw(self, items: list[RecentDocument]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "items": [
                {
                    "path": str(item.path),
                    "title": item.title,
                    "mime_type": item.mime_type,
                    "accessed_at": item.accessed_at,
                }
                for item in items[: self.max_items]
            ],
        }
        atomic_write_bytes(
            self.store_path,
            (json.dumps(payload, indent=2) + "\n").encode("utf-8"),
        )
        try:
            os.chmod(self.store_path, 0o600)
        except OSError:
            pass

    def record(
        self,
        path: Path,
        *,
        title: str | None = None,
        mime_type: str | None = None,
    ) -> RecentDocument:
        resolved = path.expanduser().resolve()
        guessed_mime = mime_type or mimetypes.guess_type(str(resolved))[0] or "text/plain"
        entry = RecentDocument(
            path=resolved,
            title=title or resolved.name,
            mime_type=guessed_mime,
            accessed_at=time.time(),
        )
        existing = [item for item in self._load_raw() if item.path != resolved]
        updated = [entry, *existing][: self.max_items]
        self._save_raw(updated)
        if self.sync_gtk_recent:
            register_with_gtk_recent_manager(resolved, title=entry.title, mime_type=guessed_mime)
        return entry

    def list_recent(
        self,
        *,
        limit: int | None = None,
        existing_only: bool = True,
    ) -> list[RecentDocument]:
        items = self._load_raw()
        if existing_only:
            items = [item for item in items if item.path.is_file()]
        items.sort(key=lambda item: item.accessed_at, reverse=True)
        if limit is not None:
            return items[:limit]
        return items

    def remove(self, path: Path) -> bool:
        resolved = path.expanduser().resolve()
        items = self._load_raw()
        filtered = [item for item in items if item.path != resolved]
        if len(filtered) == len(items):
            return False
        self._save_raw(filtered)
        return True

    def clear(self) -> None:
        self._save_raw([])
