"""Appearance & Customization page: theme, accent palettes, density, corner radius, typography, and motion."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QColorDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from rorishper.constants import (
    ACCENT_PRESETS,
    ANIMATION_STYLES,
    GLASS_STYLES,
    SIDEBAR_MODES,
    THEME_MODES,
    UI_DENSITIES,
)
from rorishper.ui.styles.theme import Palette
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import SectionCard, wrap_scroll_page


class _AccentSwatchButton(AnimatedButton):
    """Compact color swatch button for choosing preset or custom accent colors."""

    def __init__(self, label: str, hex_col: str, parent: QWidget | None = None):
        super().__init__(label, variant="secondary", parent=parent)
        self.hex_col = hex_col.upper()
        self.setFixedHeight(30)
        self.set_active(False)

    def set_active(self, active: bool) -> None:
        bd = self.hex_col if active else Palette.BORDER_CONTROL
        w = "2px" if active else "1px"
        self.setStyleSheet(
            f"border: {w} solid {bd}; border-radius: {Palette.RADIUS_SM}px; padding: 2px 10px;"
        )


class AppearancePage(QWidget):
    """Comprehensive interface personalization page."""

    theme_mode_changed = Signal(str)
    accent_color_changed = Signal(str)
    glass_style_changed = Signal(str)
    glass_intensity_changed = Signal(int)
    ambient_aurora_toggled = Signal(bool)
    specular_highlights_toggled = Signal(bool)
    ui_density_changed = Signal(str)
    corner_radius_changed = Signal(str)
    font_size_changed = Signal(float)
    font_family_changed = Signal(str)
    sidebar_mode_changed = Signal(str)
    reduced_motion_toggled = Signal(bool)
    animation_style_changed = Signal(str)
    command_palette_global_toggled = Signal(bool)
    command_palette_capture_requested = Signal()

    def __init__(self, settings_dict: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._swatch_btns: list[_AccentSwatchButton] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 12, 16)
        outer.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        title = QLabel("Appearance & Personalization")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Customize theme, accent palette, layout density, typography, corner radius, and motion"
        )
        sub.setObjectName("PageSubtitle")
        hdr.addWidget(title)
        hdr.addWidget(sub)
        outer.addLayout(hdr)

        # 1. Theme & Accent
        sec_theme = SectionCard(
            "Theme & Accent Color",
            "Applies live across the workspace, dialogs, menus, tray icon, and floating widgets",
        )
        self.theme_mode_selector = SegmentedStyleSelector(
            list(THEME_MODES),
            selected_value=str(settings_dict.get("theme_mode", "dark")),
        )
        self.theme_mode_selector.selection_changed.connect(self.theme_mode_changed.emit)
        sec_theme.add_row(
            "Color Theme",
            "Choose Dark, Light, or follow your Windows system preference automatically.",
            self.theme_mode_selector,
            add_divider=True,
        )

        accent_row = QHBoxLayout()
        accent_row.setContentsMargins(0, 4, 0, 2)
        accent_row.setSpacing(6)
        cur_accent = str(settings_dict.get("accent_color", "#7C6CF0")).upper()
        for name, hex_c in ACCENT_PRESETS:
            short = name.split()[0]
            btn = _AccentSwatchButton(short, hex_c)
            btn.setToolTip(f"{name} ({hex_c})")
            btn.set_active(cur_accent == hex_c.upper())
            btn.clicked.connect(lambda _=False, c=hex_c: self._select_accent(c))
            accent_row.addWidget(btn)
            self._swatch_btns.append(btn)

        self._custom_color_btn = AnimatedButton("Custom…", variant="secondary")
        self._custom_color_btn.setFixedHeight(30)
        self._custom_color_btn.clicked.connect(self._pick_custom_accent)
        accent_row.addWidget(self._custom_color_btn)
        accent_row.addStretch()

        accent_lbl = QLabel("Accent Color")
        accent_lbl.setStyleSheet(
            f"color: {Palette.TEXT_PRIMARY}; font-size: 12.5px; font-weight: 500;"
        )
        accent_sub = QLabel("Select a curated palette or pick any custom accent color.")
        accent_sub.setObjectName("MutedText")
        accent_sub.setStyleSheet("font-size: 11.5px;")
        sec_theme.add_widget(accent_lbl, add_divider=True)
        sec_theme.add_widget(accent_sub)
        accent_wrap = QWidget()
        accent_wrap.setLayout(accent_row)
        sec_theme.add_widget(accent_wrap)

        # 1b. Liquid Glass & Crystal Display
        sec_glass = SectionCard(
            "Liquid Crystal & Acrylic Display",
            "Tune the translucent glass surface, frost intensity, ambient aurora lighting, and specular rim reflections",
        )
        self.glass_style_selector = SegmentedStyleSelector(
            list(GLASS_STYLES),
            selected_value=str(settings_dict.get("glass_style", "liquid")),
        )
        self.glass_style_selector.selection_changed.connect(
            self.glass_style_changed.emit
        )
        sec_glass.add_row(
            "Glass Surface Material",
            "Switch between Liquid Crystal, Frosted Acrylic, Clear Crystal, or classic Matte.",
            self.glass_style_selector,
            add_divider=True,
        )

        frost_wrap = QWidget()
        fl = QHBoxLayout(frost_wrap)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(10)
        self.glass_intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self.glass_intensity_slider.setRange(20, 100)
        self.glass_intensity_slider.setFixedWidth(160)
        init_gi = int(settings_dict.get("glass_intensity", 72))
        self.glass_intensity_slider.setValue(max(20, min(100, init_gi)))
        self._frost_val_lbl = QLabel(f"{self.glass_intensity_slider.value()}%")
        self._frost_val_lbl.setMinimumWidth(42)
        self.glass_intensity_slider.valueChanged.connect(self._on_frost_changed)
        fl.addWidget(self.glass_intensity_slider)
        fl.addWidget(self._frost_val_lbl)
        sec_glass.add_row(
            "Glass Frost Intensity",
            "Control surface opacity and crystal sheen depth across every panel.",
            frost_wrap,
            add_divider=True,
        )

        self.ambient_aurora_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("ambient_aurora", True))
        )
        self.ambient_aurora_switch.toggled.connect(self.ambient_aurora_toggled.emit)
        sec_glass.add_row(
            "Ambient Aurora Glow",
            "Soft drifting color orbs shining gently behind translucent glass panels.",
            self.ambient_aurora_switch,
            add_divider=True,
        )

        self.specular_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("specular_highlights", True))
        )
        self.specular_switch.toggled.connect(self.specular_highlights_toggled.emit)
        sec_glass.add_row(
            "Specular Rim Highlights",
            "Crisp liquid-crystal top-edge light reflections on cards and the recording stage.",
            self.specular_switch,
            add_divider=True,
        )

        # 2. Layout & Typography
        sec_layout = SectionCard(
            "Layout, Radius & Typography",
            "Tune spacing density, geometry, sidebar visibility, and interface text",
        )
        self.density_selector = SegmentedStyleSelector(
            list(UI_DENSITIES),
            selected_value=str(settings_dict.get("ui_density", "comfortable")),
        )
        self.density_selector.selection_changed.connect(self.ui_density_changed.emit)
        sec_layout.add_row(
            "UI Density",
            "Compact tightens padding for smaller screens; Comfortable gives extra breathing room.",
            self.density_selector,
            add_divider=True,
        )

        self.radius_selector = SegmentedStyleSelector(
            [("sharp", "Sharp"), ("balanced", "Balanced"), ("soft", "Soft")],
            selected_value=str(settings_dict.get("corner_radius", "balanced")),
        )
        self.radius_selector.selection_changed.connect(self.corner_radius_changed.emit)
        sec_layout.add_row(
            "Corner Radius",
            "Adjust card, button, and input corner rounding.",
            self.radius_selector,
            add_divider=True,
        )

        self.sidebar_selector = SegmentedStyleSelector(
            list(SIDEBAR_MODES),
            selected_value=str(settings_dict.get("sidebar_mode", "expanded")),
        )
        self.sidebar_selector.selection_changed.connect(self.sidebar_mode_changed.emit)
        sec_layout.add_row(
            "Navigation Sidebar",
            "Expand full labels, collapse to an icon rail, or hide it completely (re-open via Ctrl+K).",
            self.sidebar_selector,
            add_divider=True,
        )

        self.font_family_combo = StyledComboBox()
        self.font_family_combo.setMinimumWidth(200)
        self.font_family_combo.addItem("Automatic (Inter / Segoe UI)", userData="auto")
        try:
            avail = sorted(set(QFontDatabase.families()))
            preferred = [
                f
                for f in (
                    "Inter",
                    "Inter Tight",
                    "Poppins",
                    "Segoe UI Variable Display",
                    "Segoe UI Variable",
                    "Segoe UI",
                    "Roboto",
                    "Bahnschrift",
                    "Aptos",
                    "Calibri",
                    "Cascadia Code",
                    "JetBrainsMono Nerd Font",
                    "Consolas",
                )
                if f in avail
            ]
            for f in preferred:
                self.font_family_combo.addItem(f, userData=f)
        except RuntimeError as exc:
            logging.getLogger(__name__).debug("Font enumeration skipped: %s", exc)
        ff_idx = self.font_family_combo.findData(
            str(settings_dict.get("font_family", "auto"))
        )
        self.font_family_combo.setCurrentIndex(ff_idx if ff_idx >= 0 else 0)
        self.font_family_combo.currentIndexChanged.connect(
            lambda: self.font_family_changed.emit(
                str(self.font_family_combo.currentData())
            )
        )
        sec_layout.add_row(
            "Interface Font",
            "Choose the system typeface used across panels and transcripts.",
            self.font_family_combo,
            add_divider=True,
        )

        self.font_size_spin = QDoubleSpinBox()
        self.font_size_spin.setRange(8.5, 13.0)
        self.font_size_spin.setSingleStep(0.5)
        self.font_size_spin.setDecimals(1)
        self.font_size_spin.setSuffix(" pt")
        self.font_size_spin.setValue(float(settings_dict.get("font_size_pt", 10.0)))
        self.font_size_spin.valueChanged.connect(self.font_size_changed.emit)
        sec_layout.add_row(
            "Base Font Size",
            "Scale interface typography between 8.5 pt and 13.0 pt.",
            self.font_size_spin,
            add_divider=True,
        )

        # 3. Motion & Command Palette
        sec_motion = SectionCard(
            "Motion, Visualizer & Command Palette",
            "Control audio visualization aesthetics, animations, and global command shortcut",
        )
        style_items = [
            ("Waveform (Audio-style)", "Waveform"),
            ("Glowing Bars (Capsule)", "Glowing Bars"),
            ("Fluid Ribbon (Neon Wave)", "Fluid Ribbon"),
        ]
        self.style_selector = SegmentedStyleSelector(
            style_items,
            selected_value=str(
                settings_dict.get("animation_style", ANIMATION_STYLES[0])
            ),
        )
        self.style_selector.selection_changed.connect(self.animation_style_changed.emit)
        sec_motion.add_row(
            "Visualizer Animation Style",
            "Applies live to both the Overview canvas and floating dictation indicators.",
            self.style_selector,
            add_divider=True,
        )

        self.reduced_motion_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("reduced_motion", False))
        )
        self.reduced_motion_switch.toggled.connect(self.reduced_motion_toggled.emit)
        sec_motion.add_row(
            "Reduced Motion Mode",
            "Disables page transition slides, pulsing dots, and rapid visualizer motion.",
            self.reduced_motion_switch,
            add_divider=True,
        )

        pal_ctrl = QWidget()
        pl_lay = QHBoxLayout(pal_ctrl)
        pl_lay.setContentsMargins(0, 0, 0, 0)
        pl_lay.setSpacing(10)
        self.palette_hotkey_btn = ShortcutKeycapButton(
            settings_dict.get("command_palette_hotkey")
        )
        self.palette_hotkey_btn.clicked.connect(
            self.command_palette_capture_requested.emit
        )
        self.palette_global_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("command_palette_global_enabled", False))
        )
        self.palette_global_switch.toggled.connect(
            self.command_palette_global_toggled.emit
        )
        pl_lay.addWidget(self.palette_hotkey_btn)
        pl_lay.addWidget(self.palette_global_switch)
        sec_motion.add_row(
            "Global Command Palette Hotkey",
            "In-app Ctrl+K is always active; toggle on to summon the palette globally from any app.",
            pal_ctrl,
            add_divider=True,
        )

        outer.addWidget(
            wrap_scroll_page([sec_theme, sec_glass, sec_layout, sec_motion]), 1
        )

    def _on_frost_changed(self, val: int) -> None:
        self._frost_val_lbl.setText(f"{val}%")
        self.glass_intensity_changed.emit(int(val))

    def _select_accent(self, hex_col: str) -> None:
        norm = hex_col.upper()
        for btn in self._swatch_btns:
            btn.set_active(btn.hex_col == norm)
        self.accent_color_changed.emit(norm)

    def _pick_custom_accent(self) -> None:
        chosen = QColorDialog.getColor(
            QColor(Palette.ACCENT_PRIMARY), self, "Choose Accent Color"
        )
        if chosen.isValid():
            self._select_accent(chosen.name().upper())

    def set_theme_mode(self, theme_mode: str) -> None:
        self.theme_mode_selector.set_selected(theme_mode, emit=False)

    def set_sidebar_mode(self, mode: str) -> None:
        self.sidebar_selector.set_selected(mode, emit=False)

    def refresh_theme(self) -> None:
        cur = Palette.ACCENT_PRIMARY.upper()
        for btn in self._swatch_btns:
            btn.set_active(btn.hex_col == cur)
        self.update()
