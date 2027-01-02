"""Explicit, reversible XDG desktop integration and optional LibreOffice handoff for Writer.

Nothing here runs automatically on install or startup. File-association changes
are opt-in, record prior handlers, and revert cleanly when disabled.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kali_ux.features.writer.adapters import FormatRegistry
from kali_ux.features.writer.model import WriterDocument
from kali_ux.platform.commands import CommandResult, run_command

WRITER_DESKTOP_ID = "kali-ux-writer.desktop"
WRITER_DOCUMENT_MIMES: tuple[str, ...] = (
    "application/vnd.oasis.opendocument.text",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/rtf",
    "text/markdown",
)
WRITER_SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".docx", ".odt", ".html", ".htm", ".rtf", ".md", ".markdown", ".txt"}
)

CommandRunner = Callable[[list[str]], CommandResult]


def _default_runner(argv: list[str]) -> CommandResult:
    return run_command(argv)


def _cmd_ok(res: CommandResult) -> bool:
    return bool(res.available and res.returncode == 0)


@dataclass(frozen=True)
class AdvancedEditorTarget:
    """Detected optional external advanced office editor (e.g., LibreOffice Writer)."""

    binary: str
    display_name: str
    argv_prefix: tuple[str, ...]


def discover_advanced_editor(
    which: Callable[[str], str | None] = shutil.which,
) -> AdvancedEditorTarget | None:
    """Detect LibreOffice Writer if installed, without requiring it."""
    lowriter = which("lowriter")
    if lowriter:
        return AdvancedEditorTarget(
            binary=lowriter,
            display_name="LibreOffice Writer",
            argv_prefix=(lowriter,),
        )
    libreoffice = which("libreoffice")
    if libreoffice:
        return AdvancedEditorTarget(
            binary=libreoffice,
            display_name="LibreOffice Writer",
            argv_prefix=(libreoffice, "--writer"),
        )
    soffice = which("soffice")
    if soffice:
        return AdvancedEditorTarget(
            binary=soffice,
            display_name="LibreOffice Writer",
            argv_prefix=(soffice, "--writer"),
        )
    return None


def open_in_advanced_editor(
    path: Path,
    *,
    which: Callable[[str], str | None] = shutil.which,
    popen=subprocess.Popen,
) -> tuple[bool, str]:
    """Launch an explicit, optional advanced-editor handoff (LibreOffice Writer)."""
    target = discover_advanced_editor(which=which)
    if target is None:
        return (
            False,
            "LibreOffice Writer is not installed. Install 'libreoffice-writer' if you need "
            "advanced office layout features.",
        )
    resolved = path.expanduser().resolve()
    try:
        popen(
            [*target.argv_prefix, str(resolved)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True, f"Opened '{resolved.name}' in {target.display_name}."
    except OSError as exc:
        return False, f"Could not launch {target.display_name}: {exc}"


def get_default_handler_for_mime(
    mime: str,
    runner: CommandRunner = _default_runner,
) -> str | None:
    """Query the current XDG default desktop ID for a document MIME type."""
    res = runner(["xdg-mime", "query", "default", mime])
    if not _cmd_ok(res):
        return None
    val = res.stdout.strip()
    return val or None


def is_kali_ux_writer_default(
    mimes: tuple[str, ...] = WRITER_DOCUMENT_MIMES,
    runner: CommandRunner = _default_runner,
) -> bool:
    """Return True when Kali UX Writer is set as default for all specified document MIMEs."""
    if not mimes:
        return False
    return all(get_default_handler_for_mime(m, runner) == WRITER_DESKTOP_ID for m in mimes)


def set_writer_file_associations(
    enable: bool,
    *,
    mimes: tuple[str, ...] = WRITER_DOCUMENT_MIMES,
    previous_defaults: dict[str, str] | None = None,
    runner: CommandRunner = _default_runner,
) -> tuple[bool, str, dict[str, str]]:
    """Opt in or cleanly revert XDG file associations for Kali UX Writer.

    Returns ``(ok, status_message, recorded_previous_defaults)``.
    """
    recorded: dict[str, str] = dict(previous_defaults or {})
    if enable:
        for mime in mimes:
            current = get_default_handler_for_mime(mime, runner)
            if current and current != WRITER_DESKTOP_ID:
                recorded[mime] = current
            res = runner(["xdg-mime", "default", WRITER_DESKTOP_ID, mime])
            if not _cmd_ok(res):
                return (
                    False,
                    res.stderr.strip() or f"Failed to associate {mime} via xdg-mime.",
                    recorded,
                )
        return (
            True,
            f"Kali UX Writer is now the default handler for {len(mimes)} document formats.",
            recorded,
        )

    reverted = 0
    for mime in mimes:
        prior = recorded.get(mime) or "libreoffice-writer.desktop"
        if prior == WRITER_DESKTOP_ID:
            prior = "libreoffice-writer.desktop"
        res = runner(["xdg-mime", "default", prior, mime])
        if not _cmd_ok(res):
            return (
                False,
                res.stderr.strip() or f"Failed to revert {mime} to {prior}.",
                recorded,
            )
        reverted += 1
    return True, f"Reverted {reverted} document file associations.", recorded


def launch_writer_detached(
    document_path: str | Path | None = None,
    *,
    env: dict[str, str] | None = None,
    popen=subprocess.Popen,
) -> tuple[bool, str | None]:
    """Launch Kali UX Writer as a detached standalone window."""
    exe = shutil.which("kali-ux")
    if exe:
        argv = [exe, "writer"]
    else:
        argv = [sys.executable, "-m", "kali_ux", "writer"]
    if document_path:
        argv.append(str(document_path))

    child_env = dict(env or os.environ)
    src_root = str(Path(__file__).resolve().parents[3])
    existing_pp = child_env.get("PYTHONPATH", "")
    if src_root not in existing_pp.split(os.pathsep):
        child_env["PYTHONPATH"] = (
            f"{src_root}{os.pathsep}{existing_pp}" if existing_pp else src_root
        )
    try:
        popen(
            argv,
            env=child_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True, None
    except OSError as exc:
        return False, str(exc)


def create_new_writer_document_in_dir(
    directory: Path,
    *,
    stem: str = "New Document",
    ext: str = ".odt",
) -> Path:
    """Create a fresh, non-colliding document file in directory (for Kali UX Files)."""
    directory.mkdir(parents=True, exist_ok=True)
    suffix = ext if ext.startswith(".") else f".{ext}"
    candidate = directory / f"{stem}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem} {counter}{suffix}"
        counter += 1
    doc = WriterDocument()
    doc.metadata.title = candidate.stem
    FormatRegistry().save(doc, candidate)
    return candidate
