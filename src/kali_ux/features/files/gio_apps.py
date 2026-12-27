"""Desktop application discovery, default-app association, and terminal launching via GIO."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from kali_ux.features.files.gio_directory import OpenFileResult, _load_gio, describe_mime_type
from kali_ux.features.files.model import Location


def open_file_uri(uri: str) -> OpenFileResult:
    """Open a file URI using the desktop's configured default application via GIO."""
    try:
        Gio, _GLib = _load_gio()
        launched = Gio.AppInfo.launch_default_for_uri(uri, None)
        if not launched:
            return OpenFileResult(
                uri=uri,
                ok=False,
                error_message="Desktop default application could not be launched.",
            )
        return OpenFileResult(uri=uri, ok=True)
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc) or "No default application available."
        return OpenFileResult(uri=uri, ok=False, error_message=msg)


def open_files_uris(
    items: Sequence[tuple[str, str]],
    *,
    load_gio: Callable[[], tuple[object, object]] | None = None,
) -> list[OpenFileResult]:
    """Open multiple ``(uri, mime_type)`` files, grouping URIs by their default application.

    Grouping by default ``Gio.AppInfo`` and invoking ``launch_uris(batch, None)``
    matches Thunar's behavior so media players (VLC, Parole, Audacious, mpv, etc.)
    receive all selected songs together as one playlist instead of replacing each other.
    """
    entries = [(uri, mime) for uri, mime in items if uri]
    if not entries:
        return []
    if len(entries) == 1:
        return [open_file_uri(entries[0][0])]

    gio_loader = load_gio or _load_gio
    try:
        Gio, _GLib = gio_loader()
    except Exception:
        return [open_file_uri(uri) for uri, _mime in entries]

    grouped: dict[str, tuple[object, list[str]]] = {}
    group_order: list[str] = []
    fallback_uris: list[str] = []

    for uri, mime in entries:
        eff_mime = mime
        if not eff_mime:
            try:
                guessed, _uncertain = Gio.content_type_guess(uri, None)
                eff_mime = str(guessed or "")
            except Exception:
                eff_mime = ""
        app = None
        if eff_mime:
            try:
                app = Gio.AppInfo.get_default_for_type(eff_mime, False)
            except Exception:
                app = None
        app_id = app.get_id() if app is not None else None
        if app is not None and app_id:
            if app_id not in grouped:
                grouped[app_id] = (app, [])
                group_order.append(app_id)
            grouped[app_id][1].append(uri)
        else:
            fallback_uris.append(uri)

    results_by_uri: dict[str, OpenFileResult] = {}
    for app_id in group_order:
        app, batch = grouped[app_id]
        try:
            launched = app.launch_uris(batch, None)
            if launched:
                for uri in batch:
                    results_by_uri[uri] = OpenFileResult(uri=uri, ok=True)
                continue
        except Exception:
            pass
        for uri in batch:
            results_by_uri[uri] = open_file_uri(uri)

    for uri in fallback_uris:
        results_by_uri[uri] = open_file_uri(uri)

    return [results_by_uri[uri] for uri, _mime in entries]


@dataclass(frozen=True)
class AppChoice:
    """Installed desktop application entry with its real GIO icon."""

    desktop_id: str
    display_name: str
    gicon: object | None = None


def _load_desktop_app_info(desktop_id: str):
    """Load a DesktopAppInfo using GioUnix when available, returning None if missing."""
    try:
        from gi.repository import GioUnix

        return GioUnix.DesktopAppInfo.new(desktop_id)
    except TypeError:
        return None
    except Exception:
        try:
            Gio, _ = _load_gio()
            return Gio.DesktopAppInfo.new(desktop_id)
        except TypeError:
            return None


def get_app_gicon(desktop_id: str | None):
    """Return the real Gio.Icon for a desktop ID, or None if unavailable."""
    if not desktop_id:
        return None
    try:
        info = _load_desktop_app_info(desktop_id)
        return info.get_icon() if info is not None else None
    except Exception:
        return None


def list_apps_for_mime(mime_type: str, *, limit: int = 10) -> list[AppChoice]:
    """Return installed desktop applications with their real GIO icons for a MIME type."""
    if not mime_type:
        return []
    try:
        Gio, _ = _load_gio()
        apps = Gio.AppInfo.get_all_for_type(mime_type)
    except Exception:
        return []
    seen: set[str] = set()
    result: list[AppChoice] = []
    for app in apps:
        app_id = app.get_id()
        if not app_id or app_id in seen or app_id in ("kali-ux-files.desktop", "kali-ux.desktop"):
            continue
        seen.add(app_id)
        name = app.get_display_name() or app.get_name() or app_id
        gicon = app.get_icon()
        result.append(AppChoice(desktop_id=str(app_id), display_name=str(name), gicon=gicon))
        if len(result) >= limit:
            break
    return result


