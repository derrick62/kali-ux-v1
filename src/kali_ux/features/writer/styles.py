"""Visual design system and theme-aware CSS for Kali UX Writer."""

from __future__ import annotations

from kali_ux.design.tokens import DesignTokens, build_css

ZOOM_MIN = 75
ZOOM_MAX = 200
ZOOM_STEP = 15
DEFAULT_ZOOM = 100
BASE_FONT_SIZE_PT = 11.5


def clamp_zoom(percent: int) -> int:
    """Clamp zoom level to [ZOOM_MIN, ZOOM_MAX]."""
    return max(ZOOM_MIN, min(ZOOM_MAX, int(percent)))


def build_writer_css(tokens: DesignTokens | None = None, *, zoom_percent: int = DEFAULT_ZOOM) -> str:
    """Generate theme-aware GTK3 CSS for Kali UX Writer at the requested zoom level."""
    t = tokens or DesignTokens()
    z = clamp_zoom(zoom_percent)
    font_pt = round(BASE_FONT_SIZE_PT * (z / 100.0), 2)

    writer_css = f"""
/* ── Top chrome: Command bar + Formatting bar ─────────────────────────────── */
.kali-writer-commandbar {{
    padding: 6px 12px;
    background-color: @theme_bg_color;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.10);
}}

.kali-writer-formatbar {{
    padding: 5px 12px;
    background-color: alpha(@theme_base_color, 0.55);
    border-bottom: 1px solid alpha(@theme_fg_color, 0.14);
}}

.kali-writer-tool-btn {{
    padding: 4px 8px;
    min-height: 26px;
    border-radius: 6px;
    border: 1px solid transparent;
    background-image: none;
    background-color: transparent;
}}

.kali-writer-tool-btn:hover {{
    background-color: alpha(@theme_fg_color, 0.08);
    border-color: alpha(@theme_fg_color, 0.12);
}}

.kali-writer-tool-btn:checked,
.kali-writer-tool-btn:active {{
    background-color: alpha(@theme_selected_bg_color, 0.22);
    border-color: alpha(@theme_selected_bg_color, 0.55);
    color: @theme_fg_color;
}}

.kali-writer-primary-btn {{
    padding: 4px 10px;
    min-height: 26px;
    border-radius: 6px;
    font-weight: 600;
}}

.kali-writer-doc-badge {{
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 8.5pt;
    font-weight: 600;
    background-color: alpha(@theme_fg_color, 0.08);
}}

.kali-writer-doc-badge-dirty {{
    background-color: alpha(@theme_selected_bg_color, 0.22);
}}

.kali-writer-doc-badge-error {{
    background-color: alpha(#e01b24, 0.20);
}}

/* ── Find bar ─────────────────────────────────────────────────────────────── */
.kali-writer-findbar {{
    padding: 6px 14px;
    background-color: @theme_base_color;
    border-bottom: 1px solid alpha(@theme_fg_color, 0.14);
}}

/* ── Document workspace & elevated paper sheet ────────────────────────────── */
.kali-writer-viewport {{
    background-color: shade(@theme_bg_color, 0.93);
}}

.kali-writer-page {{
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_fg_color, 0.16);
    border-radius: 4px;
    box-shadow: 0 4px 18px alpha(#000000, 0.16), 0 1px 3px alpha(#000000, 0.10);
}}

.kali-writer-textview,
.kali-writer-textview text {{
    background-color: @theme_base_color;
    color: @theme_text_color;
    font-size: {font_pt}pt;
}}

.kali-writer-page-header {{
    font-size: 8.5pt;
    opacity: 0.55;
    padding-bottom: 10px;
    border-bottom: 1px dashed alpha(@theme_fg_color, 0.10);
    margin-bottom: 10px;
}}

.kali-writer-page-footer {{
    font-size: 8.5pt;
    opacity: 0.55;
    padding-top: 10px;
    border-top: 1px dashed alpha(@theme_fg_color, 0.10);
    margin-top: 10px;
}}

/* ── Contextual right-side Inspector ──────────────────────────────────────── */
.kali-writer-inspector {{
    background-color: @theme_bg_color;
    border-left: 1px solid alpha(@theme_fg_color, 0.14);
    padding: 10px 12px;
}}

.kali-writer-inspector-heading {{
    font-size: 9pt;
    font-weight: 700;
    opacity: 0.72;
    margin-top: 10px;
    margin-bottom: 4px;
}}

.kali-writer-stat-card {{
    background-color: alpha(@theme_base_color, 0.75);
    border: 1px solid alpha(@theme_fg_color, 0.12);
    border-radius: 8px;
    padding: 10px 12px;
}}

/* ── Status bar & Zoom ────────────────────────────────────────────────────── */
.kali-writer-statusbar {{
    padding: 4px 12px;
    background-color: @theme_bg_color;
    border-top: 1px solid alpha(@theme_fg_color, 0.12);
    font-size: 9pt;
}}

.kali-writer-status-item {{
    opacity: 0.82;
    padding: 0 6px;
}}

.kali-writer-zoom-btn {{
    padding: 1px 6px;
    min-height: 22px;
    min-width: 24px;
    border-radius: 4px;
}}

/* ── Start Screen & Recovery ──────────────────────────────────────────────── */
.kali-writer-start-bg {{
    background-color: @theme_bg_color;
}}

.kali-writer-start-shell {{
    padding: 32px 40px;
}}

.kali-writer-brand-title {{
    font-size: 22pt;
    font-weight: 700;
}}

.kali-writer-brand-subtitle {{
    font-size: 10.5pt;
    opacity: 0.75;
}}

.kali-writer-section-heading {{
    font-size: 10.5pt;
    font-weight: 700;
    opacity: 0.85;
    margin-top: 16px;
    margin-bottom: 6px;
}}

.kali-writer-template-card {{
    padding: 12px;
    border-radius: 10px;
    border: 1px solid alpha(@theme_fg_color, 0.14);
    background-color: @theme_base_color;
    background-image: none;
}}

.kali-writer-template-card:hover {{
    border-color: @theme_selected_bg_color;
    box-shadow: 0 3px 12px alpha(#000000, 0.12);
}}

.kali-writer-template-preview {{
    background-color: alpha(@theme_bg_color, 0.65);
    border: 1px solid alpha(@theme_fg_color, 0.10);
    border-radius: 5px;
    padding: 10px;
    min-height: 76px;
}}

.kali-writer-template-title {{
    font-weight: 700;
    font-size: 10pt;
}}

.kali-writer-template-desc {{
    font-size: 8.5pt;
    opacity: 0.72;
}}

.kali-writer-recent-row {{
    padding: 8px 12px;
    border-radius: 8px;
    border: 1px solid transparent;
    background-image: none;
    background-color: transparent;
}}

.kali-writer-recent-row:hover {{
    background-color: alpha(@theme_base_color, 0.85);
    border-color: alpha(@theme_fg_color, 0.12);
}}

.kali-writer-ext-pill {{
    padding: 2px 7px;
    border-radius: 5px;
    font-size: 8pt;
    font-weight: 700;
    background-color: alpha(@theme_selected_bg_color, 0.18);
}}

.kali-writer-recovery-banner {{
    padding: 10px 14px;
    border-radius: 8px;
    border: 1px solid alpha(@theme_selected_bg_color, 0.45);
    background-color: alpha(@theme_selected_bg_color, 0.12);
}}
"""
    return build_css(t) + "\n" + writer_css
