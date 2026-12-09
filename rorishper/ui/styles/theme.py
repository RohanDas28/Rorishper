"""Design tokens, typography resolution, and crisp SVG vector icon helpers for Rorishper."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from rorishper.constants import ICONS_DIR


class Palette:
    """Restrained dark obsidian & indigo-violet design tokens."""

    BG_BASE = "#0B0D12"
    BG_SIDEBAR = "#0F1219"
    BG_SURFACE = "#131722"
    BG_SURFACE_ALT = "#161B28"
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

    STATE_READY = "#22C58B"
    STATE_LISTENING = "#7C6CF0"
    STATE_TRANSCRIBING = "#B48EF4"
    STATE_LOADING = "#F0A842"
    STATE_SLEEPING = "#6E778D"
    STATE_ERROR = "#EF6461"

    STATE_COLORS: dict[str, str] = {
        "ready": STATE_READY,
        "listening": STATE_LISTENING,
        "transcribing": STATE_TRANSCRIBING,
        "loading": STATE_LOADING,
        "waking": STATE_LOADING,
        "sleeping": STATE_SLEEPING,
        "error": STATE_ERROR,
        "done": STATE_READY,
    }


_RESOLVED_FONT_FAMILY: str | None = None
_FONT_STACK = ("Inter", "Segoe UI Variable", "Segoe UI")


def resolve_ui_font_family() -> str:
    """Pick the best available font from Inter -> Segoe UI Variable -> Segoe UI."""
    global _RESOLVED_FONT_FAMILY
    if _RESOLVED_FONT_FAMILY is not None:
        return _RESOLVED_FONT_FAMILY
    try:
        families = set(QFontDatabase.families())
        for candidate in _FONT_STACK:
            if candidate in families:
                _RESOLVED_FONT_FAMILY = candidate
                return candidate
    except Exception:
        pass
    _RESOLVED_FONT_FAMILY = "Segoe UI"
    return _RESOLVED_FONT_FAMILY


def ui_font(
    size_pt: float = 10.0,
    weight: QFont.Weight = QFont.Weight.Normal,
    italic: bool = False,
) -> QFont:
    """Create a QFont with clean family fallback chain and anti-aliased rendering."""
    font = QFont()
    font.setFamilies(list(_FONT_STACK))
    font.setPointSizeF(size_pt)
    font.setWeight(weight)
    font.setItalic(italic)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def load_stylesheet() -> str:
    """Load styles.qss and inject resolved font stack."""
    qss_path = Path(__file__).resolve().parent / "styles.qss"
    try:
        raw = qss_path.read_text(encoding="utf-8")
    except OSError:
        return ""
    primary = resolve_ui_font_family()
    return raw.replace("{{FONT_FAMILY}}", f'"{primary}", "Segoe UI Variable", "Segoe UI", sans-serif')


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
    "settings": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <line x1="4" y1="7" x2="20" y2="7"/>
          <circle cx="9" cy="7" r="2.2" fill="#0F1219"/>
          <line x1="4" y1="17" x2="20" y2="17"/>
          <circle cx="15" cy="17" r="2.2" fill="#0F1219"/>
        </svg>
    """,
    "about": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="9"/>
          <line x1="12" y1="16" x2="12" y2="11.5"/>
          <circle cx="12" cy="8.2" r="0.8" fill="COLOR" stroke="none"/>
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
    "shield": """
        <svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>
          <polyline points="9 12 11 14 15 10"/>
        </svg>
    """,
}


@lru_cache(maxsize=128)
def svg_pixmap(name: str, color: str = Palette.TEXT_PRIMARY, size: int = 18, dpr: float = 2.0) -> QPixmap:
    """Render an SVG vector icon crisply at the requested logical size and DPR."""
    template = _SVG_ICONS.get(name, _SVG_ICONS["about"])
    svg_str = template.replace("COLOR", color)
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
    for dpr in (1.0, 2.0):
        icon.addPixmap(svg_pixmap(name, color=color, size=size, dpr=dpr))
    return icon


def state_color(state: str) -> QColor:
    return QColor(Palette.STATE_COLORS.get(state, Palette.STATE_READY))
