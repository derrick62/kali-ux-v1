"""User-session XDG autostart and process management for Quick Panel tray icon."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.features.window_switcher.autostart import default_autostart_dir

PANEL_TRAY_AUTOSTART_FILENAME = "kali-ux-panel-tray.desktop"


def panel_tray_autostart_desktop_path(autostart_dir: Path | None = None) -> Path:
    base = autostart_dir if autostart_dir is not None else default_autostart_dir()
    return base / PANEL_TRAY_AUTOSTART_FILENAME


def resolve_panel_tray_exec(
    *,
    which=shutil.which,
    python_executable: str | None = None,
) -> str:
    installed = which("kali-ux")
    if installed:
        return f"{shlex.quote(installed)} panel --tray"
    py = python_executable or sys.executable
    return f"{shlex.quote(py)} -m kali_ux panel --tray"


def is_panel_tray_autostart_enabled(autostart_dir: Path | None = None) -> bool:
    path = panel_tray_autostart_desktop_path(autostart_dir)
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


def set_panel_tray_autostart_enabled(
    enabled: bool,
    autostart_dir: Path | None = None,
    *,
    which=shutil.which,
    python_executable: str | None = None,
) -> bool:
    path = panel_tray_autostart_desktop_path(autostart_dir)
    if not enabled:
        if path.exists():
            path.unlink()
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    exec_cmd = resolve_panel_tray_exec(which=which, python_executable=python_executable)
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Kali UX Quick Panel\n"
        "Comment=System tray button for Kali UX Quick Panel and Focus Mode\n"
        f"Exec={exec_cmd}\n"
        "Icon=kali-ux\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )
    tmp_path = path.with_suffix(".desktop.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, path)
    return True


class QuickPanelTrayProcess:
    """Managed background lifecycle for `kali-ux panel --tray`."""

    def __init__(
        self,
        *,
        log_path: Path | None = None,
        pid_path: Path | None = None,
        popen=subprocess.Popen,
        which=shutil.which,
        fallback_argv: list[str] | None = None,
        env: dict[str, str] | None = None,
    ):
        self.log_path = log_path or DATA_HOME / "logs" / "panel_tray.log"
        if pid_path is not None:
            self.pid_path = pid_path
        elif log_path is not None:
            self.pid_path = log_path.parent / "panel_tray.pid"
        else:
            self.pid_path = DATA_HOME / "panel_tray.pid"
        self._popen = popen
        self._which = which
        self._fallback_argv = list(fallback_argv) if fallback_argv else None
        self._env = dict(env) if env is not None else None
        self._process = None

    @staticmethod
    def _is_tray_pid(pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False
        cmdline_path = Path(f"/proc/{pid}/cmdline")
        if cmdline_path.is_file():
            try:
                raw = cmdline_path.read_bytes().replace(b"\x00", b" ").decode(
                    "utf-8", errors="replace"
                )
                return "panel" in raw and "--tray" in raw
            except OSError:
                return True
        return True

    def _external_pid(self) -> int | None:
        if self._process is not None and self._process.poll() is None:
            return None
        if not self.pid_path.is_file():
            return None
        try:
            pid = int(self.pid_path.read_text(encoding="utf-8", errors="replace").strip())
        except (OSError, ValueError):
            return None
        if self._is_tray_pid(pid):
            return pid
        try:
            self.pid_path.unlink()
        except OSError:
            pass
        return None

    @property
    def owns_process(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def running(self) -> bool:
        return self.owns_process or self._external_pid() is not None

    def start(self) -> tuple[bool, str]:
        if self.running:
            return False, "Quick Panel icon is already on the panel."
        if self._process is not None and self._process.poll() is not None:
            self._process = None
        exe = self._which("kali-ux")
        if exe:
            argv = [exe, "panel", "--tray"]
        elif self._fallback_argv is not None:
            argv = list(self._fallback_argv)
        else:
            argv = [sys.executable, "-m", "kali_ux", "panel", "--tray"]

        output = subprocess.DEVNULL
        stream = None
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            stream = self.log_path.open("a", encoding="utf-8")
            os.chmod(self.log_path, 0o600)
            output = stream
        except OSError:
            if stream is not None:
                stream.close()
            stream = None
        try:
            kwargs = {
                "stdin": subprocess.DEVNULL,
                "stdout": output,
                "stderr": subprocess.STDOUT,
                "start_new_session": True,
                "close_fds": True,
            }
            if self._env is not None:
                kwargs["env"] = self._env
            self._process = self._popen(argv, **kwargs)
        except OSError as exc:
            self._process = None
            return False, f"Could not start Quick Panel tray icon: {exc}"
        finally:
            if stream is not None:
                stream.close()
        return True, "Quick Panel icon added to the Kali panel tray."

    def stop(self) -> bool:
        if self.owns_process:
            try:
                self._process.terminate()
                self._process.wait(timeout=1.5)
            except Exception:
                try:
                    self._process.kill()
                except OSError:
                    pass
            self._process = None
            return True
        ext = self._external_pid()
        if ext is None:
            return False
        try:
            os.kill(ext, signal.SIGTERM)
            return True
        except OSError:
            return False
