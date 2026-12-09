<p align="center">
  <img src="icons/logo.png" width="160" alt="Rorishper Logo" style="border-radius: 36px;"/>
</p>

# Rorishper

> Fast, private, local push-to-talk voice typing for Windows powered by NVIDIA GPU-accelerated [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper).
>
> Created by [Rohan Das](https://rohandas.is-a.dev/)

---

## Features

- **Push-to-Talk Voice Typing**: Hold your shortcut (`Alt + Shift` by default), speak naturally, and release. The transcribed text automatically pastes into your active application.
- **Native PySide6 Desktop Interface**: Built on Qt 6 with sidebar navigation (**Home**, **History**, **Settings**, **About**), hardware-accelerated `QPainter` audio visualizers, smooth state transitions, and Windows 11 dark titlebar styling.
- **Customizable Animation Styles**: Choose your preferred visualizer in **Settings -> Appearance**:
  - **Waveform (Audio-style)**: Layered harmonic sine waves with microphone reactivity and gradient highlights.
  - **Glowing Bars (Capsule)**: Rounded equalizer capsule bars reacting dynamically to input volume.
  - **Fluid Ribbon (Neon Wave)**: Continuous undulating ribbon with gradient crest illumination.
- **Floating Recording Widgets**: Four animated desktop indicator styles (**Aurora Pill**, **Compact Capsule**, **Spectrum Dock**, and **Halo Orb**) with configurable screen anchoring (**Bottom Center**, **Top Center**, **Bottom Right**). Built with `WS_EX_NOACTIVATE` and `WS_EX_TRANSPARENT` so typing focus stays untouched (with a rounded-mask fallback when compositor transparency is unavailable).
- **Session History**: In-memory session feed with instant search filtering, detected language/device badges, and one-click copy.
- **Staged Auto-Updater & Rollback**: Checks GitHub in the background on startup, validates downloaded packages before installation, backs up previous application files automatically, verifies launch health, and preserves `settings.json`, `.venv/`, and cached Whisper models across upgrades.
- **Zero-Drop Hardware Hotkeys**: Uses direct Windows `GetAsyncKeyState` polling with hold delay and extra-key protection, immune to Windows idle hook timeouts.
- **Automatic GPU Memory Management**: Models run in `float16` on NVIDIA CUDA with automatic CPU (`int8`) fallback. After 5 minutes of inactivity, GPU memory is freed automatically and reloaded seamlessly on your next shortcut hold.
- **Multilingual Transcription**: Automatic English and Hindi language detection (`auto`), with optional manual English (`en`) or Hindi (`hi`) lock in Settings.
- **System Tray Resident**: Minimizes cleanly to the Windows system tray via `QSystemTrayIcon` with live animated state badges.

---

## Getting Started

### Prerequisites

- **OS**: Windows 10 or Windows 11 (64-bit)
- **Python**: Python 3.10 to 3.12 installed and added to `PATH`
- **GPU**: NVIDIA GPU (RTX / GTX) with CUDA support recommended (CPU fallback included)

### Quick Launch

1. Double-click **`run.bat`**:
   - Creates a local Python virtual environment (`.venv`).
   - Installs dependencies from `requirements.txt` (`PySide6`, `faster-whisper`, CUDA 12 runtime libraries, `numpy`, `sounddevice`, `pyperclip`).
   - Launches Rorishper silently via `launch.vbs`.
2. On first run, the selected Whisper model (`large-v3-turbo` by default) is downloaded from Hugging Face and cached locally.

### Running from a Terminal

```pwsh
# Create and activate virtual environment (first time)
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Start Rorishper
python app.py
```

### Running Tests

```pwsh
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Building a Windows Bundle (Optional)

```pwsh
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\packaging\build_windows.bat
```

Output is written to `dist\Rorishper\Rorishper.exe`.

---

## How to Use

1. **Speak to Type**:
   - Hold your shortcut (`Alt + Shift` by default).
   - The floating status pill appears at the bottom center of your screen with a live audio visualizer.
   - Speak your phrase and release the keys; Rorishper transcribes locally and pastes (`Ctrl + V`) into your focused application.
2. **Change Shortcut**:
   - Click the shortcut keycaps on **Home** or in **Settings -> Recording**.
   - Press your desired key combination together and release (`Esc` cancels).
3. **Change Whisper Model & Language**:
   - In **Settings -> Transcription**, select from `tiny`, `base`, `small`, `medium`, `large-v3-turbo`, or `large-v3`, then click **Reload**.
   - Choose `Auto · English + Hindi`, `English`, or `Hindi`.
4. **Customize Visualizer & Floating Widget**:
   - In **Settings -> Appearance**, switch visualizer style (**Waveform**, **Glowing Bars**, **Fluid Ribbon**), select your **Floating Widget Style** (**Aurora Pill**, **Compact Capsule**, **Spectrum Dock**, **Halo Orb**) and screen position, and click **Preview Widget** to test anytime.
5. **System Tray**:
   - Closing the main window minimizes Rorishper to the system tray.
   - Click or double-click the tray icon to restore, or right-click for quick actions and **Quit Rorishper**.

---

## Configuration (`settings.json`)

Preferences are persisted atomically to `settings.json` in the application directory. Existing v1.x configurations are backed up to `settings.v1.backup.json` and migrated automatically without losing user values.

```json
{
  "hotkey": [
    "alt",
    "shift"
  ],
  "model": "large-v3-turbo",
  "paste": true,
  "idle_unload": true,
  "show_overlay": true,
  "animation_style": "Waveform (Audio-style)",
  "overlay_style": "Aurora Pill",
  "overlay_position": "bottom_center",
  "auto_update": true,
  "language": "auto",
  "config_version": 2
}
```

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `hotkey` | list | `["alt", "shift"]` | Physical keys held to activate voice capture |
| `model` | string | `"large-v3-turbo"` | Whisper model (`tiny`, `base`, `small`, `medium`, `large-v3-turbo`, `large-v3`) |
| `language` | string | `"auto"` | Language mode (`"auto"` for English + Hindi, `"en"`, or `"hi"`) |
| `animation_style` | string | `"Waveform (Audio-style)"` | Visualizer style (`Waveform (Audio-style)`, `Glowing Bars (Capsule)`, `Fluid Ribbon (Neon Wave)`) |
| `overlay_style` | string | `"Aurora Pill"` | Floating widget style (`Aurora Pill`, `Compact Capsule`, `Spectrum Dock`, `Halo Orb`) |
| `overlay_position` | string | `"bottom_center"` | Floating widget screen anchor (`bottom_center`, `top_center`, `bottom_right`) |
| `paste` | boolean | `true` | Automatically paste transcript via `SendInput` `Ctrl+V` |
| `idle_unload` | boolean | `true` | Release GPU VRAM after 5 minutes of inactivity |
| `show_overlay` | boolean | `true` | Show the floating indicator pill while speaking or transcribing |
| `auto_update` | boolean | `true` | Automatically check GitHub for updates on startup |
| `config_version` | integer | `2` | Internal settings schema version |

---

## Privacy & Architecture

- **100% Local**: Audio capture and Faster-Whisper inference run entirely on your machine. No audio or transcripts leave your PC.
- **Zero-Drop Hardware Hotkeys**: Polls `GetAsyncKeyState` in a dedicated background thread, immune to OS hook timeouts.
- **Focus & Clipboard Safety**: `SendInput` paste checks UIPI elevation and restores previous clipboard text cleanly; the overlay uses `WS_EX_NOACTIVATE` so editor focus stays intact.
- **Optimized Compute**: Bundles CUDA 12 wheel DLL paths and runs cuBLAS warmup for fast transcription response.

---

## Author

- Website: [https://rohandas.is-a.dev/](https://rohandas.is-a.dev/)
