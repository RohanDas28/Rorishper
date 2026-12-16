"""Modal dialog for managing Rorishper's Personal Dictionary."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rorishper.config.dictionary import (
    DICTIONARY_CATEGORIES,
    DictionaryEntry,
    DictionaryManager,
)
from rorishper.ui.styles.theme import Palette, ui_font
from rorishper.ui.widgets.animated_controls import AnimatedButton, StyledComboBox


class DictionaryDialog(QDialog):
    """Add, edit, and remove custom names, acronyms, and technical terms."""

    def __init__(self, dictionary: DictionaryManager, parent: QWidget | None = None):
        super().__init__(parent)
        self._dict = dictionary
        self.setWindowTitle("Personal Dictionary")
        self.setMinimumSize(520, 420)
        self.setStyleSheet(
            f"background-color: {Palette.BG_BASE}; color: {Palette.TEXT_PRIMARY};"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Personal Dictionary")
        title.setFont(ui_font(13.0, title.font().Weight.DemiBold))
        sub = QLabel(
            "Terms here bias Faster-Whisper and guide Smart Dictation spelling without bloating prompts."
        )
        sub.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;")
        sub.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(sub)

        # Add row
        form = QHBoxLayout()
        form.setSpacing(8)
        self._term_edit = QLineEdit()
        self._term_edit.setObjectName("SearchInput")
        self._term_edit.setPlaceholderText("Term (e.g. PySide6, Rohan, CUDA)")
        form.addWidget(self._term_edit, 2)

        self._aliases_edit = QLineEdit()
        self._aliases_edit.setObjectName("SearchInput")
        self._aliases_edit.setPlaceholderText("Mishearings (comma-separated, optional)")
        form.addWidget(self._aliases_edit, 2)

        self._cat_combo = StyledComboBox()
        for cat in DICTIONARY_CATEGORIES:
            self._cat_combo.addItem(cat.title(), userData=cat)
        form.addWidget(self._cat_combo, 1)

        add_btn = AnimatedButton("Add", variant="primary")
        add_btn.clicked.connect(self._on_add)
        form.addWidget(add_btn)
        layout.addLayout(form)

        self._list = QListWidget()
        self._list.setStyleSheet(
            f"QListWidget {{ background-color: {Palette.BG_SURFACE}; border: 1px solid {Palette.BORDER_SUBTLE}; "
            f"border-radius: 10px; padding: 6px; color: {Palette.TEXT_PRIMARY}; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}"
            f"QListWidget::item:selected {{ background-color: {Palette.BG_CONTROL_HOVER}; }}"
        )
        layout.addWidget(self._list, 1)

        footer = QHBoxLayout()
        remove_btn = AnimatedButton("Remove Selected", variant="danger")
        remove_btn.clicked.connect(self._on_remove)
        footer.addWidget(remove_btn)
        footer.addStretch()
        close_btn = AnimatedButton("Done", variant="secondary")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._refresh_list()

    def _refresh_list(self) -> None:
        self._list.clear()
        for entry in self._dict.list_entries():
            alias_txt = (
                f"  ·  aliases: {', '.join(entry.aliases)}" if entry.aliases else ""
            )
            item = QListWidgetItem(f"{entry.term}  [{entry.category}]{alias_txt}")
            item.setData(Qt.ItemDataRole.UserRole, entry.term)
            self._list.addItem(item)

    def _on_add(self) -> None:
        term = self._term_edit.text().strip()
        if not term:
            return
        aliases = [a.strip() for a in self._aliases_edit.text().split(",") if a.strip()]
        cat = str(self._cat_combo.currentData() or "custom")
        self._dict.upsert_entry(
            DictionaryEntry(term=term, aliases=aliases, category=cat)
        )
        self._term_edit.clear()
        self._aliases_edit.clear()
        self._refresh_list()

    def _on_remove(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        term = item.data(Qt.ItemDataRole.UserRole)
        if term and self._dict.remove_entry(str(term)):
            self._refresh_list()
