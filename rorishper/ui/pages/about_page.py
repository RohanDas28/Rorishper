"""About & Diagnostics page: identity, runtime diagnostics, privacy highlights, and Setup Wizard trigger."""

from __future__ import annotations

import os
import platform
import webbrowser

from PySide6.QtCore import Qt, Signal, qVersion
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rorishper import __version__
from rorishper.constants import (
    APP_DATA_DIR,
    APP_NAME,
    APP_TAGLINE,
    AUTHOR_NAME,
    AUTHOR_URL,
    CONFIG_PATH,
)
from rorishper.ui.styles.theme import Palette, load_brand_pixmap, ui_font
from rorishper.ui.widgets.animated_controls import AnimatedButton


class AboutPage(QWidget):
    """Information, runtime environment diagnostics, and onboarding re-launch page."""

    rerun_setup_requested = Signal()

    def __init__(
        self,
        version_info: dict,
        cache_root: str,
        cuda_available: bool,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 16, 16)
        outer.setSpacing(14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 12)
        layout.setSpacing(14)

        # Brand Header Card
        hero = QFrame()
        hero.setObjectName("SettingsSection")
        h_layout = QHBoxLayout(hero)
        h_layout.setContentsMargins(20, 18, 20, 18)
        h_layout.setSpacing(16)

        logo = QLabel()
        pix = load_brand_pixmap(58)
        if pix is not None:
            logo.setPixmap(pix)
        logo.setFixedSize(58, 58)
        h_layout.addWidget(logo)

        info_col = QVBoxLayout()
        info_col.setSpacing(3)
        ver = version_info.get("version", __version__)
        commit = str(version_info.get("commit", ""))[:7]
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = QLabel(APP_NAME)
        title.setFont(ui_font(15.5, title.font().Weight.DemiBold))
        title_row.addWidget(title)

        ver_badge = QLabel(f"v{ver}")
        ver_badge.setObjectName("VersionPill")
        title_row.addWidget(ver_badge)
        title_row.addStretch()
        info_col.addLayout(title_row)

        sub = QLabel(APP_TAGLINE)
        sub.setObjectName("MutedText")
        sub.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 12.5px;")
        info_col.addWidget(sub)

        meta = QLabel(
            f"Release {version_info.get('release_date', '2026-12-15')}"
            + (f" · Commit {commit}" if commit else "")
            + f" · Created by {AUTHOR_NAME}"
        )
        meta.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;")
        info_col.addWidget(meta)
        h_layout.addLayout(info_col, 1)

        btn_col = QVBoxLayout()
        btn_col.setSpacing(6)
        self._wizard_btn = AnimatedButton(
            "Run Setup Wizard", variant="primary", icon_name="sparkles"
        )
        self._wizard_btn.clicked.connect(self.rerun_setup_requested.emit)
        btn_col.addWidget(self._wizard_btn)

        self._site_btn = AnimatedButton(
            "rohandas.is-a.dev", variant="secondary", icon_name="external"
        )
        self._site_btn.clicked.connect(lambda: webbrowser.open(AUTHOR_URL))
        btn_col.addWidget(self._site_btn)
        h_layout.addLayout(btn_col)
        layout.addWidget(hero)

        # Runtime & Hardware Diagnostics
        diag = QFrame()
        diag.setObjectName("SettingsSection")
        d_layout = QVBoxLayout(diag)
        d_layout.setContentsMargins(18, 15, 18, 15)
        d_layout.setSpacing(10)

        d_hdr_row = QHBoxLayout()
        d_hdr = QLabel("RUNTIME ENVIRONMENT")
        d_hdr.setObjectName("SectionMicroLabel")
        d_hdr_row.addWidget(d_hdr)
        d_hdr_row.addStretch()

        self._open_data_btn = AnimatedButton(
            "Open AppData", variant="ghost", icon_name="external"
        )
        self._open_data_btn.setFixedHeight(26)
        self._open_data_btn.clicked.connect(self._open_appdata_dir)
        d_hdr_row.addWidget(self._open_data_btn)
        d_layout.addLayout(d_hdr_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)

        from PySide6 import __version__ as pyside_ver

        rows = [
            ("Framework", f"PySide6 {pyside_ver} (Qt {qVersion()})"),
            ("Python", f"{platform.python_version()} ({platform.machine()})"),
            (
                "Compute Hardware",
                "NVIDIA CUDA detected (FP16)" if cuda_available else "CPU mode (INT8)",
            ),
            ("AI Runtime", "Built-in llama.cpp (no Ollama required)"),
            ("Settings File", str(CONFIG_PATH)),
            ("AppData Directory", str(APP_DATA_DIR)),
            ("Model Cache", cache_root),
        ]
        self._runtime_device_lbl: QLabel | None = None
        self._value_labels: list[QLabel] = []
        for r_idx, (k, v) in enumerate(rows):
            k_lbl = QLabel(k)
            k_lbl.setObjectName("MutedText")
            k_lbl.setStyleSheet("font-size: 12px;")
            v_lbl = QLabel(v)
            v_lbl.setStyleSheet(f"color: {Palette.TEXT_PRIMARY}; font-size: 12px;")
            v_lbl.setWordWrap(True)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k_lbl, r_idx, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(v_lbl, r_idx, 1)
            self._value_labels.append(v_lbl)
            if k == "Compute Hardware":
                self._runtime_device_lbl = v_lbl

        d_layout.addLayout(grid)
        layout.addWidget(diag)

        # Architecture & Privacy Highlights
        arch = QFrame()
        arch.setObjectName("SettingsSection")
        a_layout = QVBoxLayout(arch)
        a_layout.setContentsMargins(18, 15, 18, 15)
        a_layout.setSpacing(10)

        a_hdr = QLabel("ARCHITECTURE & PRIVACY")
        a_hdr.setObjectName("SectionMicroLabel")
        a_layout.addWidget(a_hdr)

        highlights = [
            (
                "100% Local Speech Processing",
                "Audio capture and Faster-Whisper inference never leave your Windows PC.",
            ),
            (
                "Hardware Hotkey Polling",
                "Uses Win32 GetAsyncKeyState polling with configurable hold-delay and toggle support.",
            ),
            (
                "Focus-Safe Insertion & Overlay",
                "Win32 SendInput + UIPI elevation check preserves clipboard contents; WS_EX_NOACTIVATE keeps your editor focused.",
            ),
        ]
        for title_txt, desc_txt in highlights:
            item_col = QVBoxLayout()
            item_col.setSpacing(2)
            t = QLabel(title_txt)
            t.setFont(ui_font(9.6, t.font().Weight.Medium))
            d = QLabel(desc_txt)
            d.setObjectName("MutedText")
            d.setStyleSheet("font-size: 11.5px;")
            d.setWordWrap(True)
            item_col.addWidget(t)
            item_col.addWidget(d)
            a_layout.addLayout(item_col)

        layout.addWidget(arch)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    @staticmethod
    def _open_appdata_dir() -> None:
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(APP_DATA_DIR))

    def update_compute_status(self, device: str | None, cuda_available: bool) -> None:
        if self._runtime_device_lbl is None:
            return
        if device == "cuda":
            self._runtime_device_lbl.setText("NVIDIA CUDA active (float16)")
        elif device == "cpu":
            self._runtime_device_lbl.setText(
                "CPU active (int8)"
                + (" · CUDA hardware detected" if cuda_available else "")
            )
        else:
            self._runtime_device_lbl.setText(
                "NVIDIA CUDA available (FP16)" if cuda_available else "CPU mode (INT8)"
            )

    def refresh_theme(self) -> None:
        self._wizard_btn.set_variant("primary", icon_name="sparkles")
        self._site_btn.set_variant("secondary", icon_name="external")
        self._open_data_btn.set_variant("ghost", icon_name="external")
        for lbl in self._value_labels:
            lbl.setStyleSheet(f"color: {Palette.TEXT_PRIMARY}; font-size: 12px;")
