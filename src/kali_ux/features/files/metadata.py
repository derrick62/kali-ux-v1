"""Metadata, permissions formatting, and safe freedesktop thumbnail lookup."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kali_ux.features.files.model import FileItem

PREVIEWABLE_IMAGE_MIMES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "image/bmp",
        "image/svg+xml",
    }
)
PREVIEWABLE_TEXT_MIMES: frozenset[str] = frozenset(
    {
        "application/json",
        "application/xml",
        "application/x-shellscript",
        "application/toml",
        "application/x-yaml",
        "application/yaml",
        "application/javascript",
    }
)
MAX_DIRECT_IMAGE_PREVIEW_BYTES = 10 * 1024 * 1024  # 10 MB safety bound
MAX_TEXT_PREVIEW_BYTES = 2048
MAX_TEXT_PREVIEW_LINES = 16


@dataclass(frozen=True)
class ItemDetails:
    """Detailed attributes displayed for a single selected item."""

    uri: str
    name: str
    mime_type: str
    size: int
    modified_ts: float | None = None
    permissions: str | None = None
    owner: str | None = None
    thumbnail_path: str | None = None
    text_preview: str | None = None
    symlink_target: str | None = None


@dataclass(frozen=True)
class SelectionSummary:
    """Aggregate summary shown in the status bar and Details pane."""

    item_count: int
    folder_count: int
    file_count: int
    total_size_bytes: int
    single_item: FileItem | None = None


def summarize_selection(items: Sequence[FileItem]) -> SelectionSummary:
    """Compute aggregate counts and byte size for a selection."""
    folder_count = sum(1 for item in items if item.is_dir)
    file_count = len(items) - folder_count
    total_size = sum(max(0, item.size) for item in items if not item.is_dir)
    single = items[0] if len(items) == 1 else None
    return SelectionSummary(
        item_count=len(items),
        folder_count=folder_count,
        file_count=file_count,
        total_size_bytes=total_size,
        single_item=single,
    )


def format_unix_mode(mode: int | None) -> str | None:
    """Format a POSIX st_mode integer into a human-readable rwx string."""
    if mode is None or mode <= 0:
        return None
    try:
        return stat.filemode(mode)
    except (TypeError, ValueError):
        return None


def is_previewable_text_mime(mime_type: str) -> bool:
    """Return True if mime_type is a safe plain-text/code/config type."""
    lowered = mime_type.lower()
    return lowered.startswith("text/") or lowered in PREVIEWABLE_TEXT_MIMES


def read_safe_text_preview(
    path: Path | str,
    *,
    max_bytes: int = MAX_TEXT_PREVIEW_BYTES,
    max_lines: int = MAX_TEXT_PREVIEW_LINES,
) -> str | None:
    """Read a bounded UTF-8 text snippet without executing or loading large files."""
    try:
        with open(path, "rb") as fh:
            chunk = fh.read(max_bytes + 1)
    except OSError:
        return None
    if not chunk or b"\x00" in chunk:
        return None
    truncated = len(chunk) > max_bytes
    text = chunk[:max_bytes].decode("utf-8", errors="replace")
    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True
    snippet = "\n".join(lines).strip()
    if not snippet:
        return None
    return f"{snippet}\n…" if truncated else snippet


def freedesktop_thumbnail_path(
    uri: str,
    *,
    cache_dir: Path | None = None,
) -> Path | None:
    """Locate an existing freedesktop.org cached thumbnail for a URI (large then normal).

    Never executes files or mutates the thumbnail cache.
    """
    base = cache_dir or Path(
        os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))
    ) / "thumbnails"
    digest = hashlib.md5(uri.encode("utf-8"), usedforsecurity=False).hexdigest()
    filename = f"{digest}.png"
    for bucket in ("large", "normal"):
        candidate = base / bucket / filename
        if candidate.is_file():
            return candidate
    return None


class MetadataProvider(Protocol):
    """Abstract metadata/thumbnail provider."""

    def get_details(self, uri: str) -> ItemDetails | None: ...


@dataclass
class FakeMetadataProvider:
    """In-memory metadata provider for unit tests."""

    records: dict[str, ItemDetails] = field(default_factory=dict)

    def get_details(self, uri: str) -> ItemDetails | None:
        return self.records.get(uri)


class GioMetadataProvider:
    """Read-only GIO metadata and freedesktop thumbnail resolver."""

    ATTRIBUTES = ",".join(
        (
            "standard::display-name",
            "standard::name",
            "standard::type",
            "standard::content-type",
            "standard::size",
            "standard::symlink-target",
            "time::modified",
            "unix::mode",
            "owner::user",
        )
    )

    def __init__(self, *, thumbnail_cache_dir: Path | None = None) -> None:
        self._thumbnail_cache_dir = thumbnail_cache_dir

    def get_details(self, uri: str) -> ItemDetails | None:
        try:
            from gi.repository import Gio
        except ImportError:
            return None

        gfile = Gio.File.new_for_uri(uri)
        try:
            info = gfile.query_info(
                self.ATTRIBUTES,
                Gio.FileQueryInfoFlags.NONE,
                None,
            )
        except Exception:
            return None

        name = info.get_display_name() or info.get_name() or uri
        is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
        mime = info.get_content_type() or (
            "inode/directory" if is_dir else "application/octet-stream"
        )
        size = 0 if is_dir else max(0, int(info.get_size()))
        mtime = info.get_attribute_uint64("time::modified")
        mode = info.get_attribute_uint32("unix::mode")
        owner = info.get_attribute_string("owner::user")

        thumb = freedesktop_thumbnail_path(uri, cache_dir=self._thumbnail_cache_dir)
        thumb_str = str(thumb) if thumb is not None else None
        local_path = gfile.get_path()
        if (
            thumb_str is None
            and not is_dir
            and mime in PREVIEWABLE_IMAGE_MIMES
            and 0 < size <= MAX_DIRECT_IMAGE_PREVIEW_BYTES
            and local_path
            and os.path.isfile(local_path)
        ):
            thumb_str = local_path

        text_snippet: str | None = None
        if (
            not is_dir
            and thumb_str is None
            and is_previewable_text_mime(mime)
            and local_path
            and os.path.isfile(local_path)
        ):
            text_snippet = read_safe_text_preview(local_path)

        return ItemDetails(
            uri=uri,
            name=name,
            mime_type=mime,
            size=size,
            modified_ts=float(mtime) if mtime else None,
            permissions=format_unix_mode(int(mode) if mode else None),
            owner=owner or None,
            thumbnail_path=thumb_str,
            text_preview=text_snippet,
            symlink_target=info.get_symlink_target() or None,
        )
