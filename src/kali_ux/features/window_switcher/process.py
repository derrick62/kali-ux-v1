"""Managed user-session lifecycle for the SwipeSwitch process."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from kali_ux.core.paths import DATA_HOME


class SwipeSwitchProcess:
    def __init__(
        self,
        executable: str = "kali-ux-swipeswitch",
        log_path: Path | None = None,
        *,
        pid_path: Path | None = None,
        popen: Callable = subprocess.Popen,
        which: Callable = shutil.which,
        fallback_argv: Sequence[str] | None = None,
        env: dict[str, str] | None = None,
    ):
        self.executable = executable
        self.log_path = log_path or DATA_HOME / "logs" / "swipeswitch.log"
        if pid_path is not None:
            self.pid_path = pid_path
        elif log_path is not None:
            self.pid_path = log_path.parent / "swipeswitch.pid"
        else:
            self.pid_path = DATA_HOME / "swipeswitch.pid"
        self._popen = popen
        self._which = which
        self._fallback_argv = list(fallback_argv) if fallback_argv else None
        self._env = dict(env) if env is not None else None
        self._process = None

    @staticmethod
    def _is_swipeswitch_pid(pid: int) -> bool:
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
                return "swipeswitch" in raw
            except OSError:
                return True
        return True

    def _external_pid(self) -> int | None:
        if self._process is not None and self._process.poll() is None:
            return None
        if not self.pid_path.is_file():
            return None
        try:
            raw = self.pid_path.read_text(encoding="utf-8", errors="replace").strip()
            pid = int(raw)
        except (OSError, ValueError):
            return None
        if self._is_swipeswitch_pid(pid):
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

    @property
    def has_process(self) -> bool:
        return self._process is not None or self._external_pid() is not None

    def start(self) -> tuple[bool, str]:
        if self.running:
            return False, "SwipeSwitch is already running."
        if self._process is not None:
            self.collect_exit_code()
        executable = self._which(self.executable)
        if executable is not None:
            argv = [executable]
        elif self._fallback_argv is not None:
            argv = list(self._fallback_argv)
        else:
            return False, f"Could not find {self.executable}. Install Kali UX first."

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
            popen_kwargs = {
                "stdin": subprocess.DEVNULL,
                "stdout": output,
                "stderr": subprocess.STDOUT,
                "start_new_session": True,
                "close_fds": True,
            }
            if self._env is not None:
                popen_kwargs["env"] = self._env
            self._process = self._popen(argv, **popen_kwargs)
        except OSError as exc:
            self._process = None
            return False, f"Could not start SwipeSwitch: {exc}"
        finally:
            if stream is not None:
                stream.close()
        message = (
            "SwipeSwitch started. Its log is stored under Kali UX user data."
            if stream is not None
            else "SwipeSwitch started, but its log file could not be opened."
        )
        return True, message

    def collect_exit_code(self) -> int | None:
        if self._process is None:
            return None if self._external_pid() is not None else 0
        returncode = self._process.poll()
        if returncode is not None:
            self._process = None
        return returncode

    def reload(self) -> bool:
        if not hasattr(signal, "SIGHUP"):
            return False
        if self.owns_process:
            try:
                self._process.send_signal(signal.SIGHUP)
                return True
            except OSError:
                return False
        ext = self._external_pid()
        if ext is None:
            return False
        try:
            os.kill(ext, signal.SIGHUP)
            return True
        except OSError:
            return False

    def terminate(self) -> bool:
        if self.owns_process:
            try:
                self._process.terminate()
                return True
            except OSError:
                return False
        ext = self._external_pid()
        if ext is None:
            return False
        try:
            os.kill(ext, signal.SIGTERM)
            return True
        except OSError:
            return False

    def kill(self) -> bool:
        if self.owns_process:
            try:
                self._process.kill()
                return True
            except OSError:
                return False
        ext = self._external_pid()
        if ext is None:
            return False
        try:
            os.kill(ext, signal.SIGKILL)
            return True
        except OSError:
            return False

    def shutdown(self, timeout: float = 1.5) -> int | None:
        if self._process is None:
            return None
        process = self._process
        if process.poll() is None:
            try:
                process.terminate()
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                    returncode = process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    returncode = process.poll()
                except OSError:
                    returncode = process.poll()
            except OSError:
                returncode = process.poll()
        else:
            returncode = process.poll()
        self._process = None
        return returncode
