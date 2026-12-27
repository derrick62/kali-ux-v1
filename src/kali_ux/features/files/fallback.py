"""Native system file-manager fallback resolution (never mutates MIME defaults)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import shutil
import subprocess

from kali_ux.features.files.model import Location

DEFAULT_FALLBACK_DESKTOP_ID = "thunar.desktop"
DEFAULT_FALLBACK_BINARY = "thunar"
SELF_DESKTOP_IDS: frozenset[str] = frozenset(
    {
        "kali-ux-files.desktop",
        "kali-ux.desktop",
    }
)


@dataclass(frozen=True)
class FallbackTarget:
    """Resolved native file manager to delegate unsupported workflows to."""

    desktop_id: str | None
    display_name: str
    executable: str | None = None
    is_configured_default: bool = False


def resolve_native_fallback(
    configured_default: FallbackTarget | None,
    *,
    available_handlers: Iterable[FallbackTarget] = (),
    thunar_available: bool = True,
    self_desktop_ids: frozenset[str] = SELF_DESKTOP_IDS,
) -> FallbackTarget | None:
    """Resolve the native fallback file manager.

    Policy (per FILES_EXPERIENCE.md §2.1):
    1. Prefer the desktop's configured default handler for ``inode/directory``,
       as long as it is not Kali UX Files itself (preventing self-recursion).
    2. Otherwise, check installed ``inode/directory`` handlers for Thunar
       (``thunar.desktop``) or another non-self handler.
    3. Finally, fall back to the ``thunar`` binary when available on the system.
    """
    if configured_default is not None and configured_default.desktop_id not in self_desktop_ids:
        return FallbackTarget(
            desktop_id=configured_default.desktop_id,
            display_name=configured_default.display_name,
            executable=configured_default.executable,
            is_configured_default=True,
        )

    handlers = [h for h in available_handlers if h.desktop_id not in self_desktop_ids]
    for handler in handlers:
        if handler.desktop_id == DEFAULT_FALLBACK_DESKTOP_ID:
            return FallbackTarget(
                desktop_id=handler.desktop_id,
                display_name=handler.display_name,
                executable=handler.executable,
                is_configured_default=False,
            )

    if thunar_available:
        return FallbackTarget(
            desktop_id=DEFAULT_FALLBACK_DESKTOP_ID,
            display_name="Thunar",
            executable=DEFAULT_FALLBACK_BINARY,
            is_configured_default=False,
        )

    if handlers:
        first = handlers[0]
        return FallbackTarget(
            desktop_id=first.desktop_id,
            display_name=first.display_name,
            executable=first.executable,
            is_configured_default=False,
        )

    return None


def discover_native_fallback() -> FallbackTarget | None:
    """Query GIO desktop MIME handlers and PATH to resolve the native fallback app."""
    configured: FallbackTarget | None = None
    available: list[FallbackTarget] = []
    try:
        from gi.repository import Gio

        default_app = Gio.AppInfo.get_default_for_type("inode/directory", False)
        if default_app is not None:
            configured = FallbackTarget(
                desktop_id=default_app.get_id(),
                display_name=default_app.get_name() or "File Manager",
                executable=default_app.get_executable(),
                is_configured_default=True,
            )
        for app in Gio.AppInfo.get_all_for_type("inode/directory"):
            available.append(
                FallbackTarget(
                    desktop_id=app.get_id(),
                    display_name=app.get_name() or "File Manager",
                    executable=app.get_executable(),
                )
            )
    except Exception:
        pass

    thunar_available = shutil.which(DEFAULT_FALLBACK_BINARY) is not None
    return resolve_native_fallback(
        configured,
        available_handlers=available,
        thunar_available=thunar_available,
    )


def launch_native_fallback(
    uri: str,
    target: FallbackTarget | None = None,
) -> tuple[bool, str | None]:
    """Open a location URI in the resolved native fallback file manager."""
    resolved = target or discover_native_fallback()
    if resolved is None:
        return False, "No native file manager is available on this system."

    try:
        from gi.repository import Gio

        if resolved.desktop_id:
            app_info = Gio.DesktopAppInfo.new(resolved.desktop_id)
            if app_info is not None:
                app_info.launch_uris([uri], None)
                return True, None
    except Exception:
        pass

    if resolved.executable and shutil.which(resolved.executable):
        loc = Location.from_uri(uri)
        arg = loc.posix_path or uri
        try:
            subprocess.Popen(
                [resolved.executable, arg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True, None
        except OSError as exc:
            return False, str(exc)

    return False, f"Could not launch {resolved.display_name}."
