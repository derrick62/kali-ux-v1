"""Windows 11-style multi-pane Snap Layout templates and pure geometry helpers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SnapZone:
    """One clickable pane inside a multi-pane Snap Layout template."""

    zone_id: str
    label: str
    fx: float
    fy: float
    fw: float
    fh: float


@dataclass(frozen=True)
class SnapTemplate:
    """A multi-pane Snap Layout template (e.g. 50/50, 65/35, 3-column, 2x2)."""

    template_id: str
    name: str
    zones: tuple[SnapZone, ...]


SNAP_TEMPLATES: tuple[SnapTemplate, ...] = (
    SnapTemplate(
        "halves",
        "50 / 50 Split",
        (
            SnapZone("left", "Left Half", 0.0, 0.0, 0.5, 1.0),
            SnapZone("right", "Right Half", 0.5, 0.0, 0.5, 1.0),
        ),
    ),
    SnapTemplate(
        "priority",
        "65 / 35 Split",
        (
            SnapZone("main-left", "Primary Left", 0.0, 0.0, 0.65, 1.0),
            SnapZone("side-right", "Side Right", 0.65, 0.0, 0.35, 1.0),
        ),
    ),
    SnapTemplate(
        "columns",
        "3 Columns",
        (
            SnapZone("col-1", "Left Column", 0.0, 0.0, 1 / 3, 1.0),
            SnapZone("col-2", "Center Column", 1 / 3, 0.0, 1 / 3, 1.0),
            SnapZone("col-3", "Right Column", 2 / 3, 0.0, 1 / 3, 1.0),
        ),
    ),
    SnapTemplate(
        "split-right",
        "1 + 2 Split",
        (
            SnapZone("left", "Left Half", 0.0, 0.0, 0.5, 1.0),
            SnapZone("top-right", "Top Right", 0.5, 0.0, 0.5, 0.5),
            SnapZone("bottom-right", "Bottom Right", 0.5, 0.5, 0.5, 0.5),
        ),
    ),
    SnapTemplate(
        "grid",
        "2 × 2 Grid",
        (
            SnapZone("top-left", "Top Left", 0.0, 0.0, 0.5, 0.5),
            SnapZone("top-right", "Top Right", 0.5, 0.0, 0.5, 0.5),
            SnapZone("bottom-left", "Bottom Left", 0.0, 0.5, 0.5, 0.5),
            SnapZone("bottom-right", "Bottom Right", 0.5, 0.5, 0.5, 0.5),
        ),
    ),
    SnapTemplate(
        "focus-center",
        "Center Focus",
        (
            SnapZone("side-left", "Left Rail", 0.0, 0.0, 0.25, 1.0),
            SnapZone("center", "Center Focus", 0.25, 0.0, 0.5, 1.0),
            SnapZone("side-right", "Right Rail", 0.75, 0.0, 0.25, 1.0),
        ),
    ),
)


def zone_geometry(
    zone: SnapZone, work_area: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    """Convert a SnapZone into concrete pixel (x, y, width, height) inside work_area."""
    wa_x, wa_y, wa_w, wa_h = work_area
    if wa_w <= 0 or wa_h <= 0:
        return None
    offset_x = round(zone.fx * wa_w)
    offset_y = round(zone.fy * wa_h)
    width = round(zone.fw * wa_w)
    height = round(zone.fh * wa_h)
    if zone.fx + zone.fw >= 0.99:
        width = wa_w - offset_x
    if zone.fy + zone.fh >= 0.99:
        height = wa_h - offset_y
    return wa_x + offset_x, wa_y + offset_y, max(1, width), max(1, height)


def complementary_zones(template: SnapTemplate, chosen: SnapZone) -> tuple[SnapZone, ...]:
    """Return the remaining zones in *template* after snapping to *chosen*."""
    return tuple(z for z in template.zones if z.zone_id != chosen.zone_id)


STACKED_TEMPLATE = SnapTemplate(
    "stacked",
    "Top / Bottom",
    (
        SnapZone("top", "Top Half", 0.0, 0.0, 1.0, 0.5),
        SnapZone("bottom", "Bottom Half", 0.0, 0.5, 1.0, 0.5),
    ),
)


def templates_for_work_area(
    work_area: tuple[int, int, int, int],
) -> tuple[SnapTemplate, ...]:
    """Return Snap Layout templates adapted to monitor width and orientation."""
    _wx, _wy, wa_w, wa_h = work_area
    if wa_w <= 0 or wa_h <= 0:
        return SNAP_TEMPLATES
    if wa_h > wa_w:
        # Portrait display: favor vertical stacking + 2x2 grid
        by_id = {t.template_id: t for t in SNAP_TEMPLATES}
        return (STACKED_TEMPLATE, by_id["grid"], by_id["halves"])
    if wa_w < 1400:
        # Compact laptop display: omit 3-column and 25%-rail layouts
        return tuple(
            t for t in SNAP_TEMPLATES if t.template_id not in {"columns", "focus-center"}
        )
    return SNAP_TEMPLATES
