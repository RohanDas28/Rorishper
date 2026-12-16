"""Reusable section containers, metric tiles, and scroll wrappers for Rorishper pages."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rorishper.ui.styles.theme import Palette, svg_icon, ui_font


class SectionCard(QFrame):
    """Categorized settings/content container with header micro-label and hairline dividers."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SettingsSection")
        pad_v = 12 if Palette.DENSITY == "compact" else 15
        pad_h = 15 if Palette.DENSITY == "compact" else 18
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        self._layout.setSpacing(10 if Palette.DENSITY == "compact" else 12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        t_lbl = QLabel(title.upper())
        t_lbl.setObjectName("SectionMicroLabel")
        hdr.addWidget(t_lbl)
        if subtitle:
            self._sub_lbl = QLabel(subtitle)
            self._sub_lbl.setObjectName("MutedText")
            self._sub_lbl.setStyleSheet("font-size: 11.5px;")
            self._sub_lbl.setWordWrap(True)
            hdr.addWidget(self._sub_lbl)
        else:
            self._sub_lbl = None
        self._layout.addLayout(hdr)

    def add_row(
        self,
        title: str,
        description: str,
        control: QWidget,
        add_divider: bool = True,
    ) -> QHBoxLayout:
        if add_divider:
            line = QFrame()
            line.setObjectName("Hairline")
            self._layout.addWidget(line)

        row = QHBoxLayout()
        row.setSpacing(16)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        t_lbl = QLabel(title)
        t_lbl.setFont(ui_font(9.8, t_lbl.font().Weight.Medium))
        text_col.addWidget(t_lbl)

        if description:
            d_lbl = QLabel(description)
            d_lbl.setObjectName("MutedText")
            d_lbl.setStyleSheet("font-size: 11.5px;")
            d_lbl.setWordWrap(True)
            text_col.addWidget(d_lbl)

        row.addLayout(text_col, 1)
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._layout.addLayout(row)
        return row

    def add_widget(self, widget: QWidget, add_divider: bool = False) -> None:
        if add_divider:
            line = QFrame()
            line.setObjectName("Hairline")
            self._layout.addWidget(line)
        self._layout.addWidget(widget)


class _ClickableHeader(QWidget):
    """Clickable header container whose sizeHint properly wraps child layouts."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.pos()
        ):
            self.clicked.emit()


class CollapsibleSection(QFrame):
    """Collapsible settings card for advanced/power-user options (collapsed by default)."""

    def __init__(
        self,
        title: str = "Advanced",
        subtitle: str = "",
        expanded: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("SettingsSection")
        self._expanded = bool(expanded)

        pad_v = 12 if Palette.DENSITY == "compact" else 14
        pad_h = 15 if Palette.DENSITY == "compact" else 18
        outer = QVBoxLayout(self)
        outer.setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        outer.setSpacing(0)

        self._hdr_btn = _ClickableHeader(self)
        self._hdr_btn.clicked.connect(self.toggle)

        hdr_lay = QHBoxLayout(self._hdr_btn)
        hdr_lay.setContentsMargins(0, 0, 0, 0)
        hdr_lay.setSpacing(10)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        t_lbl = QLabel(title.upper())
        t_lbl.setObjectName("SectionMicroLabel")
        text_col.addWidget(t_lbl)
        if subtitle:
            s_lbl = QLabel(subtitle)
            s_lbl.setObjectName("MutedText")
            s_lbl.setStyleSheet("font-size: 11.5px;")
            s_lbl.setWordWrap(True)
            text_col.addWidget(s_lbl)
        hdr_lay.addLayout(text_col, 1)

        self._chevron_lbl = QLabel()
        self._chevron_lbl.setFixedSize(18, 18)
        self._chevron_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr_lay.addWidget(self._chevron_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(self._hdr_btn)

        self._body = QWidget()
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(
            0, 10 if Palette.DENSITY == "compact" else 12, 0, 0
        )
        self._body_lay.setSpacing(10 if Palette.DENSITY == "compact" else 12)
        self._body.setVisible(self._expanded)
        outer.addWidget(self._body)
        self._sync_chevron()

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self._body.setVisible(self._expanded)
        self._sync_chevron()

    def _sync_chevron(self) -> None:
        icon_name = "chevron_down" if self._expanded else "chevron_right"
        self._chevron_lbl.setPixmap(
            svg_icon(icon_name, color=Palette.TEXT_SECONDARY, size=14).pixmap(14, 14)
        )

    def add_row(
        self, title: str, description: str, control: QWidget, add_divider: bool = True
    ) -> QHBoxLayout:
        if add_divider:
            line = QFrame()
            line.setObjectName("Hairline")
            self._body_lay.addWidget(line)

        row = QHBoxLayout()
        row.setSpacing(16)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        t_lbl = QLabel(title)
        t_lbl.setFont(ui_font(9.8, t_lbl.font().Weight.Medium))
        text_col.addWidget(t_lbl)

        if description:
            d_lbl = QLabel(description)
            d_lbl.setObjectName("MutedText")
            d_lbl.setStyleSheet("font-size: 11.5px;")
            d_lbl.setWordWrap(True)
            text_col.addWidget(d_lbl)

        row.addLayout(text_col, 1)
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._body_lay.addLayout(row)
        return row

    def add_widget(self, widget: QWidget, add_divider: bool = False) -> None:
        if add_divider:
            line = QFrame()
            line.setObjectName("Hairline")
            self._body_lay.addWidget(line)
        self._body_lay.addWidget(widget)

    def refresh_theme(self) -> None:
        self._sync_chevron()


class MetricTile(QFrame):
    """Compact high-density readout tile for telemetry or daily statistics."""

    def __init__(
        self,
        label: str,
        value: str = "—",
        hint: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("InfoRowSurface")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(15, 12, 15, 12)
        lay.setSpacing(4)

        self._label = QLabel(label.upper())
        self._label.setObjectName("SectionMicroLabel")
        lay.addWidget(self._label)

        self._value = QLabel(value)
        self._value.setFont(ui_font(14.0, self._value.font().Weight.DemiBold))
        lay.addWidget(self._value)

        self._hint = QLabel(hint)
        self._hint.setObjectName("MutedText")
        self._hint.setStyleSheet("font-size: 11px;")
        self._hint.setVisible(bool(hint))
        lay.addWidget(self._hint)

    def set_value(
        self, value: str, hint: str | None = None, accent_color: str | None = None
    ) -> None:
        self._value.setText(value)
        if accent_color:
            self._value.setStyleSheet(f"color: {accent_color};")
        else:
            self._value.setStyleSheet("")
        if hint is not None:
            self._hint.setText(hint)
            self._hint.setVisible(bool(hint))


def make_badge_label(
    text: str,
    color: str | None = None,
    bg: str | None = None,
    border: str | None = None,
) -> QLabel:
    lbl = QLabel(text)
    fg = color or Palette.TEXT_SECONDARY
    bg_c = bg or Palette.BG_CONTROL
    bd_c = border or Palette.BORDER_CONTROL
    lbl.setStyleSheet(
        f"background-color: {bg_c}; color: {fg}; border: 1px solid {bd_c}; "
        "border-radius: 5px; padding: 1px 7px; font-size: 10.5px; font-weight: 600;"
    )
    return lbl


def wrap_scroll_page(
    sections: list[QWidget], margins: tuple[int, int, int, int] = (0, 4, 14, 14)
) -> QScrollArea:
    """Wrap sections inside a clean vertical scroll area with consistent spacing."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    body = QWidget()
    body_layout = QVBoxLayout(body)
    body_layout.setContentsMargins(*margins)
    body_layout.setSpacing(12 if Palette.DENSITY == "compact" else 14)
    for sec in sections:
        body_layout.addWidget(sec)
    body_layout.addStretch()
    scroll.setWidget(body)
    return scroll
