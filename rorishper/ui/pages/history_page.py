"""Dictation History page with search, date/mode filters, stats, delete, re-refine, export, and retention."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rorishper.constants import HISTORY_RETENTION_OPTIONS
from rorishper.services.history_store import HistoryRecord
from rorishper.ui.styles.theme import Palette, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    ConfirmDialog,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import make_badge_label

# Backward-compatible dataclass alias for existing imports
TranscriptEntry = HistoryRecord


class _HistoryCard(QFrame):
    """Rich transcript card with metadata badges, raw/refined diff toggle, copy, re-refine, and delete."""

    copy_clicked = Signal(str)
    rerefine_clicked = Signal(str)  # entry_id
    delete_clicked = Signal(str)  # entry_id

    def __init__(self, entry: HistoryRecord, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("HistoryItemCard")
        self.entry = entry
        self._showing_raw = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 12)
        layout.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(7)

        date_part = entry.created_at[:10] if len(entry.created_at) >= 10 else ""
        ts_lbl = QLabel(f"{date_part}  {entry.timestamp}".strip())
        ts_lbl.setObjectName("MutedText")
        ts_lbl.setStyleSheet("font-size: 11px;")
        top.addWidget(ts_lbl)

        wc = entry.word_count or len(entry.text.split())
        top.addWidget(make_badge_label(f"{wc}w"))

        if entry.duration_sec > 0:
            top.addWidget(make_badge_label(f"{entry.duration_sec:.1f}s"))

        if entry.language:
            top.addWidget(
                make_badge_label(entry.language, color=Palette.ACCENT_PRIMARY)
            )

        top.addWidget(make_badge_label("GPU" if entry.device == "cuda" else "CPU"))

        if entry.was_refined or entry.mode == "smart":
            top.addWidget(
                make_badge_label(
                    "Smart AI" if entry.was_refined else "Smart",
                    color=Palette.STATE_READY,
                    bg=Palette.BG_SURFACE_ALT,
                )
            )

        if entry.app_context and entry.app_context != "general":
            top.addWidget(make_badge_label(entry.app_context.replace("_", " ").title()))

        top.addStretch()

        if entry.raw_text and entry.raw_text != entry.text:
            self._raw_btn = AnimatedButton("Raw", variant="ghost")
            self._raw_btn.setFixedHeight(25)
            self._raw_btn.setToolTip("Toggle between AI-refined and raw Whisper text")
            self._raw_btn.clicked.connect(self._toggle_raw)
            top.addWidget(self._raw_btn)

        self._rerefine_btn = AnimatedButton(
            "Re-refine", variant="ghost", icon_name="sparkles"
        )
        self._rerefine_btn.setFixedHeight(25)
        self._rerefine_btn.setToolTip("Run AI refinement on this transcript")
        self._rerefine_btn.clicked.connect(
            lambda: self.rerefine_clicked.emit(self.entry.id)
        )
        top.addWidget(self._rerefine_btn)

        self._copy_btn = AnimatedButton("Copy", variant="ghost", icon_name="copy")
        self._copy_btn.setFixedHeight(25)
        self._copy_btn.clicked.connect(self._on_copy)
        top.addWidget(self._copy_btn)

        del_btn = AnimatedButton("", variant="ghost", icon_name="trash")
        del_btn.setFixedSize(25, 25)
        del_btn.setToolTip("Delete this entry")
        del_btn.clicked.connect(lambda: self.delete_clicked.emit(self.entry.id))
        top.addWidget(del_btn)
        layout.addLayout(top)

        self._text_lbl = QLabel(entry.text)
        self._text_lbl.setWordWrap(True)
        self._text_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._text_lbl.setFont(ui_font(10.0))
        self._text_lbl.setStyleSheet(f"color: {Palette.TEXT_PRIMARY};")
        layout.addWidget(self._text_lbl)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._reset_copy)

    def _toggle_raw(self) -> None:
        self._showing_raw = not self._showing_raw
        if self._showing_raw and self.entry.raw_text:
            self._text_lbl.setText(self.entry.raw_text)
            self._raw_btn.setText("Refined")
        else:
            self._text_lbl.setText(self.entry.text)
            self._raw_btn.setText("Raw")

    def _on_copy(self) -> None:
        txt = (
            self.entry.raw_text
            if (self._showing_raw and self.entry.raw_text)
            else self.entry.text
        )
        self.copy_clicked.emit(txt)
        self._copy_btn.setText("Copied")
        self._copy_btn.setIcon(svg_icon("check", Palette.STATE_READY, 14))
        self._reset_timer.start(1200)

    def _reset_copy(self) -> None:
        self._copy_btn.setText("Copy")
        self._copy_btn.set_variant("ghost", icon_name="copy")


class HistoryPage(QWidget):
    """Local dictation history with search, filters, retention policy, re-refine, export, and delete."""

    copy_text_requested = Signal(str)
    delete_entry_requested = Signal(str)
    clear_history_requested = Signal()
    rerefine_entry_requested = Signal(str)
    retention_changed = Signal(str)
    export_requested = Signal(str, Path)  # fmt, dest_path

    def __init__(self, retention: str = "session", parent: QWidget | None = None):
        super().__init__(parent)
        self._entries: list[HistoryRecord] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 22, 16)
        layout.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Dictation History")
        title.setObjectName("PageTitle")
        self._sub_lbl = QLabel(
            "Local-only transcript log respecting your privacy retention policy"
        )
        self._sub_lbl.setObjectName("PageSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(self._sub_lbl)
        hdr.addLayout(title_col, 1)

        self._count_pill = make_badge_label("0 items · 0 words")
        hdr.addWidget(self._count_pill)

        self._retention_combo = StyledComboBox()
        self._retention_combo.setMinimumWidth(185)
        for code, label in HISTORY_RETENTION_OPTIONS:
            self._retention_combo.addItem(label, userData=code)
        self.set_retention(retention)
        self._retention_combo.currentIndexChanged.connect(
            lambda: self.retention_changed.emit(
                str(self._retention_combo.currentData())
            )
        )
        hdr.addWidget(self._retention_combo)

        self._export_btn = AnimatedButton(
            "Export", variant="secondary", icon_name="export"
        )
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_clicked)
        hdr.addWidget(self._export_btn)

        self._clear_btn = AnimatedButton(
            "Clear", variant="secondary", icon_name="trash"
        )
        self._clear_btn.setEnabled(False)
        self._clear_btn.clicked.connect(self._on_clear_clicked)
        hdr.addWidget(self._clear_btn)
        layout.addLayout(hdr)

        # Search & Filter Toolbar
        filt = QHBoxLayout()
        filt.setSpacing(8)
        self._search = QLineEdit()
        self._search.setObjectName("SearchInput")
        self._search.setPlaceholderText("Search transcripts, apps, or languages…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._rebuild_list)
        filt.addWidget(self._search, 1)

        self._date_combo = StyledComboBox()
        for code, label in (
            ("all", "All Dates"),
            ("today", "Today"),
            ("7d", "Last 7 Days"),
            ("30d", "Last 30 Days"),
        ):
            self._date_combo.addItem(label, userData=code)
        self._date_combo.currentIndexChanged.connect(self._rebuild_list)
        filt.addWidget(self._date_combo)

        self._mode_combo = StyledComboBox()
        for code, label in (
            ("all", "All Modes"),
            ("smart", "Smart AI"),
            ("instant", "Instant"),
        ):
            self._mode_combo.addItem(label, userData=code)
        self._mode_combo.currentIndexChanged.connect(self._rebuild_list)
        filt.addWidget(self._mode_combo)
        layout.addLayout(filt)

        # Scroll List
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
            "No transcriptions recorded yet.\n"
            "Hold your shortcut anywhere on Windows to capture and transcribe speech locally."
        )
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setStyleSheet(
            f"color: {Palette.TEXT_MUTED}; font-size: 12.5px; padding: 40px;"
        )
        self._list_layout.insertWidget(0, self._empty_label)
        self._rebuild_list()

    def set_retention(self, retention: str) -> None:
        idx = self._retention_combo.findData(retention)
        if idx >= 0:
            self._retention_combo.blockSignals(True)
            self._retention_combo.setCurrentIndex(idx)
            self._retention_combo.blockSignals(False)

    def set_entries(self, entries: list[HistoryRecord]) -> None:
        self._entries = list(entries)
        has_any = bool(self._entries)
        self._clear_btn.setEnabled(has_any)
        self._export_btn.setEnabled(has_any)
        self._rebuild_list()

    def add_entry(self, entry: HistoryRecord) -> None:
        self._entries.insert(0, entry)
        if len(self._entries) > 500:
            self._entries.pop()
        self._clear_btn.setEnabled(True)
        self._export_btn.setEnabled(True)
        self._rebuild_list()

    def clear_history(self) -> None:
        self._entries.clear()
        self._clear_btn.setEnabled(False)
        self._export_btn.setEnabled(False)
        self._rebuild_list()
        self.clear_history_requested.emit()

    def entry_count(self) -> int:
        return len(self._entries)

    def _on_clear_clicked(self) -> None:
        dlg = ConfirmDialog(
            "Clear Dictation History",
            "Remove all saved dictation entries from this list?",
            confirm_text="Clear All",
            cancel_text="Cancel",
            danger=True,
            parent=self,
        )
        if dlg.exec() == ConfirmDialog.DialogCode.Accepted:
            self.clear_history()

    def _on_export_clicked(self) -> None:
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Dictation History",
            "rorishper_history.md",
            "Markdown (*.md);;Plain Text (*.txt);;JSON (*.json)",
        )
        if not path:
            return
        p = Path(path)
        ext = p.suffix.lower().lstrip(".")
        if ext not in ("md", "txt", "json"):
            ext = (
                "json"
                if "JSON" in selected_filter
                else ("txt" if "Text" in selected_filter else "md")
            )
        self.export_requested.emit(ext, p)

    def _matches_date(self, entry: HistoryRecord, date_filter: str) -> bool:
        if date_filter == "all":
            return True
        try:
            dt = datetime.fromisoformat(entry.created_at)
        except Exception:
            return True
        now = datetime.now()
        if date_filter == "today":
            return dt.date() == now.date()
        days = 7 if date_filter == "7d" else 30
        return dt >= (now - timedelta(days=days))

    def _rebuild_list(self) -> None:
        for i in range(self._list_layout.count() - 1, -1, -1):
            item = self._list_layout.itemAt(i)
            w = item.widget() if item else None
            if w is not None and w is not self._empty_label:
                self._list_layout.takeAt(i)
                w.hide()
                w.deleteLater()

        query = self._search.text().strip().lower()
        date_f = str(self._date_combo.currentData() or "all")
        mode_f = str(self._mode_combo.currentData() or "all")

        filtered = []
        for e in self._entries:
            if not self._matches_date(e, date_f):
                continue
            if mode_f != "all" and e.mode != mode_f:
                continue
            if query:
                hay = f"{e.text} {e.raw_text} {e.language} {e.app_context}".lower()
                if query not in hay:
                    continue
            filtered.append(e)

        total = len(self._entries)
        total_words = sum((e.word_count or len(e.text.split())) for e in self._entries)
        self._count_pill.setText(
            f"{total} item{'s' if total != 1 else ''} · {total_words:,} words"
        )

        if not filtered:
            self._empty_label.setText(
                "No transcripts match your current search or filter."
                if self._entries
                else "No transcriptions recorded yet.\nHold your shortcut anywhere on Windows to capture and transcribe speech locally."
            )
            self._empty_label.setStyleSheet(
                f"color: {Palette.TEXT_MUTED}; font-size: 12.5px; padding: 40px;"
            )
            self._empty_label.setVisible(True)
            return

        self._empty_label.setVisible(False)
        insert_pos = max(0, self._list_layout.count() - 1)  # before trailing stretch
        for entry in filtered:
            card = _HistoryCard(entry)
            card.copy_clicked.connect(self.copy_text_requested.emit)
            card.rerefine_clicked.connect(self.rerefine_entry_requested.emit)
            card.delete_clicked.connect(self.delete_entry_requested.emit)
            self._list_layout.insertWidget(insert_pos, card)
            insert_pos += 1

    def refresh_theme(self) -> None:
        self._export_btn.set_variant("secondary", icon_name="export")
        self._clear_btn.set_variant("secondary", icon_name="trash")
        self._rebuild_list()
