"""Raycast-inspired global Command Palette with fuzzy search and full keyboard navigation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rorishper.ui.styles.theme import Palette, svg_icon, ui_font
from rorishper.ui.widgets.section_card import make_badge_label


@dataclass
class CommandItem:
    """Single executable action displayed in the Command Palette."""

    id: str
    title: str
    category: str
    icon: str
    callback: Callable[[], None]
    subtitle: str = ""
    shortcut_hint: str = ""


def fuzzy_score(query: str, text: str) -> int:
    """Return match score (> 0 if query fuzzy-matches text; 0 if no match)."""
    q = query.strip().lower()
    if not q:
        return 1
    t = text.lower()
    if q in t:
        # Exact substring match ranks highest; prefix matches rank even higher
        return 200 - t.index(q)
    pos = 0
    score = 0
    consecutive = 0
    for ch in q:
        idx = t.find(ch, pos)
        if idx < 0:
            return 0
        if idx == pos:
            consecutive += 1
            score += 6 + consecutive * 3
        else:
            consecutive = 0
            score += 2
        pos = idx + 1
    return score


class CommandPaletteDialog(QDialog):
    """Floating fuzzy-search command launcher inspired by Raycast."""

    def __init__(self, commands: list[CommandItem], parent: QWidget | None = None):
        super().__init__(parent)
        self._commands = list(commands)
        self._filtered: list[CommandItem] = list(commands)

        self.setWindowTitle("Rorishper Command Palette")
        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(540)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background-color: {Palette.BG_SURFACE}; "
            f"border: 1px solid {Palette.BORDER_CONTROL}; border-radius: {Palette.RADIUS_LG}px; }}"
        )
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(12, 12, 12, 10)
        c_lay.setSpacing(8)

        # Search Bar Row
        s_row = QHBoxLayout()
        s_row.setSpacing(9)
        s_ic = QLabel()
        s_ic.setPixmap(svg_icon("search", Palette.ACCENT_PRIMARY, 16).pixmap(16, 16))
        s_ic.setStyleSheet("border: none; background: transparent;")
        s_row.addWidget(s_ic)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Type a command or search settings…")
        self._search.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {Palette.TEXT_PRIMARY}; "
            f"font-size: 13.5px; padding: 4px 2px; }}"
        )
        self._search.textChanged.connect(self._apply_filter)
        self._search.installEventFilter(self)
        s_row.addWidget(self._search, 1)

        esc_badge = make_badge_label("Esc")
        s_row.addWidget(esc_badge)
        c_lay.addLayout(s_row)

        line = QFrame()
        line.setObjectName("Hairline")
        c_lay.addWidget(line)

        self._list = QListWidget()
        self._list.setMinimumHeight(250)
        self._list.setMaximumHeight(340)
        self._list.setStyleSheet(
            f"QListWidget {{ background: transparent; border: none; outline: none; }}"
            f"QListWidget::item {{ padding: 7px 10px; border-radius: {Palette.RADIUS_SM}px; color: {Palette.TEXT_PRIMARY}; }}"
            f"QListWidget::item:selected {{ background-color: {Palette.ACCENT_SUBTLE}; color: {Palette.TEXT_PRIMARY}; }}"
        )
        self._list.itemActivated.connect(self._execute_item)
        c_lay.addWidget(self._list)

        footer = QHBoxLayout()
        hint = QLabel("↑↓ Navigate   ·   Enter Run   ·   Esc Close")
        hint.setStyleSheet(
            f"color: {Palette.TEXT_MUTED}; font-size: 11px; border: none; background: transparent;"
        )
        footer.addWidget(hint)
        footer.addStretch()
        c_lay.addLayout(footer)

        outer.addWidget(card)
        self._apply_filter("")
        self._center_on_screen()

    def _center_on_screen(self) -> None:
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            geo = parent.frameGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.top() + max(40, geo.height() // 5)
            self.move(x, y)
            return
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            avail = scr.availableGeometry()
            self.move(
                avail.center().x() - self.width() // 2,
                avail.top() + avail.height() // 4,
            )

    def _apply_filter(self, query: str) -> None:
        scored: list[tuple[int, CommandItem]] = []
        for cmd in self._commands:
            hay = f"{cmd.title} {cmd.category} {cmd.subtitle}"
            sc = fuzzy_score(query, hay)
            if sc > 0:
                scored.append((sc, cmd))
        if query.strip():
            scored.sort(key=lambda item: item[0], reverse=True)

        self._filtered = [cmd for _, cmd in scored]
        self._list.clear()
        for cmd in self._filtered:
            txt = f"{cmd.title}   ·   {cmd.category}"
            if cmd.shortcut_hint:
                txt += f"   [{cmd.shortcut_hint}]"
            item = QListWidgetItem(svg_icon(cmd.icon, Palette.ACCENT_PRIMARY, 15), txt)
            item.setFont(ui_font(9.8))
            self._list.addItem(item)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _execute_item(self, _item: QListWidgetItem | None = None) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._filtered):
            cmd = self._filtered[row]
            self.accept()
            cmd.callback()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                cur = self._list.currentRow()
                if cur < self._list.count() - 1:
                    self._list.setCurrentRow(cur + 1)
                return True
            if key == Qt.Key.Key_Up:
                cur = self._list.currentRow()
                if cur > 0:
                    self._list.setCurrentRow(cur - 1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._execute_item()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._search.setFocus()
