"""Design tokens, typography resolution, and crisp SVG vector icon helpers for Rorishper."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from rorishper.constants import ICONS_DIR


class Palette:
    """Design tokens supporting both Dark Obsidian and Light (White) modes."""

    THEME_MODE = "dark"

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


_DARK_TOKENS: dict[str, str] = {
    "BG_BASE": "#0B0D12",
    "BG_SIDEBAR": "#0F1219",
    "BG_SURFACE": "#131722",
    "BG_SURFACE_ALT": "#161B28",
    "BG_WELL": "#0E1119",
    "BG_CONTROL": "#1B2030",
    "BG_CONTROL_HOVER": "#232A3E",
    "BG_CONTROL_PRESSED": "#171C2A",
    "BORDER_SUBTLE": "#1E2436",
    "BORDER_CONTROL": "#272F46",
    "BORDER_FOCUS": "#7C6CF0",
    "TEXT_PRIMARY": "#F1F3F8",
    "TEXT_SECONDARY": "#9AA2B8",
    "TEXT_MUTED": "#687087",
    "ACCENT_PRIMARY": "#7C6CF0",
    "ACCENT_HOVER": "#8D7FF5",
    "ACCENT_PRESSED": "#6959DC",
    "ACCENT_COBALT": "#6384F5",
    "ACCENT_LAVENDER": "#B48EF4",
    "ACCENT_SHADOW": "#2E2759",
    "STATE_READY": "#22C58B",
    "STATE_LISTENING": "#7C6CF0",
    "STATE_TRANSCRIBING": "#B48EF4",
    "STATE_LOADING": "#F0A842",
    "STATE_SLEEPING": "#6E778D",
    "STATE_ERROR": "#EF6461",
}

_LIGHT_TOKENS: dict[str, str] = {
    "BG_BASE": "#F5F7FB",
    "BG_SIDEBAR": "#FFFFFF",
    "BG_SURFACE": "#FFFFFF",
    "BG_SURFACE_ALT": "#F0F3FA",
    "BG_WELL": "#EEF1F8",
    "BG_CONTROL": "#ECEFF7",
    "BG_CONTROL_HOVER": "#E2E7F4",
    "BG_CONTROL_PRESSED": "#D8DFEF",
    "BORDER_SUBTLE": "#E2E6F0",
    "BORDER_CONTROL": "#CFD6E6",
    "BORDER_FOCUS": "#6355E8",
    "TEXT_PRIMARY": "#0F172A",
    "TEXT_SECONDARY": "#334155",
    "TEXT_MUTED": "#475569",
    "ACCENT_PRIMARY": "#6355E8",
    "ACCENT_HOVER": "#7567F5",
    "ACCENT_PRESSED": "#5043D1",
    "ACCENT_COBALT": "#4668E8",
    "ACCENT_LAVENDER": "#8B5CF6",
    "ACCENT_SHADOW": "#DCD9FA",
    "STATE_READY": "#129E6B",
    "STATE_LISTENING": "#6355E8",
    "STATE_TRANSCRIBING": "#8B5CF6",
    "STATE_LOADING": "#D98218",
    "STATE_SLEEPING": "#6B7280",
    "STATE_ERROR": "#DC4442",
}


def set_theme_mode(mode: str) -> str:
    """Switch active Palette tokens between 'dark' and 'light'."""
    norm = "light" if str(mode).strip().lower() == "light" else "dark"
    tokens = _LIGHT_TOKENS if norm == "light" else _DARK_TOKENS
    Palette.THEME_MODE = norm
    for k, v in tokens.items():
        setattr(Palette, k, v)
    Palette.STATE_COLORS.update({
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
    })
    return norm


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


_LIGHT_QSS_MAP: tuple[tuple[str, str], ...] = (
    ("#0B0D12", "#F5F7FB"),
    ("#0F1219", "#FFFFFF"),
    ("#11151F", "#FFFFFF"),
    ("#131722", "#FFFFFF"),
    ("#131723", "#FFFFFF"),
    ("#141926", "#F8FAFE"),
    ("#151926", "#F3F5FB"),
    ("#151A28", "#FFFFFF"),
    ("#161B28", "#FFFFFF"),
    ("#161B29", "#ECEFF7"),
    ("#171A2B", "#F2F0FE"),
    ("#181D2B", "#E6EAF4"),
    ("#1A1E2D", "#ECEAFE"),
    ("#1A1F2E", "#F8F9FD"),
    ("#1B2130", "#E6E9F2"),
    ("#1B2132", "#DCE1EE"),
    ("#1C2131", "#E2E6F0"),
    ("#1D2333", "#E2E6F0"),
    ("#1E2436", "#E2E6F0"),
    ("#21273A", "#EFF2FA"),
    ("#21283C", "#DDE2EE"),
    ("#22293D", "#D6DCEB"),
    ("#232B40", "#DCE1EE"),
    ("#272E44", "#CBD2E3"),
    ("#283048", "#CFD6E6"),
    ("#283049", "#CFD6E6"),
    ("#2B2A52", "#E8E5FD"),
    ("#2B3450", "#BCC5DB"),
    ("#2D3550", "#CFD6E6"),
    ("#363E62", "#6355E8"),
    ("#374264", "#9BA7C4"),
    ("#3B4566", "#9AA5BF"),
    ("#3D367A", "#C4BCF7"),
    ("#0D1018", "#F9FAFD"),
    ("#F0F3F8", "#0F172A"),
    ("#F1F3F8", "#0F172A"),
    ("#F3F5FA", "#0F172A"),
    ("#A99CF6", "#5B4CE0"),
    ("#9AA2B8", "#334155"),
    ("#8E96AD", "#334155"),
    ("#7D859C", "#475569"),
    ("#707992", "#475569"),
)


def load_stylesheet(theme_mode: str = "dark") -> str:
    """Load styles.qss and inject resolved font stack and theme colors."""
    qss_path = Path(__file__).resolve().parent / "styles.qss"
    try:
        raw = qss_path.read_text(encoding="utf-8")
    except OSError:
        return ""
    primary = resolve_ui_font_family()
    qss = raw.replace("{{FONT_FAMILY}}", f'"{primary}", "Segoe UI Variable", "Segoe UI", sans-serif')
    if str(theme_mode).strip().lower() == "light":
        for dark_hex, light_hex in _LIGHT_QSS_MAP:
            qss = qss.replace(dark_hex, light_hex)
    return qss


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
