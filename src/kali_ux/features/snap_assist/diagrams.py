"""Theme-aware mini layout diagram widgets for Snap Assist."""

from __future__ import annotations

from kali_ux.features.snap_assist.service import PRESETS


def make_snap_diagram(Gtk, preset: str, *, width: int = 36, height: int = 24):
    """Return a Gtk.DrawingArea illustrating a half/quarter snap region."""
    area = Gtk.DrawingArea()
    area.set_size_request(width, height)
    frac = PRESETS.get(preset, (0, 0, 1, 1))

    def _draw(widget, cr):
        alloc = widget.get_allocation()
        w = max(12, alloc.width)
        h = max(10, alloc.height)
        ctx = widget.get_style_context()
        color = ctx.get_color(widget.get_state_flags())
        r, g, b, a = color.red, color.green, color.blue, color.alpha

        # Outer monitor frame
        cr.set_line_width(1.2)
        cr.set_source_rgba(r, g, b, a * 0.45)
        cr.rectangle(1.5, 1.5, w - 3.0, h - 3.0)
        cr.stroke()

        # Highlighted snap zone
        fx, fy, fw, fh = frac
        pad = 3.0
        inner_w = max(4.0, w - 2 * pad)
        inner_h = max(4.0, h - 2 * pad)
        zx = pad + fx * inner_w + 0.5
        zy = pad + fy * inner_h + 0.5
        zw = max(3.0, fw * inner_w - 1.0)
        zh = max(3.0, fh * inner_h - 1.0)
        cr.set_source_rgba(0.35, 0.62, 0.96, 0.85)
        cr.rectangle(zx, zy, zw, zh)
        cr.fill()
        return False

    area.connect("draw", _draw)
    return area
