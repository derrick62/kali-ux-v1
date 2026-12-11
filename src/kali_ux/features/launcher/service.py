"""XDG desktop-entry discovery and safe application launching."""

from __future__ import annotations

import configparser
import json
import locale
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from kali_ux.core.paths import DATA_HOME
from kali_ux.platform.commands import start_command


@dataclass(frozen=True)
class AppEntry:
    name: str
    command: str
    path: str
    icon: str = ""
    description: str = ""
    categories: tuple[str, ...] = ()
    desktop_id: str = ""
    terminal: bool = False
    dbus_activatable: bool = False


def _preferred_locales() -> tuple[str, ...]:
    raw = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG")
    if not raw:
        loc, _ = locale.getlocale()
        raw = loc or ""
    clean = raw.split(".", 1)[0].split("@", 1)[0].strip()
    if not clean or clean in {"C", "POSIX"}:
        return ()
    parts = [clean]
    if "_" in clean:
        parts.append(clean.split("_", 1)[0])
    return tuple(dict.fromkeys(parts))


def _localized_value(values: configparser.SectionProxy, key: str, locales: tuple[str, ...]) -> str:
    for loc in locales:
        localized = values.get(f"{key}[{loc}]")
        if localized:
            return localized
    return values.get(key, "")


class ApplicationLauncher:
    def __init__(self, frecency_path: Path | None = None):
        self.frecency_path = frecency_path or DATA_HOME / "launcher_frecency.json"
        self._frecency = self._load_frecency()
        self.entries = self._scan()

    def _load_frecency(self) -> dict[str, dict[str, float | int]]:
        if not self.frecency_path.exists():
            return {}
        try:
            data = json.loads(self.frecency_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_frecency(self) -> None:
        try:
            self.frecency_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".frecency-", dir=self.frecency_path.parent)
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(self._frecency, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, self.frecency_path)
                self.frecency_path.chmod(0o600)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except OSError:
            pass

    def _frecency_score(self, entry: AppEntry) -> float:
        key = entry.desktop_id or entry.path
        record = self._frecency.get(key)
        if not isinstance(record, dict):
            return 0.0
        count = float(record.get("count", 0))
        last_used = float(record.get("last_used", 0.0))
        age_days = max(0.0, (time.time() - last_used) / 86400.0)
        return count / (1.0 + 0.1 * age_days)

    def record_launch(self, entry: AppEntry) -> None:
        key = entry.desktop_id or entry.path
        record = self._frecency.get(key)
        count = int(record.get("count", 0)) if isinstance(record, dict) else 0
        self._frecency[key] = {"count": count + 1, "last_used": time.time()}
        self._save_frecency()

    def _scan(self) -> list[AppEntry]:
        entries: dict[str, AppEntry] = {}
        seen_files: set[str] = set()
        default_home = Path.home() / ".local/share"
        configured_home = os.environ.get("XDG_DATA_HOME")
        data_home = Path(configured_home).expanduser() if configured_home else default_home
        if not data_home.is_absolute():
            data_home = default_home
        data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        system_roots = tuple(
            candidate / "applications"
            for root in data_dirs.split(":")
            if root
            for candidate in (Path(root).expanduser(),)
            if candidate.is_absolute()
        )
        roots = (data_home / "applications",) + system_roots
        locales = _preferred_locales()
        for root in roots:
            if not root.exists():
                continue
            for path in root.rglob("*.desktop"):
                # A user-local Hidden/NoDisplay entry must mask a system entry
                # with the same desktop-file ID, not reveal it as a fallback.
                desktop_id = path.relative_to(root).as_posix().replace("/", "-")
                if desktop_id in seen_files:
                    continue
                seen_files.add(desktop_id)
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.optionxform = str
                try:
                    parser.read(path, encoding="utf-8")
                    values = parser["Desktop Entry"]
                except (OSError, KeyError, configparser.Error):
                    continue
                name = _localized_value(values, "Name", locales)
                command = values.get("Exec")
                if (
                    not name
                    or not command
                    or values.get("Type", "Application") != "Application"
                    or values.get("NoDisplay", "false").lower() == "true"
                    or values.get("Hidden", "false").lower() == "true"
                ):
                    continue
                try_exec = values.get("TryExec")
                if try_exec and not (
                    (Path(try_exec).is_absolute() and os.access(try_exec, os.X_OK))
                    or shutil.which(try_exec)
                ):
                    continue
                current_desktops = {
                    item for item in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":") if item
                }
                only_show = {item for item in values.get("OnlyShowIn", "").split(";") if item}
                not_show = {item for item in values.get("NotShowIn", "").split(";") if item}
                if (
                    only_show and not current_desktops.intersection(only_show)
                ) or current_desktops.intersection(not_show):
                    continue
                categories = tuple(
                    category for category in values.get("Categories", "").split(";") if category
                )
                entries[desktop_id] = AppEntry(
                    name=name,
                    command=command,
                    path=str(path),
                    icon=values.get("Icon", ""),
                    description=_localized_value(values, "Comment", locales),
                    categories=categories,
                    desktop_id=desktop_id,
                    terminal=values.get("Terminal", "false").lower() == "true",
                    dbus_activatable=values.get("DBusActivatable", "false").lower() == "true",
                )
        return sorted(entries.values(), key=lambda item: item.name.casefold())

    def refresh(self) -> int:
        """Rescan XDG application directories and return the new entry count."""
        self.entries = self._scan()
        return len(self.entries)

    def search(self, query: str) -> list[AppEntry]:
        needle = query.casefold().strip()
        return sorted(
            (
                entry
                for entry in self.entries
                if needle in entry.name.casefold()
                or needle in entry.description.casefold()
                or any(needle in category.casefold() for category in entry.categories)
            ),
            key=lambda entry: (-self._frecency_score(entry), entry.name.casefold()),
        )[:80]

    def launch(self, entry: AppEntry) -> bool:
        result = start_command(["gio", "launch", entry.path])
        if result.started:
            self.record_launch(entry)
            return True
        if entry.terminal:
            clean_cmd = " ".join(
                tok for tok in entry.command.split() if not tok.startswith("%")
            )
            if clean_cmd:
                for term_cmd in (
                    ["exo-open", "--launch", "TerminalEmulator", clean_cmd],
                    ["xfce4-terminal", "-e", clean_cmd],
                ):
                    if shutil.which(term_cmd[0]) and start_command(term_cmd).started:
                        self.record_launch(entry)
                        return True
        return False
