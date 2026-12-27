"""Explicit, reversible XFCE/XDG desktop integration helpers for Kali UX Files.

Nothing here runs automatically on install or startup. Every mutation is
explicitly triggered by the user (e.g. via the Control Center) and records
the prior state so it can be cleanly reverted to Thunar / XFCE defaults.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from kali_ux.features.files.fallback import DEFAULT_FALLBACK_DESKTOP_ID, SELF_DESKTOP_IDS
from kali_ux.platform.commands import CommandResult, run_command

FILES_DESKTOP_ID = "kali-ux-files.desktop"
DIRECTORY_MIME = "inode/directory"
SUPER_E_CHANNEL = "xfce4-keyboard-shortcuts"
SUPER_E_PROPERTY = "/commands/custom/<Super>e"
SUPER_E_COMMAND = "kali-ux files"

CommandRunner = Callable[[list[str]], CommandResult]


def _default_runner(argv: list[str]) -> CommandResult:
    return run_command(argv)


def _cmd_ok(res: CommandResult) -> bool:
    return bool(res.available and res.returncode == 0)


def get_default_file_manager(runner: CommandRunner = _default_runner) -> str | None:
    """Query the user's current XDG default desktop ID for inode/directory."""
    res = runner(["xdg-mime", "query", "default", DIRECTORY_MIME])
    if not _cmd_ok(res):
        return None
    val = res.stdout.strip()
    return val or None


def is_kali_ux_default_file_manager(runner: CommandRunner = _default_runner) -> bool:
    """Return True if Kali UX Files is currently the user's default inode/directory handler."""
    return get_default_file_manager(runner) == FILES_DESKTOP_ID


def set_default_file_manager(
    enable: bool,
    *,
    previous_default: str | None = None,
    runner: CommandRunner = _default_runner,
) -> tuple[bool, str, str | None]:
    """Opt in or revert Kali UX Files as the default inode/directory handler.

    Returns ``(ok, status_message, recorded_previous_default)``.
    """
    current = get_default_file_manager(runner)
    if enable:
        recorded = (
            current
            if current and current not in SELF_DESKTOP_IDS
            else (previous_default or DEFAULT_FALLBACK_DESKTOP_ID)
        )
        res = runner(["xdg-mime", "default", FILES_DESKTOP_ID, DIRECTORY_MIME])
        if not _cmd_ok(res):
            return False, res.stderr.strip() or "Failed to update default file manager via xdg-mime.", recorded
        return True, f"Kali UX Files is now the default file manager (previous: {recorded}).", recorded

    target = (
        previous_default
        if previous_default and previous_default not in SELF_DESKTOP_IDS
        else DEFAULT_FALLBACK_DESKTOP_ID
    )
    res = runner(["xdg-mime", "default", target, DIRECTORY_MIME])
    if not _cmd_ok(res):
        return False, res.stderr.strip() or f"Failed to revert default file manager to {target}.", target
    return True, f"Default file manager reverted to {target}.", target


def get_super_e_binding(runner: CommandRunner = _default_runner) -> str | None:
    """Read the current XFCE keyboard shortcut command bound to Super+E."""
    res = runner(["xfconf-query", "-c", SUPER_E_CHANNEL, "-p", SUPER_E_PROPERTY])
    if not _cmd_ok(res):
        return None
    val = res.stdout.strip()
    return val or None


def is_super_e_bound_to_files(runner: CommandRunner = _default_runner) -> bool:
    """Return True if Super+E is currently bound to kali-ux files."""
    current = get_super_e_binding(runner)
    return bool(current and current.strip() == SUPER_E_COMMAND)


def set_super_e_shortcut(
    enable: bool,
    *,
    previous_command: str | None = None,
    runner: CommandRunner = _default_runner,
) -> tuple[bool, str, str | None]:
    """Opt in or revert the XFCE Super+E keyboard shortcut for Kali UX Files."""
    current = get_super_e_binding(runner)
    if enable:
        recorded = (
            current
            if current and current.strip() != SUPER_E_COMMAND
            else previous_command
        )
        res = runner(
            [
                "xfconf-query",
                "-c",
                SUPER_E_CHANNEL,
                "-p",
                SUPER_E_PROPERTY,
                "-n",
                "-t",
                "string",
                "-s",
                SUPER_E_COMMAND,
            ]
        )
        if not _cmd_ok(res):
            return False, res.stderr.strip() or "Failed to bind Super+E via xfconf-query.", recorded
        return True, "Bound Super+E to Kali UX Files.", recorded

    if previous_command and previous_command.strip() != SUPER_E_COMMAND:
        res = runner(
            [
                "xfconf-query",
                "-c",
                SUPER_E_CHANNEL,
                "-p",
                SUPER_E_PROPERTY,
                "-n",
                "-t",
                "string",
                "-s",
                previous_command,
            ]
        )
        if not _cmd_ok(res):
            return False, res.stderr.strip() or "Failed to restore previous Super+E binding.", previous_command
        return True, f"Restored Super+E to '{previous_command}'.", previous_command

    res = runner(["xfconf-query", "-c", SUPER_E_CHANNEL, "-p", SUPER_E_PROPERTY, "-r"])
    if not _cmd_ok(res):
        return False, res.stderr.strip() or "Failed to clear Super+E binding.", None
    return True, "Cleared Super+E binding.", None


def launch_files_detached(
    location: str | None = None,
    *,
    env: dict[str, str] | None = None,
) -> tuple[bool, str | None]:
    """Launch Kali UX Files as a detached standalone process."""
    exe = shutil.which("kali-ux")
    if exe:
        argv = [exe, "files"]
    else:
        argv = [sys.executable, "-m", "kali_ux", "files"]
    if location:
        argv.append(location)

    child_env = dict(env or os.environ)
    src_root = str(Path(__file__).resolve().parents[3])
    existing_pp = child_env.get("PYTHONPATH", "")
    if src_root not in existing_pp.split(os.pathsep):
        child_env["PYTHONPATH"] = (
            f"{src_root}{os.pathsep}{existing_pp}" if existing_pp else src_root
        )
    try:
        subprocess.Popen(
            argv,
            env=child_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True, None
    except OSError as exc:
        return False, str(exc)
