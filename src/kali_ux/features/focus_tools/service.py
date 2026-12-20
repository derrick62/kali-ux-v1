"""Reversible XFCE focus-mode helper; does not kill notifications or processes."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.platform.commands import run_command


def spawn_focus_timer(duration_minutes: int, session_id: str | None = None) -> bool:
    """Launch a detached background timer that restores notifications when done."""
    if duration_minutes <= 0:
        return False
    exe = shutil.which("kali-ux")
    argv = (
        [exe, "focus", "--timer", str(duration_minutes)]
        if exe
        else [sys.executable, "-m", "kali_ux", "focus", "--timer", str(duration_minutes)]
    )
    if session_id:
        argv.extend(["--session", session_id])
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return True
    except OSError:
        return False


class FocusMode:
    def __init__(self, recovery_path: Path | None = None):
        self._previous: str | None = None
        self._created = False
        self.active = False
        self.started_at: float | None = None
        self.duration_minutes: int | None = None
        self.session_id: str | None = None
        self.recovery_path = recovery_path or DATA_HOME / "focus_recovery.json"

    def remaining_seconds(self) -> int | None:
        if not self.active or self.started_at is None or self.duration_minutes is None:
            return None
        end = self.started_at + self.duration_minutes * 60
        return max(0, int(end - time.time()))

    def _save_recovery(self) -> None:
        payload = {
            "previous": self._previous,
            "created": self._created,
            "started_at": self.started_at,
            "duration_minutes": self.duration_minutes,
            "session_id": self.session_id,
        }
        try:
            self.recovery_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(
                prefix=".focus-recovery-", dir=self.recovery_path.parent
            )
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, self.recovery_path)
                self.recovery_path.chmod(0o600)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except OSError:
            pass

    def _clear_recovery(self) -> None:
        try:
            self.recovery_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _load_recovery(self) -> tuple[str | None, bool] | None:
        if not self.recovery_path.exists():
            return None
        try:
            data = json.loads(self.recovery_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        previous = data.get("previous")
        created = data.get("created")
        if previous is not None and not isinstance(previous, str):
            return None
        if not isinstance(created, bool):
            return None
        return previous, created

    def has_pending_recovery(self) -> bool:
        return not self.active and self._load_recovery() is not None

    def sync_from_recovery(self) -> bool:
        """Sync in-memory active state if a Focus session is already running."""
        if self.active:
            return True
        if not self.recovery_path.exists():
            return False
        try:
            data = json.loads(self.recovery_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        current = run_command(["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"])
        if not current.available or current.returncode != 0:
            return False
        if current.stdout.strip().lower() not in {"true", "1", "yes"}:
            return False
        self._previous = data.get("previous") if isinstance(data.get("previous"), str) else None
        self._created = bool(data.get("created", False))
        self.started_at = (
            float(data["started_at"]) if isinstance(data.get("started_at"), (int, float)) else None
        )
        self.duration_minutes = (
            int(data["duration_minutes"])
            if isinstance(data.get("duration_minutes"), int)
            else None
        )
        self.session_id = (
            data["session_id"] if isinstance(data.get("session_id"), str) else None
        )
        self.active = True
        return True

    def recover_if_needed(self) -> bool:
        """Restore DND state left behind by an unclean session exit."""
        if self.active:
            return True
        loaded = self._load_recovery()
        if loaded is None:
            return True
        self._previous, self._created = loaded
        self.active = True
        return self.disable()

    def enable(self, duration_minutes: int | None = None) -> bool:
        # Repeated enable requests must not replace the original value with True.
        if self.active:
            return True
        current = run_command(["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"])
        if not current.available:
            return False
        previous = current.stdout.strip() if current.returncode == 0 else ""
        if previous.lower() not in {"true", "false", "1", "0", "yes", "no"}:
            # Older XFCE notification-daemon configurations may not have
            # created this property yet. Create it explicitly and remove it
            # again when the focus session ends.
            updated = run_command(
                [
                    "xfconf-query",
                    "-c",
                    "xfce4-notifyd",
                    "-p",
                    "/do-not-disturb",
                    "-n",
                    "-t",
                    "bool",
                    "-s",
                    "true",
                ]
            )
            if not updated.available or updated.returncode != 0:
                return False
            self._created = True
            self._previous = None
            self.active = True
            self.started_at = time.time()
            self.duration_minutes = duration_minutes
            self.session_id = uuid.uuid4().hex[:12]
            self._save_recovery()
            return True
        updated = run_command(
            [
                "xfconf-query",
                "-c",
                "xfce4-notifyd",
                "-p",
                "/do-not-disturb",
                "-n",
                "-t",
                "bool",
                "-s",
                "true",
            ]
        )
        if not updated.available or updated.returncode != 0:
            return False
        self._previous = previous
        self._created = False
        self.active = True
        self.started_at = time.time()
        self.duration_minutes = duration_minutes
        self.session_id = uuid.uuid4().hex[:12]
        self._save_recovery()
        return True

    def disable_if_session(self, session_id: str) -> bool:
        """Disable Focus Mode only if the active session matches *session_id*."""
        if not self.active and not self.sync_from_recovery():
            return False
        if not self.active or self.session_id != session_id:
            return False
        return self.disable()

    def disable(self) -> bool:
        current = run_command(["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"])
        if (
            current.available
            and current.returncode == 0
            and current.stdout.strip().lower() in {"false", "0", "no"}
        ):
            # Respect a user who manually turned notifications back on during
            # the focus session rather than overwriting that newer choice.
            self.active = False
            self._previous = None
            self._created = False
            self._clear_recovery()
            return True
        if self._created:
            restored = run_command(
                ["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb", "-r"]
            )
        elif self._previous is not None:
            previous = self._previous.lower() in ("true", "1", "yes")
            restored = run_command(
                [
                    "xfconf-query",
                    "-c",
                    "xfce4-notifyd",
                    "-p",
                    "/do-not-disturb",
                    "-n",
                    "-t",
                    "bool",
                    "-s",
                    str(previous).lower(),
                ]
            )
        else:
            return False
        if not restored.available or restored.returncode != 0:
            # Keep the recovery value so the user can retry.
            return False
        self.active = False
        self._previous = None
        self._created = False
        self.started_at = None
        self.duration_minutes = None
        self.session_id = None
        self._clear_recovery()
        return True


class FocusLifecycleHandler:
    """Lifecycle handler for FocusMode with crash-recovery support."""

    def __init__(self, focus: FocusMode, *, owner_name: str = "control_center"):
        self._focus = focus
        self._owner_name = owner_name

    @property
    def owner_name(self) -> str:
        return self._owner_name

    def start(self) -> tuple[bool, str]:
        if self._focus.enable():
            return True, "Focus mode enabled."
        return False, "Could not enable focus mode via xfconf-query."

    def stop(self) -> tuple[bool, str]:
        if self._focus.disable():
            return True, "Focus mode restored."
        return False, "Could not restore previous notification setting."

    def status(self) -> tuple[bool, bool, str]:
        if self._focus.active:
            return True, True, "focus session active"
        if self._focus.has_pending_recovery():
            return False, False, "pending recovery from unclean exit"
        return False, True, "inactive"

    def recover(self) -> tuple[bool, str]:
        if self._focus.recover_if_needed():
            return True, "Focus mode state recovered."
        return False, "Could not recover focus mode state."
