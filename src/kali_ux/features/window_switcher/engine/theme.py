"""Theme management: CSS definitions and system-theme resolution.

Importing this module requires GTK3 gi bindings to already be loaded.
All CSS strings live here so that both SwitcherOverlay and TaskView use the
same colour tokens and both respond to system dark/light preference changes.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# CSS — shared design tokens (colours, radii, font sizes)
# ---------------------------------------------------------------------------

DARK_CSS = """\
window#swipeswitch-overlay,
window#swipeswitch-task-view {
  background-color: rgba(5, 8, 14, 0.52);
}
window#kali-ux-popup,
window#snap-assist-overlay {
  background-color: transparent;
}
window#swipeswitch-overlay .frame,
window#swipeswitch-task-view .frame,
window#kali-ux-popup .frame,
window#snap-assist-overlay .frame {
  background-color: rgba(24, 30, 42, 0.94);
  border: 1px solid rgba(255,255,255,0.16);
  border-radius: 24px;
  padding: 24px;
}
.heading  { color: #f7f9fd; font-size: 21px; font-weight: 700; }
.subheading { color: #bcc6d6; font-size: 12px; }
.counter {
  color: #f4f7ff; background-color: rgba(255,255,255,0.10);
  border: 1px solid rgba(255,255,255,0.15); border-radius: 13px;
  padding: 7px 12px; font-size: 12px; font-weight: 700;
}
.card {
  background-color: rgba(255,255,255,0.055);
  border: 3px solid rgba(255,255,255,0.10);
  border-radius: 18px; padding: 11px;
  transition: border-color 140ms ease-in-out,
              background-color 140ms ease-in-out,
              box-shadow 140ms ease-in-out;
}
.card.attention  { border-color: rgba(255,184,76,0.85); }
.card.minimized .preview-area { opacity: 0.55; }
.card.minimized .title        { opacity: 0.70; }
.card.selected {
  background-color: rgba(75,132,224,0.16);
  border-color: #8fc0ff;
  box-shadow: 0 0 14px rgba(96,160,255,0.38);
}
.preview-area { background-color: rgba(8,12,19,0.86); border-radius: 10px; }
.title          { color: #d4dbe8; font-size: 13px; font-weight: 600; }
.card.selected .title { color: #ffffff; font-weight: 700; }
.app-icon       { opacity: 1; }
.footer         { color: #b4bfd0; font-size: 11px; }
.scrollbar      { min-height: 6px; }
.edge-left  { background-image: linear-gradient(to right, rgba(24,30,42,0.94), rgba(24,30,42,0)); }
.edge-right { background-image: linear-gradient(to left,  rgba(24,30,42,0.94), rgba(24,30,42,0)); }
/* Task view */
button.task-card {
  background: #252d3c; color: #f5f7fb;
  border: 1px solid #414c60; border-radius: 14px;
  padding: 10px; min-width: 210px; min-height: 160px;
}
button.task-card:hover { background: #34445e; border-color: #79aaff; }
label.task-title { color: #f5f7fb; font-size: 12px; font-weight: 600; }
.task-preview    { background: #111722; border-radius: 8px; }
/* Snap Layouts flyout & preview outline */
.snap-flyout {
  background-color: rgba(24, 30, 42, 0.96);
  border: 1px solid rgba(255,255,255,0.16);
  border-radius: 14px;
  padding: 12px;
}
.snap-template {
  background-color: rgba(255,255,255,0.04);
  border: 1px solid rgba(255,255,255,0.10);
  border-radius: 8px;
  padding: 4px;
}
button.snap-pane {
  min-width: 0;
  min-height: 0;
  padding: 0;
  background-color: rgba(255,255,255,0.14);
  border: 1px solid rgba(255,255,255,0.22);
  border-radius: 5px;
  transition: background-color 100ms ease-in-out, border-color 100ms ease-in-out;
}
button.snap-pane:hover {
  background-color: rgba(96, 160, 255, 0.55);
  border-color: #8fc0ff;
}
window#snap-preview-outline {
  background-color: rgba(96, 160, 255, 0.20);
  border: 2px solid rgba(143, 192, 255, 0.85);
  border-radius: 14px;
}
window#snap-assist-overlay {
  background-color: transparent;
}
button.task-close {
  min-width: 24px;
  min-height: 24px;
  padding: 0;
  border-radius: 999px;
  font-weight: 700;
  font-size: 13px;
  color: #f5f7fb;
  background-color: rgba(15, 22, 34, 0.78);
  border: 1px solid rgba(255, 255, 255, 0.22);
  transition: background-color 120ms ease-in-out, border-color 120ms ease-in-out;
}
button.task-close:hover {
  background-color: #d94343;
  border-color: #ff7a7a;
  color: #ffffff;
}
button.snap-assist-card {
  min-width: 0;
  min-height: 0;
  background: rgba(255, 255, 255, 0.06);
  color: #f5f7fb;
  border: 2px solid rgba(255, 255, 255, 0.12);
  border-radius: 12px;
  padding: 8px;
}
button.snap-assist-card:hover, button.snap-assist-card.selected {
  background: rgba(75, 132, 224, 0.24);
  border-color: #8fc0ff;
}
"""

LIGHT_CSS = """\
window#swipeswitch-overlay,
window#swipeswitch-task-view {
  background-color: rgba(18, 25, 36, 0.38);
}
window#kali-ux-popup,
window#snap-assist-overlay {
  background-color: transparent;
}
window#swipeswitch-overlay .frame,
window#swipeswitch-task-view .frame,
window#kali-ux-popup .frame,
window#snap-assist-overlay .frame {
  background-color: rgba(247,249,253,0.96);
  border: 1px solid rgba(35,48,68,0.18);
  border-radius: 24px; padding: 24px;
}
.heading    { color: #172235; font-size: 21px; font-weight: 700; }
.subheading { color: #5a677c; font-size: 12px; }
.counter {
  color: #1c2b42; background-color: rgba(35,65,105,0.08);
  border: 1px solid rgba(35,65,105,0.16); border-radius: 13px;
  padding: 7px 12px; font-size: 12px; font-weight: 700;
}
.card {
  background-color: rgba(255,255,255,0.94);
  border: 3px solid #e1e7f0;
  border-radius: 18px; padding: 11px;
  transition: border-color 140ms ease-in-out,
              background-color 140ms ease-in-out,
              box-shadow 140ms ease-in-out;
}
.card.attention  { border-color: rgba(222,140,20,0.85); }
.card.minimized .preview-area { opacity: 0.55; }
.card.minimized .title        { opacity: 0.70; }
.card.selected {
  background-color: #eef4ff;
  border-color: #246fce;
  box-shadow: 0 0 14px rgba(52,127,229,0.30);
}
.preview-area { background-color: #e7edf5; border-radius: 10px; }
.title          { color: #3a4960; font-size: 13px; font-weight: 600; }
.card.selected .title { color: #172235; font-weight: 700; }
.app-icon       { opacity: 1; }
.footer         { color: #5a677c; font-size: 11px; }
.scrollbar      { min-height: 6px; }
.edge-left  { background-image: linear-gradient(to right, rgba(247,249,253,0.96), rgba(247,249,253,0)); }
.edge-right { background-image: linear-gradient(to left,  rgba(247,249,253,0.96), rgba(247,249,253,0)); }
/* Task view */
button.task-card {
  background: #f0f4fa; color: #172235;
  border: 1px solid #c8d4e4; border-radius: 14px;
  padding: 10px; min-width: 210px; min-height: 160px;
}
button.task-card:hover { background: #ddeafc; border-color: #246fce; }
label.task-title { color: #172235; font-size: 12px; font-weight: 600; }
.task-preview    { background: #e0e8f4; border-radius: 8px; }
/* Snap Layouts flyout & preview outline */
.snap-flyout {
  background-color: rgba(247, 249, 253, 0.97);
  border: 1px solid rgba(35, 48, 68, 0.18);
  border-radius: 14px;
  padding: 12px;
}
.snap-template {
  background-color: rgba(35, 65, 105, 0.05);
  border: 1px solid rgba(35, 65, 105, 0.14);
  border-radius: 8px;
  padding: 4px;
}
button.snap-pane {
  min-width: 0;
  min-height: 0;
  padding: 0;
  background-color: rgba(35, 65, 105, 0.14);
  border: 1px solid rgba(35, 65, 105, 0.24);
  border-radius: 5px;
  transition: background-color 100ms ease-in-out, border-color 100ms ease-in-out;
}
button.snap-pane:hover {
  background-color: rgba(36, 111, 206, 0.42);
  border-color: #246fce;
}
window#snap-preview-outline {
  background-color: rgba(36, 111, 206, 0.18);
  border: 2px solid rgba(36, 111, 206, 0.85);
  border-radius: 14px;
}
window#snap-assist-overlay {
  background-color: transparent;
}
button.task-close {
  min-width: 24px;
  min-height: 24px;
  padding: 0;
  border-radius: 999px;
  font-weight: 700;
  font-size: 13px;
  color: #172235;
  background-color: rgba(255, 255, 255, 0.90);
  border: 1px solid rgba(35, 65, 105, 0.24);
  transition: background-color 120ms ease-in-out, border-color 120ms ease-in-out;
}
button.task-close:hover {
  background-color: #d94343;
  border-color: #c73232;
  color: #ffffff;
}
button.snap-assist-card {
  min-width: 0;
  min-height: 0;
  background: rgba(255, 255, 255, 0.92);
  color: #172235;
  border: 2px solid #d5deeb;
  border-radius: 12px;
  padding: 8px;
}
button.snap-assist-card:hover, button.snap-assist-card.selected {
  background: #e6f0ff;
  border-color: #246fce;
}
"""


class ThemeManager:
    """Applies and watches the active CSS theme for one GTK screen."""

    def __init__(self, config):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self._Gtk = Gtk
        self._screen = Gdk.Screen.get_default()
        self._provider = Gtk.CssProvider()
        self.config = config

    def update_config(self, config) -> None:
        self.config = config
        self.apply()

    def apply(self) -> None:
        """Load the correct CSS for the current theme preference."""
        css = LIGHT_CSS if self.resolve() == "light" else DARK_CSS
        try:
            self._provider.load_from_data(css.encode())
            self._Gtk.StyleContext.add_provider_for_screen(
                self._screen,
                self._provider,
                self._Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
        except Exception:
            log.exception("Could not apply CSS theme")

    def resolve(self) -> str:
        """Return 'dark' or 'light' honouring config and system preference."""
        theme = getattr(self.config, "theme", "dark")
        if theme in ("auto", "system"):
            try:
                settings = self._Gtk.Settings.get_default()
                if settings.get_property("gtk-application-prefer-dark-theme"):
                    return "dark"
                name = (settings.get_property("gtk-theme-name") or "").lower()
                return "dark" if "dark" in name else "light"
            except Exception:
                return "dark"
        return "light" if theme == "light" else "dark"

    def watch_system_changes(self) -> None:
        """Re-apply CSS whenever the system GTK theme changes."""
        try:
            settings = self._Gtk.Settings.get_default()
            for prop in ("gtk-theme-name", "gtk-application-prefer-dark-theme"):
                settings.connect(f"notify::{prop}", lambda *_: self.apply())
        except Exception:
            log.debug("Could not watch system theme changes", exc_info=True)
