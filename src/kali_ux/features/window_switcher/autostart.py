"""User-session XDG autostart management for SwipeSwitch."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path

AUTOSTART_FILENAME = "kali-ux-swipeswitch.desktop"


def default_autostart_dir() -> Path:
    """Return the user's XDG autostart directory."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        candidate = Path(xdg_config).expanduser()
        if candidate.is_absolute():
            return candidate / "autostart"
    return Path.home() / ".config" / "autostart"


def autostart_desktop_path(autostart_dir: Path | None = None) -> Path:
    """Return the path to the SwipeSwitch XDG autostart desktop entry."""
    base = autostart_dir if autostart_dir is not None else default_autostart_dir()
    return base / AUTOSTART_FILENAME


def resolve_swipeswitch_exec(
    *,
    which=shutil.which,
    python_executable: str | None = None,
) -> str:
    """Resolve the Exec command for launching SwipeSwitch at login."""
    installed = which("kali-ux-swipeswitch")
    if installed:
        return shlex.quote(installed)
    py = python_executable or sys.executable
    return f"{shlex.quote(py)} -m kali_ux swipeswitch"


def render_autostart_desktop_entry(exec_cmd: str) -> str:
    """Render the XDG autostart .desktop entry contents."""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Kali UX SwipeSwitch\n"
        "Comment=Three- and four-finger touchpad window and workspace switcher\n"
        f"Exec={exec_cmd}\n"
        "Icon=kali-ux\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def is_autostart_enabled(autostart_dir: Path | None = None) -> bool:
    """Return True when SwipeSwitch XDG autostart is present and enabled."""
    path = autostart_desktop_path(autostart_dir)
    if not path.is_file():
        return False
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    for raw in lines:
        line = raw.strip()
        if line.startswith("Hidden=") and line.split("=", 1)[1].strip().lower() == "true":
            return False
        if (
            line.startswith("X-GNOME-Autostart-enabled=")
            and line.split("=", 1)[1].strip().lower() == "false"
        ):
            return False
    return True


def enable_autostart(
    autostart_dir: Path | None = None,
    *,
    which=shutil.which,
    python_executable: str | None = None,
) -> Path:
    """Write the user XDG autostart desktop entry atomically."""
    path = autostart_desktop_path(autostart_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    exec_cmd = resolve_swipeswitch_exec(which=which, python_executable=python_executable)
    content = render_autostart_desktop_entry(exec_cmd)
    tmp_path = path.with_suffix(".desktop.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, path)
    return path


def disable_autostart(autostart_dir: Path | None = None) -> bool:
    """Remove the user XDG autostart desktop entry if present."""
    path = autostart_desktop_path(autostart_dir)
    if not path.exists():
        return False
    path.unlink()
    return True


def set_autostart_enabled(
    enabled: bool,
    autostart_dir: Path | None = None,
    *,
    which=shutil.which,
    python_executable: str | None = None,
) -> bool:
    """Enable or disable SwipeSwitch login autostart and return the resulting state."""
    if enabled:
        enable_autostart(
            autostart_dir,
            which=which,
            python_executable=python_executable,
        )
        return True
    disable_autostart(autostart_dir)
    return False
