"""Unified design tokens and GTK3 CSS helpers (no widget construction)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DesignTokens:
    """Theme-aware spacing, typography, radii, and motion tokens."""

    space_xs: int = 4
    space_sm: int = 8
    space_md: int = 12
    space_lg: int = 18
    space_xl: int = 24
    radius_sm: int = 6
    radius_md: int = 10
    radius_lg: int = 14
    font_title_pt: int = 14
    font_heading_pt: int = 11
    font_body_pt: int = 10
    font_caption_pt: int = 9
    transition_ms: int = 140
    reduced_motion: bool = False

    @property
    def effective_transition_ms(self) -> int:
        return 0 if self.reduced_motion else self.transition_ms


def build_css(tokens: DesignTokens | None = None) -> str:
    """Return theme-respecting GTK3 CSS using system color variables."""
    t = tokens or DesignTokens()
    return f"""
.kali-ux-card {{
    border-radius: {t.radius_md}px;
    padding: {t.space_md}px;
    border: 1px solid alpha(@theme_fg_color, 0.14);
    background-color: alpha(@theme_base_color, 0.72);
}}
.kali-ux-badge {{
    border-radius: {t.radius_sm}px;
    padding: 2px {t.space_sm}px;
    font-size: {t.font_caption_pt}pt;
    background-color: alpha(@theme_selected_bg_color, 0.20);
}}
.kali-ux-muted {{
    opacity: 0.75;
    font-size: {t.font_caption_pt}pt;
}}
.kali-ux-title {{
    font-weight: 700;
    font-size: {t.font_title_pt}pt;
}}
"""
