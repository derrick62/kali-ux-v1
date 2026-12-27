"""Tests for archives (compress/extract/zip-slip/tarbomb), symlinks, and deferred startup loading."""

from __future__ import annotations

import zipfile
from pathlib import Path

from kali_ux.features.files import (
    FilesWindowModel,
    GioFileOperationsBackend,
    Location,
    OperationStatus,
    TabLoadState,
    compress_items,
    extract_archive,
    is_archive_name,
    strip_archive_suffix,
)
from kali_ux.features.files.views import FilesShellController


def test_archive_name_detection_and_suffix_stripping() -> None:
    assert is_archive_name("backup.tar.gz") is True
    assert is_archive_name("kali.ZIP") is True
    assert is_archive_name("data.tar.xz") is True
    assert is_archive_name("notes.txt") is False
    assert strip_archive_suffix("backup.tar.gz") == "backup"
    assert strip_archive_suffix("bundle.zip") == "bundle"


def test_compress_and_extract_zip_and_tar_gz_with_tarbomb_wrapping(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    f1 = src / "one.txt"
    f2 = src / "two.txt"
    f1.write_text("first", encoding="utf-8")
    f2.write_text("second", encoding="utf-8")

    # Compress two files into a .zip archive.
    zip_out = tmp_path / "bundle.zip"
    res = compress_items(
        [Location.from_path(f1).uri, Location.from_path(f2).uri],
        zip_out,
        fmt="zip",
    )
    assert res.status == OperationStatus.COMPLETED
    assert zip_out.is_file()

    # Extracting a multi-entry archive wraps it into a named subfolder (tarbomb protection).
    extract_dir = tmp_path / "out_zip"
    extract_dir.mkdir()
    ext_res = extract_archive(Location.from_path(zip_out).uri, Location.from_path(extract_dir).uri)
    assert ext_res.status == OperationStatus.COMPLETED
    assert (extract_dir / "bundle" / "one.txt").read_text(encoding="utf-8") == "first"
    assert (extract_dir / "bundle" / "two.txt").read_text(encoding="utf-8") == "second"

    # Compress a folder into .tar.gz and extract cleanly.
    tar_out = tmp_path / "folder.tar.gz"
    tar_res = compress_items([Location.from_path(src).uri], tar_out, fmt="tar.gz")
    assert tar_res.status == OperationStatus.COMPLETED
    out_tar = tmp_path / "out_tar"
    out_tar.mkdir()
    tar_ext = extract_archive(Location.from_path(tar_out).uri, Location.from_path(out_tar).uri)
    assert tar_ext.status == OperationStatus.COMPLETED
    assert (out_tar / "src" / "one.txt").read_text(encoding="utf-8") == "first"


def test_extract_blocks_zip_slip_path_traversal(tmp_path: Path) -> None:
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../../escaped.txt", "bad")

    out_dir = tmp_path / "safe"
    out_dir.mkdir()
    res = extract_archive(Location.from_path(evil_zip).uri, Location.from_path(out_dir).uri)
    assert res.status == OperationStatus.FAILED
    assert res.error_message and "unsafe" in res.error_message.lower()
    assert not (tmp_path / "escaped.txt").exists()


def test_create_symlink_and_deferred_initial_load(tmp_path: Path) -> None:
    target = tmp_path / "readme.txt"
    target.write_text("hi", encoding="utf-8")
    backend = GioFileOperationsBackend()
    res = backend.create_symlink(Location.from_path(target).uri, Location.from_path(tmp_path).uri)
    assert res.status == OperationStatus.COMPLETED
    link_path = tmp_path / "Link to readme.txt"
    assert link_path.is_symlink()

    # Deferred initial load waits until refresh_active_tab() is called (after GTK window is built).
    model = FilesWindowModel()
    model.active_tab.navigate(Location.from_path(tmp_path))  # type: ignore[union-attr]
    calls: list[str] = []

    def fake_loader(uri: str, _hidden: bool):
        calls.append(uri)
        return []

    controller = FilesShellController(
        model=model,
        directory_loader=fake_loader,
        defer_initial_load=True,
    )
    assert calls == []
    controller.refresh_active_tab()
    assert len(calls) == 1
    assert controller.model.active_tab.load_state == TabLoadState.EMPTY  # type: ignore[union-attr]
