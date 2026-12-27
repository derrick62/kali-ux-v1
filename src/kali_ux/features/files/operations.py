"""File-operation contracts and fake in-memory backend for unit testing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import PurePosixPath
from typing import Protocol

from kali_ux.features.files.model import (
    HOME_URI,
    TRASH_URI,
    FileItem,
    Location,
    TabLoadState,
    TabState,
)


class OperationStatus(str, Enum):
    """Outcome of a filesystem operation."""

    COMPLETED = "completed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    CONFLICT = "conflict"
    FAILED = "failed"


class ConflictPolicy(str, Enum):
    """How copy/move operations handle existing destination names."""

    ASK = "ask"
    SKIP = "skip"
    REPLACE = "replace"
    KEEP_BOTH = "keep_both"


class ClipboardMode(str, Enum):
    """Pending file-clipboard transfer intent."""

    COPY = "copy"
    CUT = "cut"


@dataclass
class FileClipboard:
    """Window-local in-memory file clipboard holding copied or cut item URIs.

    Cross-window and desktop clipboard bridging (e.g. x-special/gnome-copied-files
    with Thunar) is intentionally deferred to a future integration pass.
    """

    mode: ClipboardMode | None = None
    uris: tuple[str, ...] = ()

    @property
    def has_items(self) -> bool:
        return self.mode is not None and bool(self.uris)

    def set_copy(self, uris: list[str] | tuple[str, ...]) -> None:
        cleaned = tuple(dict.fromkeys(uris))
        if not cleaned:
            self.clear()
            return
        self.mode = ClipboardMode.COPY
        self.uris = cleaned

    def set_cut(self, uris: list[str] | tuple[str, ...]) -> None:
        cleaned = tuple(dict.fromkeys(uris))
        if not cleaned:
            self.clear()
            return
        self.mode = ClipboardMode.CUT
        self.uris = cleaned

    def clear(self) -> None:
        self.mode = None
        self.uris = ()


def encode_gnome_copied_files(mode: ClipboardMode, uris: Sequence[str]) -> str:
    """Encode URIs in x-special/gnome-copied-files format (compatible with Thunar/Nautilus)."""
    action = "cut" if mode == ClipboardMode.CUT else "copy"
    cleaned = [u.strip() for u in uris if u and u.strip()]
    return "\n".join([action, *cleaned])


def decode_gnome_copied_files(raw: str) -> tuple[ClipboardMode, tuple[str, ...]] | None:
    """Parse x-special/gnome-copied-files payload into (ClipboardMode, uris)."""
    lines = [line.strip() for line in raw.replace("\r\n", "\n").splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    action = lines[0].lower()
    if action == "copy":
        mode = ClipboardMode.COPY
    elif action == "cut":
        mode = ClipboardMode.CUT
    else:
        return None
    uris = tuple(dict.fromkeys(line for line in lines[1:] if "://" in line))
    if not uris:
        return None
    return mode, uris


def encode_uri_list(uris: Sequence[str]) -> str:
    """Encode URIs in standard text/uri-list format (RFC 2483)."""
    cleaned = [u.strip() for u in uris if u and u.strip()]
    return "\r\n".join(cleaned) + ("\r\n" if cleaned else "")


def decode_uri_list(raw: str) -> tuple[str, ...]:
    """Decode text/uri-list payload, skipping comments and blank lines."""
    uris: list[str] = []
    for line in raw.replace("\r\n", "\n").splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        if "://" in cleaned or cleaned.startswith("/"):
            uris.append(Location.from_uri(cleaned).uri)
    return tuple(dict.fromkeys(uris))


@dataclass(frozen=True)
class UndoRecord:
    """Reversible file operation record for Ctrl+Z undo."""

    kind: str  # "rename" | "move"
    description: str
    # For rename: source_uri=new_uri, target_value=old_name
    # For move:   moved_pairs=((new_uri, original_parent_uri), ...)
    source_uri: str | None = None
    target_value: str | None = None
    moved_pairs: tuple[tuple[str, str], ...] = ()


def resolve_drop_transfer(
    drag_uris: Sequence[str],
    dest_dir_uri: str,
    *,
    copy_requested: bool = False,
) -> tuple[ClipboardMode, tuple[str, ...]] | None:
    """Determine valid transfer mode and filtered URIs for a drag-and-drop target."""
    if not drag_uris or not dest_dir_uri or dest_dir_uri == HOME_URI:
        return None
    filtered: list[str] = []
    for uri in drag_uris:
        if not uri or uri == dest_dir_uri:
            continue
        loc = Location.from_uri(uri)
        parent = loc.parent()
        if not copy_requested and parent is not None and parent.uri == dest_dir_uri:
            # Dropping an item onto its own current parent directory as a move is a no-op.
            continue
        filtered.append(uri)
    if not filtered:
        return None
    mode = ClipboardMode.COPY if copy_requested else ClipboardMode.CUT
    return mode, tuple(dict.fromkeys(filtered))


@dataclass(frozen=True)
class OperationProgress:
    """Progress snapshot for long-running copy, move, delete, or trash operations."""

    operation: str
    current_index: int
    total_items: int
    current_name: str
    bytes_done: int = 0
    bytes_total: int = 0
    bytes_per_second: float = 0.0
    eta_seconds: float | None = None

    @property
    def fraction(self) -> float:
        if self.bytes_total > 0:
            return min(1.0, max(0.0, self.bytes_done / self.bytes_total))
        if self.total_items <= 0:
            return 0.0
        return min(1.0, max(0.0, self.current_index / self.total_items))

    @property
    def percent(self) -> int:
        return int(round(self.fraction * 100))


def format_eta(seconds: float | None) -> str:
    """Format an estimated remaining time concisely (e.g. '~4s left', '~2m 10s left')."""
    if seconds is None or seconds < 0:
        return ""
    secs = int(round(seconds))
    if secs < 1:
        return "<1s left"
    if secs < 60:
        return f"~{secs}s left"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"~{mins}m {rem}s left" if rem else f"~{mins}m left"
    hours, mins = divmod(mins, 60)
    return f"~{hours}h {mins}m left"


def format_transfer_rate(bytes_per_second: float) -> str:
    """Format transfer throughput (e.g. '48.2 MB/s')."""
    if bytes_per_second <= 0:
        return ""
    if bytes_per_second < 1024:
        return f"{int(bytes_per_second)} B/s"
    val = bytes_per_second
    for unit in ("KB/s", "MB/s", "GB/s"):
        val /= 1024.0
        if val < 1024.0:
            return f"{val:.1f} {unit}"
    return f"{val:.1f} TB/s"


def format_transfer_summary(progress: OperationProgress) -> str:
    """Format live transfer metrics (percentage, bytes, speed, ETA) for the transfer card."""
    parts: list[str] = [f"{progress.percent}%"]
    if progress.bytes_total > 0:
        def _fmt(b: int) -> str:
            if b < 1024:
                return f"{b} B"
            v = float(b)
            for u in ("KB", "MB", "GB", "TB"):
                v /= 1024.0
                if v < 1024.0:
                    return f"{v:.1f} {u}"
            return f"{v:.1f} PB"

        parts.append(f"{_fmt(progress.bytes_done)} / {_fmt(progress.bytes_total)}")
    rate = format_transfer_rate(progress.bytes_per_second)
    if rate:
        parts.append(rate)
    eta = format_eta(progress.eta_seconds)
    if eta:
        parts.append(eta)
    return " · ".join(parts)


@dataclass(frozen=True)
class ActionAvailability:
    """Selection-, location-, and clipboard-derived action enablement."""

    can_create_folder: bool = False
    can_rename: bool = False
    can_cut: bool = False
    can_copy: bool = False
    can_paste: bool = False
    can_trash: bool = False
    can_permanent_delete: bool = False
    can_restore_from_trash: bool = False
    can_empty_trash: bool = False
    can_open_terminal: bool = False


def compute_action_availability(
    tab: TabState | None,
    clipboard: FileClipboard,
    *,
    busy: bool = False,
) -> ActionAvailability:
    """Derive which file actions are currently valid without implying unsupported capability."""
    if tab is None or busy:
        return ActionAvailability()

    if tab.location.uri == TRASH_URI:
        sel_count = len(tab.selection)
        has_items = bool(tab.items)
        return ActionAvailability(
            can_permanent_delete=(sel_count >= 1),
            can_restore_from_trash=(sel_count >= 1),
            can_empty_trash=has_items,
        )

    is_writable_dir = (
        tab.location.uri != HOME_URI
        and not tab.location.is_virtual
        and tab.load_state in (TabLoadState.READY, TabLoadState.EMPTY)
    )
    if not is_writable_dir:
        return ActionAvailability()
    sel_count = len(tab.selection)
    return ActionAvailability(
        can_create_folder=True,
        can_rename=(sel_count == 1),
        can_cut=(sel_count >= 1),
        can_copy=(sel_count >= 1),
        can_paste=clipboard.has_items,
        can_trash=(sel_count >= 1),
        can_permanent_delete=(sel_count >= 1),
        can_open_terminal=(tab.location.posix_path is not None),
    )


def is_same_folder_copy(
    mode: ClipboardMode | None,
    uris: Sequence[str],
    dest_dir_uri: str,
) -> bool:
    """Return True if pasting a COPY clipboard back into the exact same parent directory."""
    if mode != ClipboardMode.COPY or not uris or not dest_dir_uri:
        return False
    for uri in uris:
        parent = Location.from_uri(uri).parent()
        if parent is not None and parent.uri == dest_dir_uri:
            return True
    return False


def unique_copy_name(name: str, existing_names: set[str], *, is_dir: bool = False) -> str:
    """Generate a non-colliding 'Keep Both' name while preserving file extensions."""
    if not is_dir and "." in name and not name.startswith("."):
        stem, suffix = name.rsplit(".", 1)
        dot_suffix = f".{suffix}"
    else:
        stem, dot_suffix = name, ""

    candidate = f"{stem} (copy){dot_suffix}"
    counter = 2
    while candidate in existing_names:
        candidate = f"{stem} (copy {counter}){dot_suffix}"
        counter += 1
    return candidate


@dataclass(frozen=True)
class OperationResult:
    """Structured result for any file operation."""

    status: OperationStatus
    affected_uris: tuple[str, ...] = ()
    error_message: str | None = None
    conflict_uris: tuple[str, ...] = ()


class FileOperationsBackend(Protocol):
    """Abstract filesystem operations backend (implemented via GIO in later phases)."""

    def list_directory(self, uri: str) -> list[FileItem]: ...

    def create_folder(self, parent_uri: str, name: str) -> OperationResult: ...

    def rename(self, uri: str, new_name: str) -> OperationResult: ...

    def copy(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> OperationResult: ...

    def move(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> OperationResult: ...

    def move_to_trash(self, uris: list[str]) -> OperationResult: ...


@dataclass
class FakeFileOperationsBackend:
    """In-memory fake backend for deterministic unit tests without disk or GIO I/O."""

    directories: dict[str, list[FileItem]] = field(default_factory=dict)
    inaccessible_uris: set[str] = field(default_factory=set)
    trashed_uris: list[str] = field(default_factory=list)

    def list_directory(self, uri: str) -> list[FileItem]:
        if uri in self.inaccessible_uris:
            raise PermissionError(f"Permission denied: {uri}")
        if uri not in self.directories:
            raise FileNotFoundError(f"Location not found: {uri}")
        return list(self.directories[uri])

    def create_folder(self, parent_uri: str, name: str) -> OperationResult:
        cleaned = name.strip()
        if not cleaned or "/" in cleaned:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Folder name is invalid.",
            )
        if parent_uri not in self.directories:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Parent directory does not exist.",
            )
        parent_loc = Location.from_uri(parent_uri)
        parent_path = parent_loc.posix_path
        if parent_path is None:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Cannot create folder inside a virtual location.",
            )
        new_loc = Location.from_path(PurePosixPath(parent_path) / cleaned)
        existing = self.directories[parent_uri]
        if any(item.name == cleaned for item in existing):
            return OperationResult(
                status=OperationStatus.CONFLICT,
                conflict_uris=(new_loc.uri,),
                error_message=f"'{cleaned}' already exists.",
            )
        existing.append(
            FileItem(
                uri=new_loc.uri,
                name=cleaned,
                is_dir=True,
                mime_type="inode/directory",
            )
        )
        self.directories[new_loc.uri] = []
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=(new_loc.uri,))

    def rename(self, uri: str, new_name: str) -> OperationResult:
        cleaned = new_name.strip()
        if not cleaned or "/" in cleaned:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="New name is invalid.",
            )
        loc = Location.from_uri(uri)
        parent = loc.parent()
        if parent is None or parent.uri not in self.directories:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Item parent not found.",
            )
        entries = self.directories[parent.uri]
        if any(item.name == cleaned for item in entries):
            return OperationResult(
                status=OperationStatus.CONFLICT,
                error_message=f"'{cleaned}' already exists.",
            )
        for idx, item in enumerate(entries):
            if item.uri == uri:
                assert parent.posix_path is not None
                renamed_loc = Location.from_path(PurePosixPath(parent.posix_path) / cleaned)
                entries[idx] = FileItem(
                    uri=renamed_loc.uri,
                    name=cleaned,
                    is_dir=item.is_dir,
                    size=item.size,
                    modified_ts=item.modified_ts,
                    mime_type=item.mime_type,
                    is_hidden=cleaned.startswith("."),
                    is_symlink=item.is_symlink,
                )
                if item.is_dir and uri in self.directories:
                    self.directories[renamed_loc.uri] = self.directories.pop(uri)
                return OperationResult(
                    status=OperationStatus.COMPLETED,
                    affected_uris=(renamed_loc.uri,),
                )
        return OperationResult(status=OperationStatus.FAILED, error_message="Item not found.")

    def copy(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> OperationResult:
        return self._transfer(source_uris, dest_dir_uri, move=False, conflict=conflict)

    def move(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        conflict: ConflictPolicy = ConflictPolicy.ASK,
    ) -> OperationResult:
        return self._transfer(source_uris, dest_dir_uri, move=True, conflict=conflict)

    def move_to_trash(self, uris: list[str]) -> OperationResult:
        affected: list[str] = []
        for uri in uris:
            loc = Location.from_uri(uri)
            parent = loc.parent()
            if parent is None or parent.uri not in self.directories:
                continue
            before = len(self.directories[parent.uri])
            self.directories[parent.uri] = [
                item for item in self.directories[parent.uri] if item.uri != uri
            ]
            if len(self.directories[parent.uri]) < before:
                self.trashed_uris.append(uri)
                affected.append(uri)
        if not affected:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="No matching items to move to Trash.",
            )
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))

    def _transfer(
        self,
        source_uris: list[str],
        dest_dir_uri: str,
        *,
        move: bool,
        conflict: ConflictPolicy,
    ) -> OperationResult:
        if dest_dir_uri not in self.directories:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Destination directory does not exist.",
            )
        dest_loc = Location.from_uri(dest_dir_uri)
        dest_path = dest_loc.posix_path
        if dest_path is None:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Destination is not a filesystem directory.",
            )
        dest_entries = self.directories[dest_dir_uri]
        affected: list[str] = []
        conflicts: list[str] = []

        for src_uri in source_uris:
            src_loc = Location.from_uri(src_uri)
            src_parent = src_loc.parent()
            if src_parent is None or src_parent.uri not in self.directories:
                continue
            src_item = next(
                (item for item in self.directories[src_parent.uri] if item.uri == src_uri),
                None,
            )
            if src_item is None:
                continue

            target_name = src_item.name
            existing_names = {item.name for item in dest_entries}
            if target_name in existing_names:
                if conflict == ConflictPolicy.ASK:
                    conflicts.append(src_uri)
                    continue
                if conflict == ConflictPolicy.SKIP:
                    continue
                if conflict == ConflictPolicy.REPLACE:
                    dest_entries[:] = [i for i in dest_entries if i.name != target_name]
                elif conflict == ConflictPolicy.KEEP_BOTH:
                    target_name = f"{target_name} (copy)"

            target_loc = Location.from_path(PurePosixPath(dest_path) / target_name)
            dest_entries.append(
                FileItem(
                    uri=target_loc.uri,
                    name=target_name,
                    is_dir=src_item.is_dir,
                    size=src_item.size,
                    modified_ts=src_item.modified_ts,
                    mime_type=src_item.mime_type,
                    is_hidden=src_item.is_hidden,
                    is_symlink=src_item.is_symlink,
                )
            )
            if move:
                self.directories[src_parent.uri] = [
                    i for i in self.directories[src_parent.uri] if i.uri != src_uri
                ]
            affected.append(target_loc.uri)

        if conflicts:
            return OperationResult(
                status=OperationStatus.CONFLICT,
                affected_uris=tuple(affected),
                conflict_uris=tuple(conflicts),
                error_message="Destination already contains one or more items.",
            )
        return OperationResult(status=OperationStatus.COMPLETED, affected_uris=tuple(affected))
