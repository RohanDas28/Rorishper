"""Session transcript history page (in-memory only, no unrequested persistence)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rorishper.ui.styles.theme import Palette, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import AnimatedButton


@dataclass
class TranscriptEntry:
    timestamp: str
    text: str
    language: str
    device: str
    raw_text: str = ""
    mode: str = "instant"
    app_context: str = ""


class _HistoryCard(QFrame):
    """Single transcript entry row with metadata badges and copy action."""

    copy_clicked = Signal(str)

    def __init__(self, entry: TranscriptEntry, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("HistoryItemCard")
        self.entry = entry

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 12)
        layout.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(8)
        time_lbl = QLabel(entry.timestamp)
        time_lbl.setObjectName("MutedText")
        time_lbl.setStyleSheet("font-size: 11px;")
        top.addWidget(time_lbl)

        if entry.language:
            lang_badge = QLabel(entry.language)
            lang_badge.setStyleSheet(
                f"background-color: {Palette.BG_CONTROL}; color: {Palette.ACCENT_PRIMARY}; border: 1px solid {Palette.BORDER_CONTROL}; "
                "border-radius: 5px; padding: 1px 6px; font-size: 10.5px; font-weight: 600;"
            )
            top.addWidget(lang_badge)

        dev_badge = QLabel("GPU" if entry.device == "cuda" else "CPU")
        dev_badge.setStyleSheet(
            f"background-color: {Palette.BG_SURFACE_ALT}; color: {Palette.TEXT_SECONDARY}; border: 1px solid {Palette.BORDER_SUBTLE}; "
            "border-radius: 5px; padding: 1px 6px; font-size: 10.5px; font-weight: 600;"
        )
        top.addWidget(dev_badge)

        if entry.mode and entry.mode != "instant":
            mode_lbl = "Smart AI" if entry.mode == "smart" else "Live"
            mode_badge = QLabel(mode_lbl)
            mode_badge.setStyleSheet(
                "background-color: #1A2334; color: #22C58B; border: 1px solid #26364D; "
                "border-radius: 5px; padding: 1px 6px; font-size: 10.5px; font-weight: 600;"
            )
            top.addWidget(mode_badge)

        if entry.app_context and entry.app_context != "general":
            ctx_badge = QLabel(entry.app_context.replace("_", " ").title())
            ctx_badge.setStyleSheet(
                "background-color: #161B28; color: #9AA2B8; border: 1px solid #242C42; "
                "border-radius: 5px; padding: 1px 6px; font-size: 10.5px;"
            )
            top.addWidget(ctx_badge)

        top.addStretch()

        self._copy_btn = AnimatedButton("Copy", variant="ghost", icon_name="copy")
        self._copy_btn.setFixedHeight(26)
        self._copy_btn.clicked.connect(self._on_copy)
        top.addWidget(self._copy_btn)
        layout.addLayout(top)

        text_lbl = QLabel(entry.text)
        text_lbl.setWordWrap(True)
        text_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text_lbl.setFont(ui_font(10.0))
        text_lbl.setStyleSheet(f"color: {Palette.TEXT_PRIMARY};")
        layout.addWidget(text_lbl)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._reset_copy)

    def _on_copy(self) -> None:
        self.copy_clicked.emit(self.entry.text)
        self._copy_btn.setText("Copied")
        self._copy_btn.setIcon(svg_icon("check", Palette.STATE_READY, 14))
        self._reset_timer.start(1200)

    def _reset_copy(self) -> None:
        self._copy_btn.setText("Copy")
        self._copy_btn.set_variant("ghost", icon_name="copy")


class HistoryPage(QWidget):
    """In-memory session history view with instant filtering and clipboard copy."""

    copy_text_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._entries: list[TranscriptEntry] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(14)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Session History")
        title.setObjectName("PageTitle")
        sub = QLabel("Recent transcriptions from this session (cleared automatically on exit)")
        sub.setObjectName("PageSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        self._count_pill = QLabel("0 items")
        self._count_pill.setStyleSheet(
            "background-color: #161B28; color: #8E96AD; border: 1px solid #242B40; "
            "border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: 600;"
        )
        hdr.addWidget(self._count_pill)

        self._clear_btn = AnimatedButton("Clear", variant="secondary", icon_name="trash")
        self._clear_btn.setEnabled(False)
        self._clear_btn.clicked.connect(self.clear_history)
        hdr.addWidget(self._clear_btn)
        layout.addLayout(hdr)

        self._search = QLineEdit()
        self._search.setObjectName("SearchInput")
        self._search.setPlaceholderText("Filter session transcripts…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._rebuild_list)
        layout.addWidget(self._search)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._container = QWidget()
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(9)
        self._list_layout.addStretch()

        self._scroll.setWidget(self._container)
        layout.addWidget(self._scroll, 1)

        self._empty_label = QLabel(
            "No transcriptions recorded in this session yet.\n"
            "Hold your push-to-talk shortcut anywhere to dictate."
        )
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setStyleSheet("color: #6B738B; font-size: 12.5px; padding: 36px;")
        self._rebuild_list()

    def add_entry(self, entry: TranscriptEntry) -> None:
        self._entries.insert(0, entry)
        if len(self._entries) > 100:
            self._entries.pop()
        self._clear_btn.setEnabled(True)
        self._rebuild_list()

    def clear_history(self) -> None:
        self._entries.clear()
        self._clear_btn.setEnabled(False)
        self._rebuild_list()

    def entry_count(self) -> int:
        return len(self._entries)

    def _rebuild_list(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                if w is self._empty_label:
                    w.setVisible(False)
                    w.setParent(None)
                else:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()

        query = self._search.text().strip().lower()
        filtered = [
            e for e in self._entries if not query or query in e.text.lower() or query in e.language.lower()
        ]
        total = len(self._entries)
        self._count_pill.setText(f"{total} item{'s' if total != 1 else ''}")

        if not filtered:
            self._empty_label.setText(
                "No transcripts match your filter."
                if self._entries
                else "No transcriptions recorded in this session yet.\nHold your push-to-talk shortcut anywhere to dictate."
            )
            self._empty_label.setVisible(True)
            self._list_layout.addWidget(self._empty_label)
            self._list_layout.addStretch()
            return

        self._empty_label.setVisible(False)
        for entry in filtered:
            card = _HistoryCard(entry)
            card.copy_clicked.connect(self.copy_text_requested.emit)
            self._list_layout.addWidget(card)
        self._list_layout.addStretch()