def list_all_desktop_apps() -> list[AppChoice]:
    """Return all user-visible installed desktop applications sorted by name."""
    try:
        Gio, _ = _load_gio()
        apps = Gio.AppInfo.get_all()
    except Exception:
        return []
    seen: set[str] = set()
    result: list[AppChoice] = []
    for app in apps:
        if not app.should_show():
            continue
        app_id = app.get_id()
        if not app_id or app_id in seen or app_id in ("kali-ux-files.desktop", "kali-ux.desktop"):
            continue
        seen.add(app_id)
        name = app.get_display_name() or app.get_name() or app_id
        result.append(AppChoice(desktop_id=str(app_id), display_name=str(name), gicon=app.get_icon()))
    result.sort(key=lambda a: a.display_name.lower())
    return result


def get_default_app_for_mime(mime_type: str) -> AppChoice | None:
    """Return the currently configured default desktop application for a MIME type."""
    if not mime_type:
        return None
    try:
        Gio, _ = _load_gio()
        app = Gio.AppInfo.get_default_for_type(mime_type, False)
        if app is None:
            return None
        app_id = app.get_id()
        if not app_id:
            return None
        name = app.get_display_name() or app.get_name() or app_id
        return AppChoice(desktop_id=str(app_id), display_name=str(name), gicon=app.get_icon())
    except Exception:
        return None


def set_default_app_for_mime(mime_type: str, desktop_id: str) -> tuple[bool, str]:
    """Set desktop_id as the user's XDG default application for mime_type via GIO."""
    if not mime_type or not desktop_id:
        return False, "MIME type and application ID are required."
    try:
        app_info = _load_desktop_app_info(desktop_id)
        if app_info is None:
            return False, f"Application '{desktop_id}' is not installed."
        ok = bool(app_info.set_as_default_for_type(mime_type))
        if not ok:
            return False, f"Could not set {app_info.get_display_name() or desktop_id} as default."
        name = app_info.get_display_name() or desktop_id
        return True, f"Set {name} as default for {describe_mime_type(mime_type)}."
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc) or "Could not update default application."
        return False, msg


def open_files_with_app(
    uris: Sequence[str],
    desktop_id: str,
    *,
    load_desktop_app_info: Callable[[str], object] | None = None,
) -> OpenFileResult:
    """Launch one or more file URIs together with a specific installed desktop application."""
    uri_list = [u for u in uris if u]
    first_uri = uri_list[0] if uri_list else ""
    if not uri_list:
        return OpenFileResult(uri="", ok=False, error_message="No files selected.")
    app_loader = load_desktop_app_info or _load_desktop_app_info
    try:
        app_info = app_loader(desktop_id)
        if app_info is None:
            return OpenFileResult(
                uri=first_uri,
                ok=False,
                error_message=f"Application '{desktop_id}' is not installed.",
            )
        launched = app_info.launch_uris(uri_list, None)
        if not launched:
            return OpenFileResult(
                uri=first_uri,
                ok=False,
                error_message=f"Could not launch {app_info.get_display_name() or desktop_id}.",
            )
        return OpenFileResult(uri=first_uri, ok=True)
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc) or "Could not launch application."
        return OpenFileResult(uri=first_uri, ok=False, error_message=msg)


def open_file_with_app(uri: str, desktop_id: str) -> OpenFileResult:
    """Launch a file URI with a specific installed desktop application."""
    return open_files_with_app([uri], desktop_id)


def run_file_in_terminal(uri: str) -> tuple[bool, str | None]:
    """Execute an executable script or binary in the user's terminal emulator."""
    path = Location.from_uri(uri).posix_path
    if not path or not os.path.isfile(path):
        return False, "File is not a local executable."
    cwd = str(Path(path).parent)
    candidates = (
        ("xfce4-terminal", ["--working-directory", cwd, "--hold", "-e", path]),
        ("qterminal", ["--workdir", cwd, "-e", path]),
        ("x-terminal-emulator", ["-e", path]),
        ("xterm", ["-hold", "-e", path]),
    )
    for binary, args in candidates:
        exe = shutil.which(binary)
        if exe:
            try:
                subprocess.Popen(
                    [exe, *args],
                    cwd=cwd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, None
            except OSError as exc:
                return False, str(exc)
    return False, "No supported terminal emulator found."


def open_terminal_at(uri: str) -> tuple[bool, str | None]:
    """Open the user's XFCE/Kali terminal emulator in the given directory URI."""
    loc = Location.from_uri(uri)
    cwd = loc.posix_path
    if not cwd or not os.path.isdir(cwd):
        return False, "Open Terminal requires a local directory."

    candidates = (
        ("xfce4-terminal", ["--working-directory", cwd]),
        ("qterminal", ["--workdir", cwd]),
        ("x-terminal-emulator", []),
        ("gnome-terminal", ["--working-directory", cwd]),
        ("xterm", []),
    )
    for binary, args in candidates:
        exe = shutil.which(binary)
        if exe:
            try:
                subprocess.Popen(
                    [exe, *args],
                    cwd=cwd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, None
            except OSError as exc:
                return False, str(exc)
    return False, "No supported terminal emulator found."
