"""Global FloatingWidgetManager coordinating the desktop Dictation Indicator, multi-monitor clamping, and config persistence."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication

from rorishper.config.settings import SettingsManager
from rorishper.ui.widgets.floating_overlay import FloatingOverlay


class FloatingWidgetManager(QObject):
    """Owns the desktop Dictation Indicator widget, multi-monitor positioning, reposition lock, and live updates."""

    open_widget_settings_requested = Signal(str)  # widget_id
    widget_config_changed = Signal(str)  # widget_id

    def __init__(
        self,
        settings: SettingsManager,
        gpu_status_fn=None,
        runtime_info_fn=None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._settings = settings
        self._reposition_unlocked = False

        self.indicator = FloatingOverlay()

        # Persist drag position
        self.indicator.position_committed.connect(
            lambda x, y, s: self._on_pos_committed("dictation_indicator", x, y, s)
        )
        self.indicator.style_change_requested.connect(self._on_indicator_style_context)
        self.indicator.open_widget_settings_requested.connect(
            lambda: self.open_widget_settings_requested.emit("dictation_indicator")
        )
        self.indicator.hide_widget_requested.connect(
            lambda: self._hide_widget("dictation_indicator")
        )

        app = QGuiApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_screens_changed)
            app.screenRemoved.connect(self._on_screens_changed)

        self.sync_all_from_settings()

    def _on_pos_committed(
        self, widget_id: str, x: int, y: int, screen_name: str
    ) -> None:
        self._settings.update_widget_config(
            widget_id,
            position_anchor="custom",
            custom_pos=[x, y],
            screen_name=screen_name,
        )
        self.widget_config_changed.emit(widget_id)

    def _on_indicator_style_context(self, style_name: str) -> None:
        self._settings.update(overlay_style=style_name)
        self.sync_widget("dictation_indicator")
        self.widget_config_changed.emit("dictation_indicator")

    def _hide_widget(self, widget_id: str) -> None:
        self._settings.update_widget_config(
            widget_id, enabled=False, visibility_mode="hidden"
        )
        self._settings.update(show_overlay=False)
        self.sync_widget(widget_id)
        self.widget_config_changed.emit(widget_id)

    def _on_screens_changed(self, _screen) -> None:
        self.reposition_all()

    def sync_all_from_settings(self) -> None:
        self.sync_widget("dictation_indicator")

    def sync_widget(self, widget_id: str) -> None:
        if widget_id != "dictation_indicator":
            return
        cfg = self._settings.get_widget_config(widget_id)
        anim_key = self._settings.get_animation_style_key()
        self.indicator.apply_widget_config(cfg, app_anim_key=anim_key)
        vis = str(cfg.get("visibility_mode", "active_only"))
        enabled = bool(cfg.get("enabled", True)) and vis != "hidden"
        if self._reposition_unlocked and enabled:
            self.indicator.show_status(
                "Drag to position indicator",
                mode="ready",
                style_key=anim_key,
                preview=True,
            )
        elif enabled and vis == "always":
            self.indicator.show_status(
                "Ready", mode="ready", style_key=anim_key, preview=False
            )
        elif not enabled:
            self.indicator.hide_immediate()

    def set_reposition_unlocked(self, unlocked: bool) -> None:
        self._reposition_unlocked = bool(unlocked)
        self.indicator.set_reposition_unlocked(unlocked)
        cfg = self._settings.get_widget_config("dictation_indicator")
        if unlocked and bool(cfg.get("enabled", True)):
            self.indicator.show_status(
                "Drag to position · Right-click for options",
                mode="ready",
                style_key=self._settings.get_animation_style_key(),
                preview=True,
            )
        elif (
            not unlocked
            and str(cfg.get("visibility_mode", "active_only")) == "active_only"
        ):
            self.indicator.hide_animated()

    def reset_all_positions(self) -> None:
        self._settings.update_widget_config(
            "dictation_indicator",
            position_anchor="bottom_center",
            custom_pos=None,
            screen_name="",
        )
        self.sync_all_from_settings()

    def reposition_all(self) -> None:
        if self.indicator.isVisible():
            anchor = self._settings.get_widget_config("dictation_indicator").get(
                "position_anchor", "bottom_center"
            )
            self.indicator.set_overlay_position(anchor)

    def refresh_theme(self) -> None:
        self.sync_all_from_settings()
        self.indicator.update()

    def shutdown(self) -> None:
        self.indicator.hide_immediate()
        self.indicator.close()
