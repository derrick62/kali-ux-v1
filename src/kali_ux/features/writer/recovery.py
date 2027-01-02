"""Private backup and crash-recovery storage for Kali UX Writer."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.features.writer.adapters import AdapterError, HtmlAdapter, atomic_write_bytes
from kali_ux.features.writer.model import WriterDocument


def _ensure_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _chmod_private_file(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


@dataclass(frozen=True)
class RecoveryEntry:
    """Metadata describing a recoverable unsaved document snapshot."""

    recovery_id: str
    title: str
    original_path: Path | None
    saved_at: float
    snapshot_path: Path
    meta_path: Path


class RecoveryManager:
    """Manages atomic, owner-only crash-recovery snapshots."""

    def __init__(self, recovery_dir: Path | None = None) -> None:
        self.recovery_dir = recovery_dir or (DATA_HOME / "writer" / "recovery")
        self._html = HtmlAdapter()

    @staticmethod
    def new_session_id() -> str:
        return uuid.uuid4().hex[:12]

    def _paths_for(self, recovery_id: str) -> tuple[Path, Path]:
        safe_id = "".join(ch for ch in recovery_id if ch.isalnum() or ch in ("-", "_"))
        if not safe_id:
            raise ValueError("Invalid recovery identifier")
        return (
            self.recovery_dir / f"{safe_id}.html",
            self.recovery_dir / f"{safe_id}.json",
        )

    def write_snapshot(
        self,
        recovery_id: str,
        document: WriterDocument,
        *,
        original_path: Path | None = None,
    ) -> RecoveryEntry:
        """Atomically persist a recovery snapshot and its metadata sidecar."""
        _ensure_private_dir(self.recovery_dir)
        snapshot_path, meta_path = self._paths_for(recovery_id)
        self._html.save(document, snapshot_path)
        _chmod_private_file(snapshot_path)

        now = time.time()
        meta = {
            "version": 1,
            "recovery_id": recovery_id,
            "title": document.metadata.title or "Untitled Document",
            "original_path": str(original_path) if original_path is not None else None,
            "saved_at": now,
        }
        atomic_write_bytes(meta_path, (json.dumps(meta, indent=2) + "\n").encode("utf-8"))
        _chmod_private_file(meta_path)

        return RecoveryEntry(
            recovery_id=recovery_id,
            title=meta["title"],
            original_path=original_path,
            saved_at=now,
            snapshot_path=snapshot_path,
            meta_path=meta_path,
        )

    def list_recoverable(self) -> list[RecoveryEntry]:
        """Return valid pending recovery entries ordered newest-first."""
        if not self.recovery_dir.is_dir():
            return []
        entries: list[RecoveryEntry] = []
        for meta_path in sorted(self.recovery_dir.glob("*.json")):
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
                rec_id = str(raw.get("recovery_id") or meta_path.stem)
                snapshot_path, _ = self._paths_for(rec_id)
                if not snapshot_path.is_file():
                    continue
                orig_raw = raw.get("original_path")
                orig_path = Path(orig_raw) if isinstance(orig_raw, str) and orig_raw else None
                entries.append(
                    RecoveryEntry(
                        recovery_id=rec_id,
                        title=str(raw.get("title") or "Untitled Document"),
                        original_path=orig_path,
                        saved_at=float(raw.get("saved_at") or meta_path.stat().st_mtime),
                        snapshot_path=snapshot_path,
                        meta_path=meta_path,
                    )
                )
            except (OSError, ValueError, TypeError):
                continue
        entries.sort(key=lambda item: item.saved_at, reverse=True)
        return entries

    def load_snapshot(self, recovery_id: str) -> tuple[WriterDocument, RecoveryEntry]:
        """Load a recovery snapshot as a WriterDocument."""
        snapshot_path, meta_path = self._paths_for(recovery_id)
        if not snapshot_path.is_file():
            raise AdapterError(f"Recovery snapshot '{recovery_id}' was not found.")
        orig_path: Path | None = None
        title = "Recovered Document"
        saved_at = snapshot_path.stat().st_mtime
        if meta_path.is_file():
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if isinstance(raw.get("original_path"), str) and raw["original_path"]:
                        orig_path = Path(raw["original_path"])
                    if isinstance(raw.get("title"), str) and raw["title"]:
                        title = raw["title"]
                    if raw.get("saved_at") is not None:
                        saved_at = float(raw["saved_at"])
            except (OSError, ValueError, TypeError):
                pass
        loaded = self._html.load(snapshot_path)
        if not loaded.document.metadata.title:
            loaded.document.metadata.title = title
        entry = RecoveryEntry(
            recovery_id=recovery_id,
            title=loaded.document.metadata.title,
            original_path=orig_path,
            saved_at=saved_at,
            snapshot_path=snapshot_path,
            meta_path=meta_path,
        )
        return loaded.document, entry

    def clear_snapshot(self, recovery_id: str) -> None:
        """Delete a recovery snapshot and its metadata sidecar if present."""
        try:
            snapshot_path, meta_path = self._paths_for(recovery_id)
        except ValueError:
            return
        snapshot_path.unlink(missing_ok=True)
        meta_path.unlink(missing_ok=True)


def create_backup_copy(target: Path, backup_dir: Path | None = None) -> Path | None:
    """Create a private pre-overwrite backup copy of an existing file."""
    if not target.is_file():
        return None
    dest_dir = _ensure_private_dir(backup_dir or (DATA_HOME / "writer" / "backups"))
    safe_name = f"{target.stem}.{abs(hash(str(target.resolve()))) % 100000:05d}{target.suffix}.bak"
    backup_path = dest_dir / safe_name
    tmp_path = dest_dir / f".{safe_name}.tmp"
    try:
        shutil.copy2(target, tmp_path)
        _chmod_private_file(tmp_path)
        tmp_path.replace(backup_path)
        return backup_path
    except OSError:
        tmp_path.unlink(missing_ok=True)
        return None
