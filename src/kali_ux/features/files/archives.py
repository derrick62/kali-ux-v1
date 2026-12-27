"""Safe, async-ready archive compression and extraction for Kali UX Files.

Supports .zip, .tar, .tar.gz/.tgz, .tar.xz/.txz, and .tar.bz2/.tbz2 using
Python's standard library (zero external plugin dependencies), plus optional
.7z extraction when 7z is installed. Includes path-traversal (zip-slip)
protection and automatic tarbomb wrapping.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

from kali_ux.features.files.model import Location
from kali_ux.features.files.operations import (
    OperationProgress,
    OperationResult,
    OperationStatus,
    unique_copy_name,
)

ARCHIVE_SUFFIXES: tuple[str, ...] = (
    ".tar.gz",
    ".tar.xz",
    ".tar.bz2",
    ".tgz",
    ".txz",
    ".tbz2",
    ".zip",
    ".tar",
    ".7z",
)
COMPRESS_FORMATS: tuple[str, ...] = ("zip", "tar.gz", "tar.xz")


def is_archive_name(name: str) -> bool:
    """Return True if filename has a supported archive extension."""
    lowered = name.lower()
    return any(lowered.endswith(ext) for ext in ARCHIVE_SUFFIXES)


def strip_archive_suffix(name: str) -> str:
    """Remove the archive extension from name to derive a clean folder stem."""
    lowered = name.lower()
    for ext in ARCHIVE_SUFFIXES:
        if lowered.endswith(ext):
            stem = name[: -len(ext)]
            return stem or "extracted"
    return Path(name).stem or "extracted"


def _is_within_directory(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _top_level_entries(names: list[str]) -> set[str]:
    tops: set[str] = set()
    for raw in names:
        cleaned = raw.lstrip("./").strip("/")
        if not cleaned:
            continue
        tops.add(cleaned.split("/", 1)[0])
    return tops


def _collect_local_files(source_paths: list[Path]) -> list[tuple[Path, str]]:
    """Collect (abs_path, arcname) pairs for compression."""
    entries: list[tuple[Path, str]] = []
    for src in source_paths:
        if src.is_dir() and not src.is_symlink():
            root_name = src.name
            has_children = False
            for dirpath, dirnames, filenames in os.walk(src):
                rel_dir = Path(dirpath).relative_to(src.parent)
                if not dirnames and not filenames:
                    entries.append((Path(dirpath), str(rel_dir)))
                    has_children = True
                for fname in filenames:
                    full = Path(dirpath) / fname
                    entries.append((full, str(rel_dir / fname)))
                    has_children = True
            if not has_children:
                entries.append((src, root_name))
        else:
            entries.append((src, src.name))
    return entries


def compress_items(
    source_uris: list[str],
    dest_archive_path: Path | str,
    *,
    fmt: str = "zip",
    cancellable=None,
    on_progress: Callable[[OperationProgress], None] | None = None,
) -> OperationResult:
    """Compress local files/folders into a .zip, .tar.gz, or .tar.xz archive."""
    if not source_uris:
        return OperationResult(status=OperationStatus.FAILED, error_message="No items to compress.")
    if fmt not in COMPRESS_FORMATS:
        return OperationResult(status=OperationStatus.FAILED, error_message=f"Unsupported format: {fmt}")

    sources: list[Path] = []
    for uri in source_uris:
        p = Location.from_uri(uri).posix_path
        if not p or not os.path.exists(p):
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=f"Source not found: {uri}",
            )
        sources.append(Path(p))

    archive_path = Path(dest_archive_path)
    entries = _collect_local_files(sources)
    total = max(1, len(entries))
    t0 = time.monotonic()

    try:
        if fmt == "zip":
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for idx, (full_path, arcname) in enumerate(entries, start=1):
                    if cancellable is not None and cancellable.is_cancelled():
                        archive_path.unlink(missing_ok=True)
                        return OperationResult(status=OperationStatus.CANCELLED)
                    if on_progress is not None:
                        elapsed = max(0.001, time.monotonic() - t0)
                        on_progress(
                            OperationProgress(
                                operation="compress",
                                current_index=idx,
                                total_items=total,
                                current_name=full_path.name,
                                eta_seconds=((total - idx) * (elapsed / idx)) if idx < total else 0.0,
                            )
                        )
                    zf.write(full_path, arcname)
        else:
            mode = "w:gz" if fmt == "tar.gz" else "w:xz"
            with tarfile.open(archive_path, mode) as tf:  # type: ignore[call-overload]
                for idx, (full_path, arcname) in enumerate(entries, start=1):
                    if cancellable is not None and cancellable.is_cancelled():
                        archive_path.unlink(missing_ok=True)
                        return OperationResult(status=OperationStatus.CANCELLED)
                    if on_progress is not None:
                        elapsed = max(0.001, time.monotonic() - t0)
                        on_progress(
                            OperationProgress(
                                operation="compress",
                                current_index=idx,
                                total_items=total,
                                current_name=full_path.name,
                                eta_seconds=((total - idx) * (elapsed / idx)) if idx < total else 0.0,
                            )
                        )
                    tf.add(full_path, arcname=arcname, recursive=False)
    except (OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
        archive_path.unlink(missing_ok=True)
        return OperationResult(status=OperationStatus.FAILED, error_message=str(exc))

    return OperationResult(
        status=OperationStatus.COMPLETED,
        affected_uris=(Location.from_path(archive_path).uri,),
    )


def extract_archive(
    archive_uri: str,
    dest_dir_uri: str | None = None,
    *,
    cancellable=None,
    on_progress: Callable[[OperationProgress], None] | None = None,
) -> OperationResult:
    """Extract an archive safely (with zip-slip & tarbomb protection)."""
    src_str = Location.from_uri(archive_uri).posix_path
    if not src_str or not os.path.isfile(src_str):
        return OperationResult(status=OperationStatus.FAILED, error_message="Archive file not found.")
    src_path = Path(src_str)

    if dest_dir_uri:
        dst_str = Location.from_uri(dest_dir_uri).posix_path
        if not dst_str or not os.path.isdir(dst_str):
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Destination directory does not exist.",
            )
        base_dir = Path(dst_str)
    else:
        base_dir = src_path.parent

    lowered = src_path.name.lower()

    if lowered.endswith(".7z"):
        exe = shutil.which("7z") or shutil.which("7za")
        if not exe:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message="Install 'p7zip-full' (7z) to extract .7z archives.",
            )
        out_name = strip_archive_suffix(src_path.name)
        existing = {p.name for p in base_dir.iterdir()}
        if out_name in existing:
            out_name = unique_copy_name(out_name, existing, is_dir=True)
        out_dir = base_dir / out_name
        out_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run([exe, "x", f"-o{out_dir}", "-y", str(src_path)], capture_output=True, text=True)
        if proc.returncode != 0:
            return OperationResult(
                status=OperationStatus.FAILED,
                error_message=proc.stderr.strip() or "7z extraction failed.",
            )
        return OperationResult(
            status=OperationStatus.COMPLETED,
            affected_uris=(Location.from_path(out_dir).uri,),
        )

    try:
        if lowered.endswith(".zip"):
            with zipfile.ZipFile(src_path, "r") as zf:
                infos = zf.infolist()
                tops = _top_level_entries([i.filename for i in infos])
                extract_root = _choose_extract_root(base_dir, src_path.name, tops)
                extract_root.mkdir(parents=True, exist_ok=True)
                total = max(1, len(infos))
                for idx, info in enumerate(infos, start=1):
                    if cancellable is not None and cancellable.is_cancelled():
                        return OperationResult(status=OperationStatus.CANCELLED)
                    target = extract_root / info.filename
                    if not _is_within_directory(extract_root, target):
                        return OperationResult(
                            status=OperationStatus.FAILED,
                            error_message=f"Blocked unsafe archive path: {info.filename}",
                        )
                    if on_progress is not None:
                        on_progress(
                            OperationProgress(
                                operation="extract",
                                current_index=idx,
                                total_items=total,
                                current_name=Path(info.filename).name or info.filename,
                            )
                        )
                    zf.extract(info, extract_root)
                return OperationResult(
                    status=OperationStatus.COMPLETED,
                    affected_uris=(Location.from_path(extract_root).uri,),
                )

        if tarfile.is_tarfile(src_path):
            with tarfile.open(src_path, "r:*") as tf:
                members = tf.getmembers()
                tops = _top_level_entries([m.name for m in members])
                extract_root = _choose_extract_root(base_dir, src_path.name, tops)
                extract_root.mkdir(parents=True, exist_ok=True)
                total = max(1, len(members))
                for idx, member in enumerate(members, start=1):
                    if cancellable is not None and cancellable.is_cancelled():
                        return OperationResult(status=OperationStatus.CANCELLED)
                    target = extract_root / member.name
                    if not _is_within_directory(extract_root, target):
                        return OperationResult(
                            status=OperationStatus.FAILED,
                            error_message=f"Blocked unsafe archive path: {member.name}",
                        )
                    if on_progress is not None:
                        on_progress(
                            OperationProgress(
                                operation="extract",
                                current_index=idx,
                                total_items=total,
                                current_name=Path(member.name).name or member.name,
                            )
                        )
                    tf.extract(member, extract_root, filter="data")
                return OperationResult(
                    status=OperationStatus.COMPLETED,
                    affected_uris=(Location.from_path(extract_root).uri,),
                )
    except (OSError, zipfile.BadZipFile, tarfile.TarError, ValueError) as exc:
        return OperationResult(status=OperationStatus.FAILED, error_message=str(exc))

    return OperationResult(
        status=OperationStatus.FAILED,
        error_message=f"Unsupported archive format: {src_path.name}",
    )


def _choose_extract_root(base_dir: Path, archive_name: str, top_entries: set[str]) -> Path:
    """Wrap multi-entry archives in a named folder to prevent cluttering base_dir."""
    if len(top_entries) == 1:
        sole = next(iter(top_entries))
        if not (base_dir / sole).exists():
            return base_dir
    folder_name = strip_archive_suffix(archive_name)
    existing = {p.name for p in base_dir.iterdir()} if base_dir.exists() else set()
    if folder_name in existing:
        folder_name = unique_copy_name(folder_name, existing, is_dir=True)
    return base_dir / folder_name
