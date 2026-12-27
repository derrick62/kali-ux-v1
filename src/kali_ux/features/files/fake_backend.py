"""In-memory fake file operations backend for deterministic unit tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from kali_ux.features.files.model import FileItem, Location
from kali_ux.features.files.operations import (
    ConflictPolicy,
    OperationResult,
    OperationStatus,
)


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
