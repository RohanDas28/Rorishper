"""Tokenized design system, Windows theme sync, typography resolution, and SVG vector icon library."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from rorishper.constants import ICONS_DIR
from rorishper.platform.win32 import is_windows_dark_theme


def _adjust_hex(hex_col: str, lightness_delta: int = 0, sat_scale: float = 1.0) -> str:
    col = QColor(hex_col)
    if not col.isValid():
        col = QColor("#7C6CF0")
    h, s, l, a = col.getHsl()
    if h < 0:
        h = 0
    s = max(0, min(255, int(round(s * sat_scale))))
    l = max(12, min(245, l + lightness_delta))
    out = QColor.fromHsl(h, s, l, a)
    return out.name().upper()


def _rgba_str(hex_col: str, alpha: int) -> str:
    col = QColor(hex_col)
    return f"rgba({col.red()}, {col.green()}, {col.blue()}, {max(0, min(255, alpha))})"


@dataclass(frozen=True)
class ThemeTokens:
    """Complete resolved visual token set for Dark or Light mode + customization."""

    mode: str  # "dark" | "light"
    raw_mode: str  # "dark" | "light" | "system"
    accent_primary: str
    accent_hover: str
    accent_pressed: str
    accent_cobalt: str
    accent_lavender: str
    accent_subtle: str
    accent_border: str

    bg_base: str
    bg_sidebar: str
    bg_surface: str
    bg_surface_alt: str
    bg_elevated: str
    bg_well: str
    bg_control: str
    bg_control_hover: str
    bg_control_pressed: str

    border_subtle: str
    border_control: str
    border_focus: str

    text_primary: str
    text_secondary: str
    text_muted: str

    state_ready: str
    state_listening: str
    state_transcribing: str
    state_loading: str
    state_sleeping: str
    state_error: str

    density: str  # "comfortable" | "compact"
    radius_preset: str  # "sharp" | "balanced" | "soft"
    radius_sm: int
    radius_md: int
    radius_lg: int
    pad_scale: float
    font_family: str
    font_size_pt: float
    reduced_motion: bool
    glass_style: str = "liquid"  # "liquid" | "acrylic" | "crystal" | "solid"
    glass_intensity: int = 72
    ambient_aurora: bool = True
    specular_highlights: bool = True

    @property
    def is_light(self) -> bool:
        return self.mode == "light"

    @property
    def is_glass(self) -> bool:
        return self.glass_style != "solid"


class Palette:
    """Active mutable palette tokens consumed by custom QPainter widgets and pages."""

    THEME_MODE = "dark"
    RAW_THEME_MODE = "dark"
    GLASS_STYLE = "liquid"
    GLASS_INTENSITY = 72
    AMBIENT_AURORA = True
    SPECULAR_HIGHLIGHTS = True
    REDUCED_MOTION = False
    DENSITY = "comfortable"
    PAD_SCALE = 1.0
    RADIUS_SM = 8
    RADIUS_MD = 12
    RADIUS_LG = 14
    FONT_FAMILY = "Segoe UI"
    FONT_SIZE_PT = 10.0

    BG_BASE = "#0B0D12"
    BG_SIDEBAR = "#0F1219"
    BG_SURFACE = "#131722"
    BG_SURFACE_ALT = "#161B28"
    BG_ELEVATED = "#181D2B"
    BG_WELL = "#0E1119"
    BG_CONTROL = "#1B2030"
    BG_CONTROL_HOVER = "#232A3E"
    BG_CONTROL_PRESSED = "#171C2A"

    BORDER_SUBTLE = "#1E2436"
    BORDER_CONTROL = "#272F46"
    BORDER_FOCUS = "#7C6CF0"

    TEXT_PRIMARY = "#F1F3F8"
    TEXT_SECONDARY = "#9AA2B8"
    TEXT_MUTED = "#687087"

    ACCENT_PRIMARY = "#7C6CF0"
    ACCENT_HOVER = "#8D7FF5"
    ACCENT_PRESSED = "#6959DC"
    ACCENT_COBALT = "#6384F5"
    ACCENT_LAVENDER = "#B48EF4"
    ACCENT_SHADOW = "#2E2759"
    ACCENT_SUBTLE = "#1A1E33"
    ACCENT_BORDER = "#292C4E"

    STATE_READY = "#22C58B"
    STATE_LISTENING = "#7C6CF0"
    STATE_TRANSCRIBING = "#B48EF4"
    STATE_LOADING = "#F0A842"
    STATE_SLEEPING = "#6E778D"
    STATE_ERROR = "#EF6461"

    STATE_COLORS: dict[str, str] = {
        "initializing": STATE_LOADING,
        "downloading": ACCENT_COBALT,
        "loading": STATE_LOADING,
        "waking": STATE_LOADING,
        "ready": STATE_READY,
        "listening": STATE_LISTENING,
        "transcribing": STATE_TRANSCRIBING,
        "refining": ACCENT_LAVENDER,
        "pasting": STATE_READY,
        "resource_constrained": STATE_LOADING,
        "cpu_fallback": STATE_LOADING,
        "unloading": STATE_SLEEPING,
        "sleeping": STATE_SLEEPING,
        "error": STATE_ERROR,
        "done": STATE_READY,
    }

    @classmethod
    def is_light(cls) -> bool:
        return cls.THEME_MODE == "light"

    @classmethod
    def is_glass(cls) -> bool:
        return cls.GLASS_STYLE != "solid"


_DARK_BASE: dict[str, str] = {
    "bg_base": "#0C0E14",
    "bg_sidebar": "#10131B",
    "bg_surface": "#131722",
    "bg_surface_alt": "#161B28",
    "bg_elevated": "#191F2E",
    "bg_well": "#0E1119",
    "bg_control": "#1C2131",
    "bg_control_hover": "#242B40",
    "bg_control_pressed": "#171C2A",
    "border_subtle": "#1E2436",
    "border_control": "#29324B",
    "text_primary": "#F1F3F8",
    "text_secondary": "#9BA3B9",
    "text_muted": "#6D768E",
    "state_ready": "#22C58B",
    "state_loading": "#F0A842",
    "state_sleeping": "#6E778D",
    "state_error": "#EF6461",
}

_LIGHT_BASE: dict[str, str] = {
    "bg_base": "#F4F6FB",
    "bg_sidebar": "#FFFFFF",
    "bg_surface": "#FFFFFF",
    "bg_surface_alt": "#F1F4FA",
    "bg_elevated": "#F8FAFE",
    "bg_well": "#EDF0F7",
    "bg_control": "#ECEFF7",
    "bg_control_hover": "#E2E7F4",
    "bg_control_pressed": "#D8DFEF",
    "border_subtle": "#E2E6F0",
    "border_control": "#CFD6E6",
    "text_primary": "#0F172A",
    "text_secondary": "#334155",
    "text_muted": "#526077",
    "state_ready": "#129E6B",
    "state_loading": "#D98218",
    "state_sleeping": "#6B7280",
    "state_error": "#DC4442",
}

_FONT_STACK = ("Inter", "Segoe UI Variable Display", "Segoe UI Variable", "Poppins", "Segoe UI")
_RESOLVED_FONT_FAMILY: str | None = None
_ACTIVE_FONT_OVERRIDE: str = "auto"


def resolve_ui_font_family(preferred: str | None = None) -> str:
    """Pick the configured UI font or best fallback from Inter -> Segoe UI Variable -> Segoe UI."""
    global _RESOLVED_FONT_FAMILY
    pref = (preferred if preferred is not None else _ACTIVE_FONT_OVERRIDE) or "auto"
    if pref != "auto":
        try:
            if pref in set(QFontDatabase.families()):
                return pref
        except (AttributeError, RuntimeError) as exc:
            logging.getLogger(__name__).debug("Custom font lookup failed: %s", exc)
    if _RESOLVED_FONT_FAMILY is not None:
        return _RESOLVED_FONT_FAMILY
    try:
        families = set(QFontDatabase.families())
        for candidate in _FONT_STACK:
            if candidate in families:
                _RESOLVED_FONT_FAMILY = candidate
                return candidate
    except (AttributeError, RuntimeError) as exc:
        logging.getLogger(__name__).debug("Font stack lookup failed: %s", exc)
    _RESOLVED_FONT_FAMILY = "Segoe UI"
    return _RESOLVED_FONT_FAMILY


def ui_font(
    size_pt: float = 10.0,
    weight: QFont.Weight = QFont.Weight.Normal,
    italic: bool = False,
) -> QFont:
    """Create a QFont honoring the active font stack, size scaling, and anti-aliasing."""
    scale = Palette.FONT_SIZE_PT / 10.0 if Palette.FONT_SIZE_PT > 0 else 1.0
    font = QFont()
    if _ACTIVE_FONT_OVERRIDE and _ACTIVE_FONT_OVERRIDE != "auto":
        font.setFamilies([_ACTIVE_FONT_OVERRIDE, *_FONT_STACK])
    else:
        font.setFamilies(list(_FONT_STACK))
    font.setPointSizeF(max(7.5, round(size_pt * scale, 2)))
    font.setWeight(weight)
    font.setItalic(italic)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def display_font(
    size_pt: float = 16.0,
    weight: QFont.Weight = QFont.Weight.DemiBold,
) -> QFont:
    """Refined display font for page titles, centerpiece headlines, and hero readouts."""
    font = ui_font(size_pt, weight)
    if _ACTIVE_FONT_OVERRIDE in ("", "auto"):
        font.setFamilies(
            ["Inter", "Segoe UI Variable Display", "Poppins", "Segoe UI"]
        )
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 98.5)
    return font


def resolve_theme_mode(raw_mode: str) -> str:
    norm = str(raw_mode or "dark").strip().lower()
    if norm == "system":
        return "dark" if is_windows_dark_theme() else "light"
    return "light" if norm == "light" else "dark"


def build_tokens(
    theme_mode: str = "dark",
    accent_color: str = "#7C6CF0",
    ui_density: str = "comfortable",
    corner_radius: str = "balanced",
    font_family: str = "auto",
    font_size_pt: float = 10.0,
    reduced_motion: bool = False,
    glass_style: str = "liquid",
    glass_intensity: int = 72,
    ambient_aurora: bool = True,
    specular_highlights: bool = True,
) -> ThemeTokens:
    resolved_mode = resolve_theme_mode(theme_mode)
    base = _LIGHT_BASE if resolved_mode == "light" else _DARK_BASE

    accent = accent_color if QColor(accent_color).isValid() else "#7C6CF0"
    if resolved_mode == "light":
        # Ensure strong contrast on light surfaces
        c = QColor(accent)
        if c.lightness() > 165:
            accent = _adjust_hex(accent, -36)
        accent_hover = _adjust_hex(accent, 14)
        accent_pressed = _adjust_hex(accent, -18)
        accent_subtle = _adjust_hex(accent, 92, 0.55)
        accent_border = _adjust_hex(accent, 58, 0.65)
    else:
        accent_hover = _adjust_hex(accent, 18)
        accent_pressed = _adjust_hex(accent, -18)
        accent_subtle = _adjust_hex(accent, -82, 0.45)
        accent_border = _adjust_hex(accent, -56, 0.55)

    c_acc = QColor(accent)
    h, s, l, _ = c_acc.getHsl()
    cobalt = (
        QColor.fromHsl(
            (h - 18) % 360 if h >= 0 else 220, max(120, s), min(215, max(115, l))
        )
        .name()
        .upper()
    )
    lavender = (
        QColor.fromHsl(
            (h + 22) % 360 if h >= 0 else 265, max(115, s), min(225, max(125, l + 12))
        )
        .name()
        .upper()
    )

    rad_map = {
        "sharp": (5, 7, 9),
        "balanced": (8, 12, 14),
        "soft": (11, 15, 18),
    }
    r_sm, r_md, r_lg = rad_map.get(str(corner_radius).lower(), (8, 12, 14))
    density_norm = "compact" if str(ui_density).lower() == "compact" else "comfortable"
    pad_scale = 0.78 if density_norm == "compact" else 1.0
    resolved_font = resolve_ui_font_family(font_family)

    return ThemeTokens(
        mode=resolved_mode,
        raw_mode=str(theme_mode or "dark").strip().lower(),
        accent_primary=accent.upper(),
        accent_hover=accent_hover,
        accent_pressed=accent_pressed,
        accent_cobalt=cobalt,
        accent_lavender=lavender,
        accent_subtle=accent_subtle,
        accent_border=accent_border,
        bg_base=base["bg_base"],
        bg_sidebar=base["bg_sidebar"],
        bg_surface=base["bg_surface"],
        bg_surface_alt=base["bg_surface_alt"],
        bg_elevated=base["bg_elevated"],
        bg_well=base["bg_well"],
        bg_control=base["bg_control"],
        bg_control_hover=base["bg_control_hover"],
        bg_control_pressed=base["bg_control_pressed"],
        border_subtle=base["border_subtle"],
        border_control=base["border_control"],
        border_focus=accent.upper(),
        text_primary=base["text_primary"],
        text_secondary=base["text_secondary"],
        text_muted=base["text_muted"],
        state_ready=base["state_ready"],
        state_listening=accent.upper(),
        state_transcribing=lavender,
        state_loading=base["state_loading"],
        state_sleeping=base["state_sleeping"],
        state_error=base["state_error"],
        density=density_norm,
        radius_preset=str(corner_radius).lower(),
        radius_sm=r_sm,
        radius_md=r_md,
        radius_lg=r_lg,
        pad_scale=pad_scale,
        font_family=resolved_font,
        font_size_pt=float(font_size_pt),
        reduced_motion=bool(reduced_motion),
        glass_style=(
            str(glass_style).lower()
            if str(glass_style).lower() in ("liquid", "acrylic", "crystal", "solid")
            else "liquid"
        ),
        glass_intensity=max(20, min(100, int(glass_intensity))),
        ambient_aurora=bool(ambient_aurora),
        specular_highlights=bool(specular_highlights),
    )


def apply_tokens_to_palette(tokens: ThemeTokens, font_override: str = "auto") -> None:
    """Synchronize the global Palette tokens and clear cached icon/visualizer brushes."""
    global _ACTIVE_FONT_OVERRIDE
    _ACTIVE_FONT_OVERRIDE = font_override or "auto"

    Palette.THEME_MODE = tokens.mode
    Palette.RAW_THEME_MODE = tokens.raw_mode
    Palette.GLASS_STYLE = tokens.glass_style
    Palette.GLASS_INTENSITY = tokens.glass_intensity
    Palette.AMBIENT_AURORA = tokens.ambient_aurora
    Palette.SPECULAR_HIGHLIGHTS = tokens.specular_highlights
    Palette.REDUCED_MOTION = tokens.reduced_motion
    Palette.DENSITY = tokens.density
    Palette.PAD_SCALE = tokens.pad_scale
    Palette.RADIUS_SM = tokens.radius_sm
    Palette.RADIUS_MD = tokens.radius_md
    Palette.RADIUS_LG = tokens.radius_lg
    Palette.FONT_FAMILY = tokens.font_family
    Palette.FONT_SIZE_PT = tokens.font_size_pt

    Palette.BG_BASE = tokens.bg_base
    Palette.BG_SIDEBAR = tokens.bg_sidebar
    Palette.BG_SURFACE = tokens.bg_surface
    Palette.BG_SURFACE_ALT = tokens.bg_surface_alt
    Palette.BG_ELEVATED = tokens.bg_elevated
    Palette.BG_WELL = tokens.bg_well
    Palette.BG_CONTROL = tokens.bg_control
    Palette.BG_CONTROL_HOVER = tokens.bg_control_hover
    Palette.BG_CONTROL_PRESSED = tokens.bg_control_pressed

    Palette.BORDER_SUBTLE = tokens.border_subtle
    Palette.BORDER_CONTROL = tokens.border_control
    Palette.BORDER_FOCUS = tokens.border_focus

    Palette.TEXT_PRIMARY = tokens.text_primary
    Palette.TEXT_SECONDARY = tokens.text_secondary
    Palette.TEXT_MUTED = tokens.text_muted

    Palette.ACCENT_PRIMARY = tokens.accent_primary
    Palette.ACCENT_HOVER = tokens.accent_hover
    Palette.ACCENT_PRESSED = tokens.accent_pressed
    Palette.ACCENT_COBALT = tokens.accent_cobalt
    Palette.ACCENT_LAVENDER = tokens.accent_lavender
    Palette.ACCENT_SUBTLE = tokens.accent_subtle
    Palette.ACCENT_BORDER = tokens.accent_border

    Palette.STATE_READY = tokens.state_ready
    Palette.STATE_LISTENING = tokens.state_listening
    Palette.STATE_TRANSCRIBING = tokens.state_transcribing
    Palette.STATE_LOADING = tokens.state_loading
    Palette.STATE_SLEEPING = tokens.state_sleeping
    Palette.STATE_ERROR = tokens.state_error

    Palette.STATE_COLORS.update(
        {
            "initializing": Palette.STATE_LOADING,
            "downloading": Palette.ACCENT_COBALT,
            "loading": Palette.STATE_LOADING,
            "waking": Palette.STATE_LOADING,
            "ready": Palette.STATE_READY,
            "listening": Palette.STATE_LISTENING,
            "transcribing": Palette.STATE_TRANSCRIBING,
            "refining": Palette.ACCENT_LAVENDER,
            "pasting": Palette.STATE_READY,
            "resource_constrained": Palette.STATE_LOADING,
            "cpu_fallback": Palette.STATE_LOADING,
            "unloading": Palette.STATE_SLEEPING,
            "sleeping": Palette.STATE_SLEEPING,
            "error": Palette.STATE_ERROR,
            "done": Palette.STATE_READY,
        }
    )
    svg_pixmap.cache_clear()


def set_theme_mode(
    mode: str,
    accent_color: str = "#7C6CF0",
    ui_density: str = "comfortable",
    corner_radius: str = "balanced",
    font_family: str = "auto",
    font_size_pt: float = 10.0,
    reduced_motion: bool = False,
) -> str:
    """Backward-compatible entrypoint updating Palette from ThemeTokens."""
    tokens = build_tokens(
        theme_mode=mode,
        accent_color=accent_color,
        ui_density=ui_density,
        corner_radius=corner_radius,
        font_family=font_family,
        font_size_pt=font_size_pt,
        reduced_motion=reduced_motion,
    )
    apply_tokens_to_palette(tokens, font_override=font_family)
    return tokens.mode


def load_stylesheet(theme_mode: str = "dark", tokens: ThemeTokens | None = None) -> str:
    """Load styles.qss and inject resolved ThemeTokens."""
    qss_path = Path(__file__).resolve().parent / "styles.qss"
    try:
        raw = qss_path.read_text(encoding="utf-8")
    except OSError:
        return ""

    tok = tokens or build_tokens(theme_mode=theme_mode)
    base_px = max(11, int(round(tok.font_size_pt * 1.25)))
    title_px = base_px + 9
    sub_px = base_px
    pad_v = 5 if tok.density == "compact" else 7
    pad_h = 10 if tok.density == "compact" else 13
    scroll_w = 7 if tok.density == "compact" else 8

    is_light = tok.is_light
    gs = tok.glass_style
    gi = max(0.2, min(1.0, tok.glass_intensity / 100.0))

    if gs == "solid":
        sidebar_bg = tok.bg_sidebar
        surface_bg = tok.bg_surface
        surface_alt_bg = tok.bg_surface_alt
        elevated_bg = tok.bg_elevated
        well_bg = tok.bg_well
        control_bg = tok.bg_control
        control_hov_bg = tok.bg_control_hover
        border_sub = tok.border_subtle
        border_top = tok.border_subtle
        border_ctrl = tok.border_control
        workspace_bg = tok.bg_base
        stage_bg = tok.bg_surface
    else:
        # Translucent Liquid / Acrylic / Crystal glass layers
        if gs == "crystal":
            surf_a_d, surf_a_l = int(95 + 70 * gi), int(120 + 80 * gi)
            side_a_d, side_a_l = int(115 + 65 * gi), int(145 + 75 * gi)
            spec_a_d, spec_a_l = int(58 + 38 * gi), int(190 + 45 * gi)
            rim_a_d, rim_a_l = int(38 + 26 * gi), int(130 + 50 * gi)
        elif gs == "acrylic":
            surf_a_d, surf_a_l = int(155 + 60 * gi), int(175 + 55 * gi)
            side_a_d, side_a_l = int(170 + 55 * gi), int(195 + 45 * gi)
            spec_a_d, spec_a_l = int(32 + 24 * gi), int(155 + 50 * gi)
            rim_a_d, rim_a_l = int(22 + 18 * gi), int(95 + 40 * gi)
        else:  # "liquid"
            surf_a_d, surf_a_l = int(122 + 62 * gi), int(148 + 68 * gi)
            side_a_d, side_a_l = int(140 + 58 * gi), int(172 + 58 * gi)
            spec_a_d, spec_a_l = int(48 + 34 * gi), int(195 + 45 * gi)
            rim_a_d, rim_a_l = int(30 + 22 * gi), int(120 + 45 * gi)

        if not tok.specular_highlights:
            spec_a_d = rim_a_d
            spec_a_l = rim_a_l

        if is_light:
            sidebar_bg = f"rgba(255, 255, 255, {side_a_l})"
            surface_bg = f"rgba(255, 255, 255, {surf_a_l})"
            surface_alt_bg = f"rgba(246, 249, 255, {min(248, surf_a_l + 18)})"
            elevated_bg = f"rgba(255, 255, 255, {min(245, surf_a_l + 10)})"
            well_bg = f"rgba(232, 238, 250, {max(120, surf_a_l - 22)})"
            control_bg = f"rgba(255, 255, 255, {min(240, surf_a_l + 8)})"
            control_hov_bg = "rgba(255, 255, 255, 245)"
            border_sub = f"rgba(148, 163, 194, {max(55, rim_a_l - 35)})"
            border_top = f"rgba(255, 255, 255, {spec_a_l})"
            border_ctrl = f"rgba(148, 163, 194, {min(165, rim_a_l)})"
            workspace_bg = "transparent"
            stage_bg = f"rgba(255, 255, 255, {surf_a_l})"
        else:
            sidebar_bg = f"rgba(15, 19, 32, {side_a_d})"
            surface_bg = f"rgba(22, 28, 46, {surf_a_d})"
            surface_alt_bg = f"rgba(30, 38, 60, {min(235, surf_a_d + 22)})"
            elevated_bg = f"rgba(26, 33, 54, {min(230, surf_a_d + 16)})"
            well_bg = f"rgba(10, 14, 24, {max(110, surf_a_d - 10)})"
            control_bg = f"rgba(255, 255, 255, {int(14 + 14 * gi)})"
            control_hov_bg = f"rgba(255, 255, 255, {int(24 + 18 * gi)})"
            border_sub = f"rgba(255, 255, 255, {rim_a_d})"
            border_top = f"rgba(255, 255, 255, {spec_a_d})"
            border_ctrl = f"rgba(255, 255, 255, {min(85, rim_a_d + 14)})"
            workspace_bg = "transparent"
            stage_bg = f"rgba(20, 26, 44, {surf_a_d})"

    replacements = {
        "{{FONT_FAMILY}}": f'"{tok.font_family}", "Segoe UI Variable Display", "Segoe UI Variable", "Poppins", "Segoe UI", sans-serif',
        "{{FONT_SIZE_BASE}}": f"{base_px}px",
        "{{FONT_SIZE_TITLE}}": f"{title_px}px",
        "{{FONT_SIZE_SUB}}": f"{sub_px}px",
        "{{FONT_SIZE_MICRO}}": f"{max(9, base_px - 2)}px",
        "{{BG_BASE}}": tok.bg_base,
        "{{BG_WORKSPACE}}": workspace_bg,
        "{{BG_SIDEBAR}}": sidebar_bg,
        "{{BG_SURFACE}}": surface_bg,
        "{{BG_SURFACE_ALT}}": surface_alt_bg,
        "{{BG_STAGE}}": stage_bg,
        "{{BG_ELEVATED}}": elevated_bg,
        "{{BG_WELL}}": well_bg,
        "{{BG_CONTROL}}": control_bg,
        "{{BG_CONTROL_HOVER}}": control_hov_bg,
        "{{BG_CONTROL_PRESSED}}": tok.bg_control_pressed,
        "{{BORDER_SUBTLE}}": border_sub,
        "{{BORDER_TOP}}": border_top,
        "{{BORDER_CONTROL}}": border_ctrl,
        "{{BORDER_FOCUS}}": tok.border_focus,
        "{{TEXT_PRIMARY}}": tok.text_primary,
        "{{TEXT_SECONDARY}}": tok.text_secondary,
        "{{TEXT_MUTED}}": tok.text_muted,
        "{{ACCENT_PRIMARY}}": tok.accent_primary,
        "{{ACCENT_HOVER}}": tok.accent_hover,
        "{{ACCENT_PRESSED}}": tok.accent_pressed,
        "{{ACCENT_COBALT}}": tok.accent_cobalt,
        "{{ACCENT_LAVENDER}}": tok.accent_lavender,
        "{{ACCENT_SUBTLE}}": _rgba_str(tok.accent_primary, 48 if not is_light else 30),
        "{{ACCENT_BORDER}}": _rgba_str(tok.accent_primary, 115 if not is_light else 85),
        "{{RADIUS_SM}}": f"{tok.radius_sm}px",
        "{{RADIUS_MD}}": f"{tok.radius_md}px",
        "{{RADIUS_LG}}": f"{tok.radius_lg}px",
        "{{RADIUS_STAGE}}": f"{tok.radius_lg + 4}px",
        "{{INPUT_PAD}}": f"{pad_v}px {pad_h}px",
        "{{SCROLL_W}}": f"{scroll_w}px",
        "{{SELECTION_BG}}": _rgba_str(tok.accent_primary, 105),
        "{{HANDLE_BG}}": border_ctrl,
        "{{HANDLE_HOVER}}": tok.text_muted,
        "{{MENU_BG}}": f"rgba(255, 255, 255, 238)" if is_light else f"rgba(18, 23, 38, 235)",
    }
    qss = raw
    for placeholder, val in replacements.items():
        qss = qss.replace(placeholder, val)
    return qss


class ThemeManager(QObject):
    """Central live theme coordinator applying tokens across QSS, Palette, and listeners."""

    theme_changed = Signal(object)  # ThemeTokens

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._tokens = build_tokens()
        apply_tokens_to_palette(self._tokens)

    @property
    def tokens(self) -> ThemeTokens:
        return self._tokens

    def apply_from_settings(self, settings) -> ThemeTokens:
        tokens = build_tokens(
            theme_mode=getattr(settings, "theme_mode", "dark"),
            accent_color=getattr(settings, "accent_color", "#7C6CF0"),
            ui_density=getattr(settings, "ui_density", "comfortable"),
            corner_radius=getattr(settings, "corner_radius", "balanced"),
            font_family=getattr(settings, "font_family", "auto"),
            font_size_pt=getattr(settings, "font_size_pt", 10.0),
            reduced_motion=getattr(settings, "reduced_motion", False),
            glass_style=getattr(settings, "glass_style", "liquid"),
            glass_intensity=getattr(settings, "glass_intensity", 72),
            ambient_aurora=getattr(settings, "ambient_aurora", True),
            specular_highlights=getattr(settings, "specular_highlights", True),
        )
        font_override = getattr(settings, "font_family", "auto")
        self._tokens = tokens
        apply_tokens_to_palette(tokens, font_override=font_override)
        self.theme_changed.emit(tokens)
        return tokens


def load_brand_pixmap(size: int = 36) -> QPixmap | None:
    """Load the Rorishper app mark pixmap smoothly scaled for high-DPI."""
    for name in ("app_mark.png", "logo_clean.png", "logo.png"):
        path = ICONS_DIR / name
        if path.is_file():
            pix = QPixmap(str(path))
            if not pix.isNull():
                return pix.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
    return None


def load_app_icon() -> QIcon:
    """Load multi-size QIcon from icons/app.ico or PNG fallbacks."""
    ico = ICONS_DIR / "app.ico"
    if ico.is_file():
        icon = QIcon(str(ico))
        if not icon.isNull():
            return icon
    for name in ("logo_clean.png", "app_mark.png", "logo.png"):
        p = ICONS_DIR / name
        if p.is_file():
            icon = QIcon(str(p))
            if not icon.isNull():
                return icon
    return QIcon()


_SVG_ICONS: dict[str, str] = {
    "home": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="3" width="8" height="8" rx="2"/>
          <rect x="13" y="3" width="8" height="5" rx="2"/>
          <rect x="13" y="10" width="8" height="11" rx="2"/>
          <rect x="3" y="13" width="8" height="8" rx="2"/>
        </svg>
    """,
    "mic": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>
          <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
          <line x1="12" y1="19" x2="12" y2="22"/>
        </svg>
    """,
    "history": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M3 12a9 9 0 1 0 3-6.7L3 8"/>
          <path d="M3 3v5h5"/>
          <path d="M12 7v5l3 2"/>
        </svg>
    """,
    "dictionary": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/>
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z"/>
          <line x1="8" y1="7" x2="16" y2="7"/>
          <line x1="8" y1="11" x2="14" y2="11"/>
        </svg>
    """,
    "sparkles": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z"/>
          <path d="M5 18l.8 2.2L8 21l-2.2.8L5 24l-.8-2.2L2 21l2.2-.8L5 18Z" transform="translate(0 -2) scale(0.8)"/>
          <path d="M19 3l.7 1.8L21.5 5.5l-1.8.7L19 8l-.7-1.8L16.5 5.5l1.8-.7L19 3Z"/>
        </svg>
    """,
    "widgets": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="4" width="18" height="10" rx="2.5"/>
          <rect x="6" y="16" width="12" height="5" rx="2.5"/>
          <circle cx="7.5" cy="9" r="1.2" fill="COLOR" stroke="none"/>
          <line x1="11" y1="9" x2="17" y2="9"/>
        </svg>
    """,
    "activity": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
        </svg>
    """,
    "palette": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="9"/>
          <circle cx="9.5" cy="9.5" r="1" fill="COLOR" stroke="none"/>
          <circle cx="14.5" cy="9.5" r="1" fill="COLOR" stroke="none"/>
          <circle cx="9" cy="14" r="1" fill="COLOR" stroke="none"/>
          <path d="M14.5 14.5c.8 0 1.5.7 1.5 1.5a2 2 0 0 1-4 0c0-.8.7-1.5 1.5-1.5Z"/>
        </svg>
    """,
    "settings": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <line x1="4" y1="7" x2="20" y2="7"/>
          <circle cx="9" cy="7" r="2.2" fill="BGFILL"/>
          <line x1="4" y1="17" x2="20" y2="17"/>
          <circle cx="15" cy="17" r="2.2" fill="BGFILL"/>
        </svg>
    """,
    "sliders": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <line x1="4" y1="6" x2="20" y2="6"/>
          <line x1="4" y1="12" x2="20" y2="12"/>
          <line x1="4" y1="18" x2="20" y2="18"/>
          <circle cx="8" cy="6" r="1.8" fill="BGFILL"/>
          <circle cx="16" cy="12" r="1.8" fill="BGFILL"/>
          <circle cx="10" cy="18" r="1.8" fill="BGFILL"/>
        </svg>
    """,
    "about": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="9"/>
          <line x1="12" y1="16" x2="12" y2="11.5"/>
          <circle cx="12" cy="8.2" r="0.8" fill="COLOR" stroke="none"/>
        </svg>
    """,
    "command": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M18 3a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3 3 3 0 0 0 3-3 3 3 0 0 0-3-3H6a3 3 0 0 0-3 3 3 3 0 0 0 3 3 3 3 0 0 0 3-3V6a3 3 0 0 0-3-3 3 3 0 0 0-3 3 3 3 0 0 0 3 3h12a3 3 0 0 0 3-3 3 3 0 0 0-3-3Z"/>
        </svg>
    """,
    "copy": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="9" y="9" width="11" height="11" rx="2.2"/>
          <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>
        </svg>
    """,
    "check": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="20 6 9 17 4 12"/>
        </svg>
    """,
    "reload": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 12a9 9 0 1 1-2.64-6.36"/>
          <polyline points="21 3 21 9 15 9"/>
        </svg>
    """,
    "eye": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12Z"/>
          <circle cx="12" cy="12" r="2.8"/>
        </svg>
    """,
    "keyboard": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="2" y="5" width="20" height="14" rx="2.5"/>
          <line x1="6" y1="10" x2="7.5" y2="10"/>
          <line x1="11.2" y1="10" x2="12.8" y2="10"/>
          <line x1="16.5" y1="10" x2="18" y2="10"/>
          <line x1="7" y1="14.5" x2="17" y2="14.5"/>
        </svg>
    """,
    "cpu": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="6" y="6" width="12" height="12" rx="2"/>
          <rect x="9.5" y="9.5" width="5" height="5" rx="0.8"/>
          <path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>
        </svg>
    """,
    "download": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
          <polyline points="7 10 12 15 17 10"/>
          <line x1="12" y1="15" x2="12" y2="3"/>
        </svg>
    """,
    "upload": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
          <polyline points="17 8 12 3 7 8"/>
          <line x1="12" y1="3" x2="12" y2="15"/>
        </svg>
    """,
    "external": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>
          <polyline points="15 3 21 3 21 9"/>
          <line x1="10" y1="14" x2="21" y2="3"/>
        </svg>
    """,
    "trash": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="3 6 5 6 21 6"/>
          <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
          <path d="M10 11v6M14 11v6"/>
          <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>
        </svg>
    """,
    "search": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="11" cy="11" r="7"/>
          <line x1="20" y1="20" x2="16.2" y2="16.2"/>
        </svg>
    """,
    "chevron_down": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="6 9 12 15 18 9"/>
        </svg>
    """,
    "chevron_left": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="15 18 9 12 15 6"/>
        </svg>
    """,
    "chevron_right": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="9 18 15 12 9 6"/>
        </svg>
    """,
    "shield": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>
          <polyline points="9 12 11 14 15 10"/>
        </svg>
    """,
    "sun": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="4"/>
          <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/>
        </svg>
    """,
    "moon": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z"/>
        </svg>
    """,
    "plus": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <line x1="12" y1="5" x2="12" y2="19"/>
          <line x1="5" y1="12" x2="19" y2="12"/>
        </svg>
    """,
    "edit": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 20h9"/>
          <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>
        </svg>
    """,
    "play": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <polygon points="6 4 20 12 6 20 6 4"/>
        </svg>
    """,
    "stop": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="6" y="6" width="12" height="12" rx="2"/>
        </svg>
    """,
    "lock": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="4" y="11" width="16" height="10" rx="2"/>
          <path d="M8 11V7a4 4 0 0 1 8 0v4"/>
        </svg>
    """,
    "unlock": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="4" y="11" width="16" height="10" rx="2"/>
          <path d="M8 11V7a4 4 0 0 1 7.6-1.7"/>
        </svg>
    """,
    "x": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <line x1="18" y1="6" x2="6" y2="18"/>
          <line x1="6" y1="6" x2="18" y2="18"/>
        </svg>
    """,
}


@lru_cache(maxsize=256)
def svg_pixmap(
    name: str,
    color: str = Palette.TEXT_PRIMARY,
    size: int = 18,
    dpr: float = 2.0,
    bg_fill: str | None = None,
) -> QPixmap:
    """Render an SVG vector icon crisply at the requested logical size and DPR."""
    template = _SVG_ICONS.get(name, _SVG_ICONS["about"])
    fill_col = bg_fill or Palette.BG_SIDEBAR
    svg_str = template.replace("COLOR", color).replace("BGFILL", fill_col)
    px_size = max(12, int(round(size * dpr)))
    pix = QPixmap(px_size, px_size)
    pix.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg_str.encode("utf-8")))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, px_size, px_size))
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def svg_icon(name: str, color: str = Palette.TEXT_PRIMARY, size: int = 18) -> QIcon:
    """Create a multi-resolution QIcon from an embedded SVG vector glyph."""
    icon = QIcon()
    bg_fill = Palette.BG_SIDEBAR
    for dpr in (1.0, 2.0):
        icon.addPixmap(
            svg_pixmap(name, color=color, size=size, dpr=dpr, bg_fill=bg_fill)
        )
    return icon


def state_color(state: str) -> QColor:
    return QColor(Palette.STATE_COLORS.get(state, Palette.STATE_READY))
