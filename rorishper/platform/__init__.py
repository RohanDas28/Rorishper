"""Windows platform integrations."""

from rorishper.platform.win32 import (
    SingleInstanceGuard,
    apply_dark_rounded_window,
    apply_overlay_window_styles,
    get_clipboard_sequence_number,
    get_token_vks,
    is_clipboard_unicode_available,
    is_dwm_composition_enabled,
    is_foreground_blocked_by_uipi,
    is_key_down,
    is_vk_down,
    register_cuda_dll_dirs,
    send_ctrl_v_via_sendinput,
    set_windows_app_user_model_id,
    show_native_message_box,
)

__all__ = [
    "SingleInstanceGuard",
    "apply_dark_rounded_window",
    "apply_overlay_window_styles",
    "get_clipboard_sequence_number",
    "get_token_vks",
    "is_clipboard_unicode_available",
    "is_dwm_composition_enabled",
    "is_foreground_blocked_by_uipi",
    "is_key_down",
    "is_vk_down",
    "register_cuda_dll_dirs",
    "send_ctrl_v_via_sendinput",
    "set_windows_app_user_model_id",
    "show_native_message_box",
]
