<p align="center">
  <img src="icons/logo.png" width="108" alt="Rorishper Logo" />
</p>

<h1 align="center">Rorishper</h1>

<p align="center">
  Private, local push-to-talk voice typing for Windows powered by
  <a href="https://github.com/SYSTRAN/faster-whisper">Faster-Whisper</a> and built-in local AI refinement.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-2.3.0-7C5CFF?style=flat-square" alt="Version 2.3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0078D4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/python-3.10%E2%80%933.12-3776AB?style=flat-square" alt="Python 3.10-3.12" />
  <img src="https://img.shields.io/badge/UI-PySide6-41CD52?style=flat-square" alt="PySide6" />
</p>

<p align="center">
  <img src="icons/screenshot.png" width="820" alt="Rorishper Desktop App" />
</p>

<p align="center">
  <img src="icons/floating_demo.gif" width="462" alt="Floating Widget Live Demo" />
</p>

---

## Screenshots

| Floating Widget Styles | First-Run Setup Wizard |
| :---: | :---: |
| <img src="icons/floating_widgets.png" width="440" alt="Floating Widget Styles" /> | <img src="icons/setup_wizard.png" width="360" alt="First-Run Setup Wizard" /> |

---

## Key Features

- **Smart & Instant Dictation** — Transcribes locally with Faster-Whisper and optionally refines output via a built-in `llama.cpp` runtime (`Qwen3-4B`, no Ollama required), cleaning fillers, self-corrections, lists, and emails while preserving English, Hindi, and Hinglish.
- **First-Run Setup Wizard** — Guides new users through choosing their push-to-talk shortcut, Whisper model (CUDA/CPU-aware), and dictation mode before downloading assets.
- **GPU, CPU & Battery Protection** — Monitors NVIDIA VRAM and GPU utilization via NVML, falls back to CPU automatically under contention, and respects Windows Battery Saver.
- **Personal Dictionary & Context Awareness** — Biases Whisper with custom terms and adapts formatting to the active app (email, chat, terminal, or code editor).
- **Native Desktop Experience** — Dark and Light themes, live `QPainter` audio visualizers, a click-through floating Dictation Indicator (`WS_EX_NOACTIVATE`) with 4 visual styles, streamlined settings with collapsible Advanced sections, system tray controls, and automatic zero-Git GitHub updates.

---

## Quick Start

**Requirements:** Windows 10 or 11 (64-bit), Python 3.10–3.12, and an NVIDIA GPU with CUDA (optional; automatic CPU fallback included).

1. **One-Click Launch:** Double-click **`run.bat`** to create `.venv`, install `requirements.txt`, and start Rorishper silently via `launch.vbs`.
2. **Or Run from Terminal:**
   ```pwsh
   py -3 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python app.py
   ```

Hold your shortcut (`Alt + Shift` by default), speak naturally, and release to transcribe and auto-paste (`Ctrl + V`) while preserving your previous clipboard.

---

## Architecture & Privacy

- **100% Local Processing** — Audio capture, Faster-Whisper inference, and `llama.cpp` refinement run locally on your machine. No audio or text leaves your PC unless you explicitly configure a Cloud API backend.
- **Hardware Hotkey Polling** — Uses Win32 `GetAsyncKeyState` polling in a dedicated thread with hold-delay and extra-key guards, immune to OS hook timeouts.
- **Focus & Clipboard Safety** — Uses `SendInput` with UIPI elevation checks and restores your clipboard cleanly; floating overlays use `WS_EX_NOACTIVATE` so your active editor never loses focus.
- **Persistent Config** — Preferences are stored atomically in `settings.json` (schema `v4`, with automatic migration from `v1`–`v3`).

---

## Development & Packaging

```pwsh
# Run unit & UI tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Build standalone Windows bundle (dist\Rorishper\Rorishper.exe)
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\packaging\build_windows.bat
```

---

<p align="center">
  Built by <a href="https://rohandas.is-a.dev/">Rohan Das</a> ·
  <a href="https://github.com/RohanDas28/Rorishper">GitHub Repository</a>
</p>
