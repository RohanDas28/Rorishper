"""Floating Indicator customization page with clean primary controls and collapsible advanced options."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from rorishper.constants import ANIMATION_STYLES, OVERLAY_POSITIONS, OVERLAY_STYLES
from rorishper.ui.styles.theme import Palette
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    FloatingWidgetStyleSelector,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import (
    CollapsibleSection,
    SectionCard,
    wrap_scroll_page,
)


class WidgetsPage(QWidget):
    """Focused customization screen for the floating Dictation Indicator."""

    widget_setting_changed = Signal(str, dict)  # widget_id, updates
    reposition_unlocked_toggled = Signal(bool)
    preview_indicator_requested = Signal()
    reset_positions_requested = Signal()

    def __init__(self, settings_dict: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._widgets_cfg: dict = dict(settings_dict.get("floating_widgets") or {})
        self._active_widget_id = "dictation_indicator"
        self._syncing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 12, 16)
        outer.setSpacing(12)
        outer.addLayout(self._build_header())

        self._sec_general = self._build_display_section()
        self._sec_style = self._build_style_section()
        self._sec_advanced = self._build_advanced_section()

        outer.addWidget(
            wrap_scroll_page([self._sec_general, self._sec_style, self._sec_advanced]),
            1,
        )
        self._load_widget_into_ui("dictation_indicator")

    def _build_header(self) -> QHBoxLayout:
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Floating Indicator")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Customize how and where the dictation indicator appears on your desktop"
        )
        sub.setObjectName("PageSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        self._preview_btn = AnimatedButton(
            "Preview", variant="secondary", icon_name="eye"
        )
        self._preview_btn.setToolTip("Preview floating dictation indicator")
        self._preview_btn.clicked.connect(self.preview_indicator_requested.emit)
        hdr.addWidget(self._preview_btn)

        self._unlock_btn = AnimatedButton(
            "Reposition", variant="secondary", icon_name="unlock"
        )
        self._unlock_btn.setToolTip("Unlock indicator to drag and snap on desktop")
        self._unlock_btn.setCheckable(True)
        self._unlock_btn.toggled.connect(self._on_unlock_toggled)
        hdr.addWidget(self._unlock_btn)

        self._reset_pos_btn = AnimatedButton("Reset", variant="ghost")
        self._reset_pos_btn.setToolTip(
            "Reset indicator to default bottom-center position"
        )
        self._reset_pos_btn.clicked.connect(self.reset_positions_requested.emit)
        hdr.addWidget(self._reset_pos_btn)
        return hdr

    def _build_display_section(self) -> SectionCard:
        sec = SectionCard(
            "Display & Position",
            "Choose when the indicator is shown and where it anchors on screen",
        )
        self._enabled_switch = AnimatedToggleSwitch(checked=True)
        self._enabled_switch.toggled.connect(self._emit_enabled)
        sec.add_row(
            "Enable Floating Indicator",
            "Show a compact status pill on your desktop while dictating.",
            self._enabled_switch,
            add_divider=True,
        )

        self._vis_combo = StyledComboBox()
        self._vis_combo.setMinimumWidth(190)
        self._vis_combo.addItem("Only While Dictating", userData="active_only")
        self._vis_combo.addItem("Always Visible", userData="always")
        self._vis_combo.addItem("Hidden", userData="hidden")
        self._vis_combo.currentIndexChanged.connect(self._emit_vis_mode)
        sec.add_row(
            "Visibility",
            "Show only during active speech or keep it pinned on screen.",
            self._vis_combo,
            add_divider=True,
        )

        self._anchor_combo = StyledComboBox()
        self._anchor_combo.setMinimumWidth(190)
        for code, label in OVERLAY_POSITIONS:
            self._anchor_combo.addItem(label, userData=code)
        self._anchor_combo.addItem("Custom Dragged Position", userData="custom")
        self._anchor_combo.currentIndexChanged.connect(self._emit_anchor)
        sec.add_row(
            "Screen Position",
            "Pick a preset corner/edge or click Reposition to drag anywhere.",
            self._anchor_combo,
            add_divider=True,
        )
        return sec

    def _build_style_section(self) -> SectionCard:
        sec = SectionCard(
            "Style & Size", "Pick a visual form factor and adjust scale or transparency"
        )
        self._ind_style_box = QWidget()
        is_lay = QVBoxLayout(self._ind_style_box)
        is_lay.setContentsMargins(0, 4, 0, 0)
        is_lay.setSpacing(6)
        lbl_st = QLabel("Indicator Style")
        lbl_st.setStyleSheet(
            f"color: {Palette.TEXT_PRIMARY}; font-size: 12px; font-weight: 500;"
        )
        self.overlay_style_selector = FloatingWidgetStyleSelector()
        self.overlay_style_selector.selection_changed.connect(
            lambda v: self._emit({"style": v})
        )
        is_lay.addWidget(lbl_st)
        is_lay.addWidget(self.overlay_style_selector)
        sec.add_widget(self._ind_style_box, add_divider=True)

        self._scale_slider, self._scale_val_lbl, scale_wrap = self._make_slider(
            75, 150, self._on_scale_changed
        )
        sec.add_row(
            "Size",
            "Scale the indicator from 75% to 150%.",
            scale_wrap,
            add_divider=True,
        )

        self._opacity_slider, self._opacity_val_lbl, op_wrap = self._make_slider(
            40, 100, self._on_opacity_changed
        )
        sec.add_row(
            "Transparency",
            "Adjust backdrop opacity between 40% and 100%.",
            op_wrap,
            add_divider=True,
        )
        return sec

    @staticmethod
    def _make_slider(lo: int, hi: int, on_change) -> tuple[QSlider, QLabel, QWidget]:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setFixedWidth(150)
        val_lbl = QLabel(f"{hi}%")
        val_lbl.setMinimumWidth(42)
        slider.valueChanged.connect(on_change)
        lay.addWidget(slider)
        lay.addWidget(val_lbl)
        return slider, val_lbl, wrap

    def _build_advanced_section(self) -> CollapsibleSection:
        sec = CollapsibleSection(
            "Advanced",
            "Window behavior, surface treatment, and visible sub-elements",
            expanded=False,
        )
        self._aot_switch = AnimatedToggleSwitch(checked=True)
        self._aot_switch.toggled.connect(lambda v: self._emit({"always_on_top": v}))
        sec.add_row(
            "Always on Top",
            "Keep above other windows without stealing keyboard focus.",
            self._aot_switch,
            add_divider=False,
        )

        self._ct_switch = AnimatedToggleSwitch(checked=True)
        self._ct_switch.toggled.connect(lambda v: self._emit({"click_through": v}))
        sec.add_row(
            "Click-Through Mouse Input",
            "Let mouse clicks pass through to windows underneath.",
            self._ct_switch,
            add_divider=True,
        )

        self._bg_combo = StyledComboBox()
        self._bg_combo.setMinimumWidth(160)
        for code, label in (
            ("frosted", "Frosted Glass"),
            ("solid", "Solid Surface"),
            ("translucent", "Translucent"),
        ):
            self._bg_combo.addItem(label, userData=code)
        self._bg_combo.currentIndexChanged.connect(
            lambda: self._emit({"background_style": str(self._bg_combo.currentData())})
        )
        sec.add_row(
            "Background Surface",
            "Choose frosted, solid, or translucent backdrop.",
            self._bg_combo,
            add_divider=True,
        )

        self._border_switch = AnimatedToggleSwitch(checked=True)
        self._border_switch.toggled.connect(lambda v: self._emit({"show_border": v}))
        sec.add_row(
            "Accent Border",
            "Show subtle gradient outline around the indicator.",
            self._border_switch,
            add_divider=True,
        )

        self._compact_switch = AnimatedToggleSwitch(checked=False)
        self._compact_switch.toggled.connect(lambda v: self._emit({"compact_mode": v}))
        sec.add_row(
            "Compact Footprint",
            "Use tighter padding for a smaller desktop presence.",
            self._compact_switch,
            add_divider=True,
        )

        self._anim_combo = StyledComboBox()
        self._anim_combo.setMinimumWidth(185)
        self._anim_combo.addItem("Follow App Setting", userData="")
        for st in ANIMATION_STYLES:
            self._anim_combo.addItem(st, userData=st)
        self._anim_combo.currentIndexChanged.connect(
            lambda: self._emit({"animation_style": str(self._anim_combo.currentData())})
        )
        sec.add_row(
            "Visualizer Override",
            "Use a different audio visualizer style for the floating indicator.",
            self._anim_combo,
            add_divider=True,
        )

        self._elem_switches: dict[str, AnimatedToggleSwitch] = {}
        elem_defs = (
            (
                "visualizer",
                "Show Audio Visualizer",
                "Live audio-reactive bars or wave inside the indicator.",
            ),
            (
                "status_text",
                "Show Status Label",
                "Text showing Listening, Transcribing, or Done.",
            ),
            ("timer", "Show Elapsed Timer", "Recording timer in Spectrum Dock style."),
        )
        for key, t, d in elem_defs:
            sw = AnimatedToggleSwitch(checked=True)
            sw.toggled.connect(lambda v, k=key: self._emit({"elements": {k: v}}))
            sec.add_row(t, d, sw, add_divider=True)
            self._elem_switches[key] = sw
        return sec

    def select_widget(self, widget_id: str) -> None:
        if widget_id == "dictation_indicator":
            self._load_widget_into_ui(widget_id)

    def sync_widgets_config(self, widgets_cfg: dict) -> None:
        self._widgets_cfg = dict(widgets_cfg)
        self._load_widget_into_ui("dictation_indicator")

    def _load_widget_into_ui(self, widget_id: str = "dictation_indicator") -> None:
        self._syncing = True
        try:
            cfg = self._widgets_cfg.get("dictation_indicator") or {}
            self._enabled_switch.sync_checked(bool(cfg.get("enabled", True)))
            self._sync_combo(
                self._vis_combo, str(cfg.get("visibility_mode", "active_only"))
            )
            self._sync_combo(
                self._anchor_combo, str(cfg.get("position_anchor", "bottom_center"))
            )
            self.overlay_style_selector.set_selected(
                str(cfg.get("style", OVERLAY_STYLES[0])), animate=False
            )

            sc = int(round(float(cfg.get("scale", 1.0)) * 100))
            self._sync_slider(
                self._scale_slider, self._scale_val_lbl, max(75, min(150, sc))
            )

            op = int(round(float(cfg.get("opacity", 0.96)) * 100))
            self._sync_slider(
                self._opacity_slider, self._opacity_val_lbl, max(40, min(100, op))
            )

            self._aot_switch.sync_checked(bool(cfg.get("always_on_top", True)))
            self._ct_switch.sync_checked(bool(cfg.get("click_through", True)))
            self._sync_combo(
                self._bg_combo, str(cfg.get("background_style", "frosted"))
            )
            self._border_switch.sync_checked(bool(cfg.get("show_border", True)))
            self._compact_switch.sync_checked(bool(cfg.get("compact_mode", False)))
            self._sync_combo(self._anim_combo, str(cfg.get("animation_style", "")))

            elems = cfg.get("elements") or {}
            for k, sw in self._elem_switches.items():
                sw.sync_checked(bool(elems.get(k, True)))
        finally:
            self._syncing = False

    @staticmethod
    def _sync_combo(combo: StyledComboBox, value: str) -> None:
        idx = combo.findData(value)
        combo.blockSignals(True)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    @staticmethod
    def _sync_slider(slider: QSlider, label: QLabel, val: int) -> None:
        slider.blockSignals(True)
        slider.setValue(val)
        slider.blockSignals(False)
        label.setText(f"{val}%")

    def _emit(self, updates: dict) -> None:
        if self._syncing:
            return
        cur = self._widgets_cfg.setdefault("dictation_indicator", {})
        if "elements" in updates and isinstance(updates["elements"], dict):
            cur.setdefault("elements", {}).update(updates["elements"])
        else:
            cur.update(updates)
        self.widget_setting_changed.emit("dictation_indicator", updates)

    def _emit_enabled(self, checked: bool) -> None:
        if self._syncing:
            return
        vis = "active_only" if checked else "hidden"
        self._emit({"enabled": checked, "visibility_mode": vis})
        self._load_widget_into_ui("dictation_indicator")

    def _emit_vis_mode(self) -> None:
        if self._syncing:
            return
        vis = str(self._vis_combo.currentData())
        self._emit({"visibility_mode": vis, "enabled": vis != "hidden"})
        self._enabled_switch.sync_checked(vis != "hidden")

    def _emit_anchor(self) -> None:
        if self._syncing:
            return
        anchor = str(self._anchor_combo.currentData())
        upd: dict = {"position_anchor": anchor}
        if anchor != "custom":
            upd["custom_pos"] = None
        self._emit(upd)

    def _on_scale_changed(self, val: int) -> None:
        self._scale_val_lbl.setText(f"{val}%")
        self._emit({"scale": round(val / 100.0, 2)})

    def _on_opacity_changed(self, val: int) -> None:
        self._opacity_val_lbl.setText(f"{val}%")
        self._emit({"opacity": round(val / 100.0, 2)})

    def _on_unlock_toggled(self, checked: bool) -> None:
        self._unlock_btn.setText("Lock" if checked else "Reposition")
        self._unlock_btn.set_variant(
            "primary" if checked else "secondary",
            icon_name="lock" if checked else "unlock",
        )
        self.reposition_unlocked_toggled.emit(checked)

    def refresh_theme(self) -> None:
        self._preview_btn.set_variant("secondary", icon_name="eye")
        unlocked = self._unlock_btn.isChecked()
        self._unlock_btn.set_variant(
            "primary" if unlocked else "secondary",
            icon_name="lock" if unlocked else "unlock",
        )
        self._sec_advanced.refresh_theme()
        self.update()
