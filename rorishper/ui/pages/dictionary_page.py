"""Full-page Personal Dictionary manager with search, category filters, inline editing, and JSON import/export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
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

from rorishper.config.dictionary import (
    DICTIONARY_CATEGORIES,
    DictionaryEntry,
    DictionaryManager,
)
from rorishper.ui.styles.theme import Palette, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import SectionCard, make_badge_label


class DictionaryPage(QWidget):
    """Manage custom vocabulary, mishearing aliases, categories, and JSON import/export."""

    dictionary_changed = Signal()
    toast_requested = Signal(str, str, str)  # title, message, tone

    def __init__(self, dictionary: DictionaryManager, parent: QWidget | None = None):
        super().__init__(parent)
        self._dict = dictionary
        self._editing_term: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 22, 16)
        layout.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Personal Dictionary")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Custom names, acronyms, and technical terms that guide Faster-Whisper and AI refinement"
        )
        sub.setObjectName("PageSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        self._count_pill = make_badge_label("0 terms")
        hdr.addWidget(self._count_pill)

        self._import_btn = AnimatedButton(
            "Import", variant="secondary", icon_name="upload"
        )
        self._import_btn.clicked.connect(self._on_import)
        hdr.addWidget(self._import_btn)

        self._export_btn = AnimatedButton(
            "Export", variant="secondary", icon_name="download"
        )
        self._export_btn.clicked.connect(self._on_export)
        hdr.addWidget(self._export_btn)
        layout.addLayout(hdr)

        # Add / Edit Form Card
        form_card = SectionCard("Add or Edit Term")
        form_row = QHBoxLayout()
        form_row.setSpacing(8)

        self._term_edit = QLineEdit()
        self._term_edit.setObjectName("SearchInput")
        self._term_edit.setPlaceholderText("Term (e.g. PySide6, Rorishper, Kubernetes)")
        form_row.addWidget(self._term_edit, 2)

        self._aliases_edit = QLineEdit()
        self._aliases_edit.setObjectName("SearchInput")
        self._aliases_edit.setPlaceholderText(
            "Common mishearings (comma-separated, optional)"
        )
        form_row.addWidget(self._aliases_edit, 2)

        self._cat_combo = StyledComboBox()
        for cat in DICTIONARY_CATEGORIES:
            self._cat_combo.addItem(cat.title(), userData=cat)
        form_row.addWidget(self._cat_combo, 1)

        cs_lbl = QLabel("Match Case")
        cs_lbl.setObjectName("MutedText")
        cs_lbl.setStyleSheet("font-size: 11px;")
        self._case_switch = AnimatedToggleSwitch(checked=True)
        form_row.addWidget(cs_lbl)
        form_row.addWidget(self._case_switch)

        self._save_btn = AnimatedButton("Add Term", variant="primary", icon_name="plus")
        self._save_btn.clicked.connect(self._on_save_term)
        form_row.addWidget(self._save_btn)

        self._cancel_edit_btn = AnimatedButton("Cancel", variant="ghost")
        self._cancel_edit_btn.setVisible(False)
        self._cancel_edit_btn.clicked.connect(self._cancel_edit)
        form_row.addWidget(self._cancel_edit_btn)

        form_wrap = QWidget()
        form_wrap.setLayout(form_row)
        form_card.add_widget(form_wrap)
        layout.addWidget(form_card)

        # Search & Category Filter
        filt = QHBoxLayout()
        filt.setSpacing(8)
        self._search = QLineEdit()
        self._search.setObjectName("SearchInput")
        self._search.setPlaceholderText("Search dictionary terms or aliases…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self.refresh_list)
        filt.addWidget(self._search, 1)

        self._filter_cat = StyledComboBox()
        self._filter_cat.addItem("All Categories", userData="all")
        for cat in DICTIONARY_CATEGORIES:
            self._filter_cat.addItem(cat.title(), userData=cat)
        self._filter_cat.currentIndexChanged.connect(self.refresh_list)
        filt.addWidget(self._filter_cat)
        layout.addLayout(filt)

        # Entries Scroll List
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._container = QWidget()
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(7)
        self._list_layout.addStretch()
        scroll.setWidget(self._container)
        layout.addWidget(scroll, 1)

        self._empty_lbl = QLabel(
            "Your personal dictionary is empty.\n"
            "Add brand names, people's names, or technical terms to improve recognition accuracy."
        )
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setStyleSheet(
            f"color: {Palette.TEXT_MUTED}; font-size: 12.5px; padding: 36px;"
        )
        self._list_layout.insertWidget(0, self._empty_lbl)
        self.refresh_list()

    def _on_save_term(self) -> None:
        term = self._term_edit.text().strip()
        if not term:
            return
        aliases = [a.strip() for a in self._aliases_edit.text().split(",") if a.strip()]
        cat = str(self._cat_combo.currentData() or "custom")
        if self._editing_term and self._editing_term.lower() != term.lower():
            self._dict.remove_entry(self._editing_term)
        self._dict.upsert_entry(
            DictionaryEntry(
                term=term,
                aliases=aliases,
                category=cat,
                case_sensitive=self._case_switch.isChecked(),
            )
        )
        self._cancel_edit()
        self.refresh_list()
        self.dictionary_changed.emit()

    def _start_edit(self, entry: DictionaryEntry) -> None:
        self._editing_term = entry.term
        self._term_edit.setText(entry.term)
        self._aliases_edit.setText(", ".join(entry.aliases))
        idx = self._cat_combo.findData(entry.category)
        if idx >= 0:
            self._cat_combo.setCurrentIndex(idx)
        self._case_switch.sync_checked(entry.case_sensitive)
        self._save_btn.setText("Save Changes")
        self._save_btn.set_variant("primary", icon_name="check")
        self._cancel_edit_btn.setVisible(True)
        self._term_edit.setFocus()

    def _cancel_edit(self) -> None:
        self._editing_term = None
        self._term_edit.clear()
        self._aliases_edit.clear()
        self._case_switch.sync_checked(True)
        self._save_btn.setText("Add Term")
        self._save_btn.set_variant("primary", icon_name="plus")
        self._cancel_edit_btn.setVisible(False)

    def _on_remove(self, term: str) -> None:
        if self._dict.remove_entry(term):
            if self._editing_term and self._editing_term.lower() == term.lower():
                self._cancel_edit()
            self.refresh_list()
            self.dictionary_changed.emit()

    def _on_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Personal Dictionary",
            "",
            "JSON Dictionary (*.json);;All Files (*)",
        )
        if not path:
            return
        try:
            count = self._dict.import_from_file(Path(path))
            self.refresh_list()
            self.dictionary_changed.emit()
            self.toast_requested.emit(
                "Dictionary imported", f"Added or updated {count} terms.", "success"
            )
        except Exception as exc:
            self.toast_requested.emit("Import failed", str(exc), "error")

    def _on_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Personal Dictionary",
            "rorishper_dictionary.json",
            "JSON Dictionary (*.json)",
        )
        if not path:
            return
        if self._dict.export_to_file(Path(path)):
            self.toast_requested.emit("Dictionary exported", Path(path).name, "success")
        else:
            self.toast_requested.emit(
                "Export failed", "Could not write dictionary file.", "error"
            )

    def refresh_list(self) -> None:
        for i in range(self._list_layout.count() - 1, -1, -1):
            item = self._list_layout.itemAt(i)
            w = item.widget() if item else None
            if w is not None and w is not self._empty_lbl:
                self._list_layout.takeAt(i)
                w.hide()
                w.deleteLater()

        all_entries = self._dict.list_entries()
        self._count_pill.setText(
            f"{len(all_entries)} term{'s' if len(all_entries) != 1 else ''}"
        )

        q = self._search.text()
        cat = str(self._filter_cat.currentData() or "all")
        filtered = self._dict.search_entries(q, cat)

        if not filtered:
            self._empty_lbl.setText(
                "No dictionary terms match your filter."
                if all_entries
                else "Your personal dictionary is empty.\nAdd brand names, people's names, or technical terms to improve recognition accuracy."
            )
            self._empty_lbl.setStyleSheet(
                f"color: {Palette.TEXT_MUTED}; font-size: 12.5px; padding: 36px;"
            )
            self._empty_lbl.setVisible(True)
            return

        self._empty_lbl.setVisible(False)
        insert_pos = max(0, self._list_layout.count() - 1)
        for entry in filtered:
            card = QFrame()
            card.setObjectName("HistoryItemCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 12, 10)
            row.setSpacing(10)

            info = QVBoxLayout()
            info.setSpacing(3)
            top = QHBoxLayout()
            top.setSpacing(8)
            term_lbl = QLabel(entry.term)
            term_lbl.setFont(ui_font(10.0, term_lbl.font().Weight.DemiBold))
            top.addWidget(term_lbl)
            top.addWidget(
                make_badge_label(entry.category.title(), color=Palette.ACCENT_PRIMARY)
            )
            if not entry.case_sensitive:
                top.addWidget(make_badge_label("Case-insensitive"))
            top.addStretch()
            info.addLayout(top)

            if entry.aliases:
                al = QLabel("Mishearings: " + ", ".join(entry.aliases))
                al.setObjectName("MutedText")
                al.setStyleSheet("font-size: 11.5px;")
                info.addWidget(al)
            row.addLayout(info, 1)

            edit_btn = AnimatedButton("Edit", variant="ghost", icon_name="edit")
            edit_btn.setFixedHeight(27)
            edit_btn.clicked.connect(lambda _=False, e=entry: self._start_edit(e))
            row.addWidget(edit_btn)

            del_btn = AnimatedButton("", variant="ghost", icon_name="trash")
            del_btn.setFixedSize(27, 27)
            del_btn.setToolTip("Remove term")
            del_btn.clicked.connect(lambda _=False, t=entry.term: self._on_remove(t))
            row.addWidget(del_btn)
            self._list_layout.insertWidget(insert_pos, card)
            insert_pos += 1

    def refresh_theme(self) -> None:
        self._import_btn.set_variant("secondary", icon_name="upload")
        self._export_btn.set_variant("secondary", icon_name="download")
        self.refresh_list()
