"""AI Refinement page: streamlined model & cleanup controls with collapsible advanced options."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rorishper.constants import (
    LLM_BACKENDS,
    LLM_MODELS,
    LLM_UNLOAD_POLICIES,
    OPERATING_MODES,
)
from rorishper.ui.styles.theme import Palette
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import (
    CollapsibleSection,
    SectionCard,
    wrap_scroll_page,
)


class AiRefinementPage(QWidget):
    """Configure AI post-processing, formatting rules, and optional advanced prompt/inference settings."""

    refinement_enabled_toggled = Signal(bool)
    operating_mode_changed = Signal(str)
    llm_backend_changed = Signal(str)
    llm_model_changed = Signal(str)
    llm_download_requested = Signal()
    llm_cancel_download_requested = Signal()
    llm_remove_requested = Signal()
    llm_unload_policy_changed = Signal(str)
    custom_instructions_changed = Signal(str)
    system_prompt_override_changed = Signal(str)
    remove_fillers_toggled = Signal(bool)
    fix_backtracking_toggled = Signal(bool)
    auto_format_lists_toggled = Signal(bool)
    context_awareness_toggled = Signal(bool)
    offline_only_toggled = Signal(bool)
    temperature_changed = Signal(float)
    max_tokens_changed = Signal(int)

    def __init__(self, settings_dict: dict, parent: QWidget | None = None):
        super().__init__(parent)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 12, 16)
        outer.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        title = QLabel("AI Refinement")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Clean up filler words, fix self-corrections, and format speech locally"
        )
        sub.setObjectName("PageSubtitle")
        hdr.addWidget(title)
        hdr.addWidget(sub)
        outer.addLayout(hdr)

        sec_llm = self._build_model_section(settings_dict)
        sec_fmt = self._build_cleanup_section(settings_dict)
        self._sec_advanced = self._build_advanced_section(settings_dict)

        outer.addWidget(wrap_scroll_page([sec_llm, sec_fmt, self._sec_advanced]), 1)

    def _build_model_section(self, settings_dict: dict) -> SectionCard:
        sec = SectionCard(
            "Refinement & Local Model",
            "Runs locally on your machine with no external dependencies required",
        )
        self.refinement_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("refinement_enabled", True))
        )
        self.refinement_switch.toggled.connect(self.refinement_enabled_toggled.emit)
        sec.add_row(
            "Enable AI Refinement",
            "Automatically clean up and format dictated text in Smart Dictation mode.",
            self.refinement_switch,
            add_divider=True,
        )

        self.mode_combo = StyledComboBox()
        self.mode_combo.setMinimumWidth(210)
        for code, label in OPERATING_MODES:
            self.mode_combo.addItem(label, userData=code)
        m_idx = self.mode_combo.findData(settings_dict.get("operating_mode", "smart"))
        self.mode_combo.setCurrentIndex(m_idx if m_idx >= 0 else 0)
        self.mode_combo.currentIndexChanged.connect(
            lambda: self.operating_mode_changed.emit(str(self.mode_combo.currentData()))
        )
        sec.add_row(
            "Default Mode",
            "Smart Dictation cleans & formats; Instant Dictation outputs raw speech immediately.",
            self.mode_combo,
            add_divider=True,
        )

        llm_ctrl = self._build_model_controls(settings_dict)
        sec.add_row(
            "Local Model",
            "Select and manage the local refinement model stored on your device.",
            llm_ctrl,
            add_divider=True,
        )

        self._llm_status_lbl = QLabel("Local AI assets status will appear here")
        self._llm_status_lbl.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;"
        )
        sec.add_widget(self._llm_status_lbl)

        self._llm_progress = QProgressBar()
        self._llm_progress.setRange(0, 100)
        self._llm_progress.setVisible(False)
        sec.add_widget(self._llm_progress)
        return sec

    def _build_model_controls(self, settings_dict: dict) -> QWidget:
        ctrl = QWidget()
        lay = QHBoxLayout(ctrl)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.llm_model_combo = StyledComboBox()
        self.llm_model_combo.setMinimumWidth(210)
        for key, meta in LLM_MODELS.items():
            self.llm_model_combo.addItem(meta["label"], userData=key)
        lm_idx = self.llm_model_combo.findData(
            settings_dict.get("llm_model", "qwen3-4b-q4_k_m")
        )
        self.llm_model_combo.setCurrentIndex(lm_idx if lm_idx >= 0 else 0)
        self.llm_model_combo.currentIndexChanged.connect(
            lambda: self.llm_model_changed.emit(str(self.llm_model_combo.currentData()))
        )
        lay.addWidget(self.llm_model_combo)

        self.llm_download_btn = AnimatedButton(
            "Download", variant="secondary", icon_name="download"
        )
        self.llm_download_btn.clicked.connect(self.llm_download_requested.emit)
        lay.addWidget(self.llm_download_btn)

        self.llm_cancel_btn = AnimatedButton("Cancel", variant="danger")
        self.llm_cancel_btn.setVisible(False)
        self.llm_cancel_btn.clicked.connect(self.llm_cancel_download_requested.emit)
        lay.addWidget(self.llm_cancel_btn)

        self.llm_remove_btn = AnimatedButton("Remove", variant="ghost")
        self.llm_remove_btn.clicked.connect(self.llm_remove_requested.emit)
        lay.addWidget(self.llm_remove_btn)
        return ctrl

    def _build_cleanup_section(self, settings_dict: dict) -> SectionCard:
        sec = SectionCard(
            "Cleanup & Formatting",
            "Choose how spoken transcripts are cleaned and adapted",
        )
        self.fillers_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("refinement_remove_fillers", True))
        )
        self.fillers_switch.toggled.connect(self.remove_fillers_toggled.emit)
        sec.add_row(
            "Remove Hesitation Fillers",
            "Strips verbal pauses ('um', 'uh', stutters) while keeping your phrasing natural.",
            self.fillers_switch,
            add_divider=True,
        )

        self.backtrack_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("refinement_fix_backtracking", True))
        )
        self.backtrack_switch.toggled.connect(self.fix_backtracking_toggled.emit)
        sec.add_row(
            "Resolve Self-Corrections",
            "Keeps only your final revision when you say 'actually no' or 'wait, I mean'.",
            self.backtrack_switch,
            add_divider=True,
        )

        self.lists_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("refinement_auto_format_lists", True))
        )
        self.lists_switch.toggled.connect(self.auto_format_lists_toggled.emit)
        sec.add_row(
            "Auto-Format Spoken Lists",
            "Turns enumerated items ('first, second, third') into clean numbered lists.",
            self.lists_switch,
            add_divider=True,
        )

        self.context_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("context_awareness_enabled", True))
        )
        self.context_switch.toggled.connect(self.context_awareness_toggled.emit)
        sec.add_row(
            "App Context Awareness",
            "Adapts tone for email/chat while preserving code terms in IDEs or terminals.",
            self.context_switch,
            add_divider=True,
        )
        return sec

    def _build_advanced_section(self, settings_dict: dict) -> CollapsibleSection:
        sec = CollapsibleSection(
            "Advanced",
            "Inference backend, memory policy, privacy lock, custom prompts, and sampling",
            expanded=False,
        )
        self.backend_combo = StyledComboBox()
        self.backend_combo.setMinimumWidth(220)
        for code, label in LLM_BACKENDS:
            self.backend_combo.addItem(label, userData=code)
        b_idx = self.backend_combo.findData(
            settings_dict.get("llm_backend", "llama_cpp")
        )
        self.backend_combo.setCurrentIndex(b_idx if b_idx >= 0 else 0)
        self.backend_combo.currentIndexChanged.connect(
            lambda: self.llm_backend_changed.emit(str(self.backend_combo.currentData()))
        )
        sec.add_row(
            "Inference Backend",
            "Choose built-in llama.cpp, external Ollama, or opt-in Cloud API.",
            self.backend_combo,
            add_divider=False,
        )

        self.unload_policy_combo = StyledComboBox()
        self.unload_policy_combo.setMinimumWidth(220)
        for code, label in LLM_UNLOAD_POLICIES:
            self.unload_policy_combo.addItem(label, userData=code)
        up_idx = self.unload_policy_combo.findData(
            settings_dict.get("llm_unload_policy", "idle_60s")
        )
        self.unload_policy_combo.setCurrentIndex(up_idx if up_idx >= 0 else 0)
        self.unload_policy_combo.currentIndexChanged.connect(
            lambda: self.llm_unload_policy_changed.emit(
                str(self.unload_policy_combo.currentData())
            )
        )
        sec.add_row(
            "Memory Unload Policy",
            "Controls when the refinement model releases GPU VRAM.",
            self.unload_policy_combo,
            add_divider=True,
        )

        self.offline_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("offline_only", False))
        )
        self.offline_switch.toggled.connect(self.offline_only_toggled.emit)
        sec.add_row(
            "Offline-Only Privacy Lock",
            "Blocks cloud backends and external network model/update checks.",
            self.offline_switch,
            add_divider=True,
        )

        self._add_prompt_editors(sec, settings_dict)
        self._add_sampling_controls(sec, settings_dict)
        return sec

    def _add_prompt_editors(self, sec: CollapsibleSection, settings_dict: dict) -> None:
        ci_lbl = QLabel("Custom Instructions (Appended to Default Prompt)")
        ci_lbl.setStyleSheet(
            f"color: {Palette.TEXT_PRIMARY}; font-size: 12px; font-weight: 500;"
        )
        sec.add_widget(ci_lbl, add_divider=True)

        self.custom_instr_edit = QPlainTextEdit()
        self.custom_instr_edit.setObjectName("PromptEditor")
        self.custom_instr_edit.setPlaceholderText(
            "Example: Always use British spelling, prefer bullet lists, or keep Slack replies brief."
        )
        self.custom_instr_edit.setFixedHeight(74)
        self.custom_instr_edit.setPlainText(
            str(settings_dict.get("refinement_custom_instructions", ""))
        )
        sec.add_widget(self.custom_instr_edit)

        ov_hdr = QHBoxLayout()
        ov_lbl = QLabel("Full System Prompt Override (Optional)")
        ov_lbl.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;")
        ov_hdr.addWidget(ov_lbl, 1)
        reset_prompt_btn = AnimatedButton("Reset Override", variant="ghost")
        reset_prompt_btn.setFixedHeight(26)
        reset_prompt_btn.clicked.connect(self._reset_override)
        ov_hdr.addWidget(reset_prompt_btn)
        ov_wrap = QWidget()
        ov_wrap.setLayout(ov_hdr)
        sec.add_widget(ov_wrap)

        self.override_edit = QPlainTextEdit()
        self.override_edit.setObjectName("PromptEditor")
        self.override_edit.setPlaceholderText(
            "Leave empty to use Rorishper's built-in speech cleanup prompt."
        )
        self.override_edit.setFixedHeight(78)
        self.override_edit.setPlainText(
            str(settings_dict.get("refinement_system_prompt_override", ""))
        )
        sec.add_widget(self.override_edit)

        save_prompt_row = QHBoxLayout()
        save_prompt_row.addStretch()
        self._save_prompts_btn = AnimatedButton(
            "Save Prompt Instructions", variant="secondary", icon_name="check"
        )
        self._save_prompts_btn.clicked.connect(self._save_prompts)
        save_prompt_row.addWidget(self._save_prompts_btn)
        sp_wrap = QWidget()
        sp_wrap.setLayout(save_prompt_row)
        sec.add_widget(sp_wrap)

    def _add_sampling_controls(
        self, sec: CollapsibleSection, settings_dict: dict
    ) -> None:
        temp_ctrl = QWidget()
        tc_lay = QHBoxLayout(temp_ctrl)
        tc_lay.setContentsMargins(0, 0, 0, 0)
        tc_lay.setSpacing(10)
        self._temp_slider = QSlider(Qt.Orientation.Horizontal)
        self._temp_slider.setRange(0, 80)
        self._temp_slider.setFixedWidth(150)
        cur_temp = float(settings_dict.get("refinement_temperature", 0.1))
        self._temp_slider.setValue(int(round(cur_temp * 100)))
        self._temp_val_lbl = QLabel(f"{cur_temp:.2f}")
        self._temp_val_lbl.setMinimumWidth(36)
        self._temp_slider.valueChanged.connect(self._on_temp_changed)
        tc_lay.addWidget(self._temp_slider)
        tc_lay.addWidget(self._temp_val_lbl)
        sec.add_row(
            "Sampling Temperature",
            "Lower values (0.05–0.15) keep edits faithful to what you spoke.",
            temp_ctrl,
            add_divider=True,
        )

        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(128, 2048)
        self.max_tokens_spin.setSingleStep(128)
        self.max_tokens_spin.setValue(
            int(settings_dict.get("refinement_max_tokens", 512))
        )
        self.max_tokens_spin.valueChanged.connect(self.max_tokens_changed.emit)
        sec.add_row(
            "Max Output Tokens",
            "Upper token limit for refined output per dictation.",
            self.max_tokens_spin,
            add_divider=True,
        )

    def _on_temp_changed(self, val: int) -> None:
        temp = round(val / 100.0, 2)
        self._temp_val_lbl.setText(f"{temp:.2f}")
        self.temperature_changed.emit(temp)

    def _save_prompts(self) -> None:
        self.custom_instructions_changed.emit(
            self.custom_instr_edit.toPlainText().strip()
        )
        self.system_prompt_override_changed.emit(
            self.override_edit.toPlainText().strip()
        )

    def _reset_override(self) -> None:
        self.override_edit.clear()
        self.system_prompt_override_changed.emit("")

    def set_operating_mode(self, mode: str) -> None:
        idx = self.mode_combo.findData(mode)
        if idx >= 0:
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(idx)
            self.mode_combo.blockSignals(False)

    def set_llm_status(self, text: str, tone: str = "muted") -> None:
        cols = {
            "success": Palette.STATE_READY,
            "warning": Palette.STATE_LOADING,
            "error": Palette.STATE_ERROR,
            "muted": Palette.TEXT_SECONDARY,
        }
        self._llm_status_lbl.setText(text)
        self._llm_status_lbl.setStyleSheet(
            f"color: {cols.get(tone, Palette.TEXT_SECONDARY)}; font-size: 11.5px;"
        )

    def set_llm_download_progress(self, visible: bool, pct: int = 0) -> None:
        self._llm_progress.setVisible(visible)
        if visible:
            self._llm_progress.setValue(max(0, min(100, pct)))
        self.llm_download_btn.setVisible(not visible)
        self.llm_cancel_btn.setVisible(visible)
        self.llm_remove_btn.setEnabled(not visible)
        self.llm_model_combo.setEnabled(not visible)
        self.backend_combo.setEnabled(not visible)

    def refresh_theme(self) -> None:
        self.llm_download_btn.set_variant("secondary", icon_name="download")
        self._save_prompts_btn.set_variant("secondary", icon_name="check")
        self._sec_advanced.refresh_theme()
        self.update()
