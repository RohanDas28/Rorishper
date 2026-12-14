<p align="center">
  <img src="icons/logo.png" width="160" alt="Rorishper Logo" style="border-radius: 36px;"/>
</p>

# Rorishper

> Intelligent, private, local push-to-talk voice typing for Windows powered by [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) and self-managed local LLM refinement.
>
> Created by [Rohan Das](https://rohandas.is-a.dev/)

---

## Features

- **Two Focused Operating Modes**:
  - **Smart Dictation (Default)**: Transcribes speech with Faster-Whisper and refines it locally using a built-in `llama.cpp` runtime and quantized `Qwen3-4B` model. Removes filler words, resolves self-corrections and false starts, and preserves English, Hindi, and Hinglish code-switching. Pre-warms in parallel while you speak for sub-second post-release refinement.
  - **Instant Dictation**: Pure Faster-Whisper transcription with zero LLM latency. Automatically used while the refinement model is downloading or when battery/GPU limits apply.
- **Format As You Speak**: Automatically structures spoken enumerations into **numbered lists**, separates topics and spoken cues into **paragraphs**, and formats **structured emails** (greeting, body, sign-off) naturally.
- **Dark & Light (White) Mode**: Full theme switching from **Home** or **Settings -> Appearance**, updating the main window, Windows 11 titlebar, visualizers, and all floating widgets live.
- **Zero External Setup (No Ollama Required)**: Automatically downloads and SHA-256-verifies official `llama.cpp` binaries and GGUF models into `%LOCALAPPDATA%\Rorishper` using multi-threaded parallel downloads. Optional Ollama and Cloud OpenAI-compatible backends are also supported.
- **Personal Dictionary & Context Awareness**: Add custom names, acronyms, and technical terms to bias Faster-Whisper and guide refinement. Automatically detects the active Windows application to adapt formatting for email and chat while preserving code and commands in terminals and IDEs.
- **GPU, CPU & Battery Protection**: Uses on-demand NVML monitoring to respect a configurable VRAM budget and GPU utilization threshold, caps CPU threads, runs at `BELOW_NORMAL` process priority, unloads LLM memory immediately after paste, and automatically switches to Instant Dictation on low battery or Windows Battery Saver.
- **Native PySide6 Desktop Interface**: Categorized tabbed Settings (**General**, **AI & Dictionary**, **Performance & Power**, **Appearance**, **Updates**), hardware-accelerated `QPainter` audio visualizers, four floating click-through widget styles (`WS_EX_NOACTIVATE`), in-memory session history, system tray integration, and staged auto-updates with rollback.

---

## Getting Started

### Prerequisites

- **OS**: Windows 10 or Windows 11 (64-bit)
- **Python**: Python 3.10 to 3.12 installed and added to `PATH`
- **GPU**: NVIDIA GPU (RTX / GTX) with CUDA support recommended (automatic CPU fallback included)

### Quick Launch

1. Double-click **`run.bat`**:
   - Creates a local Python virtual environment (`.venv`).
   - Installs dependencies from `requirements.txt` (`PySide6`, `faster-whisper`, CUDA 12 runtime libraries, `nvidia-ml-py`, `numpy`, `sounddevice`, `pyperclip`).
   - Launches Rorishper silently via `launch.vbs`.
2. On first run, Rorishper caches the selected Whisper model (`large-v3-turbo` by default) and automatically downloads the local refinement model (`Qwen3-4B Q4_K_M`) in the background while keeping Instant Dictation ready to use.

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
   - Hold your shortcut (`Alt + Shift` by default), speak naturally, and release.
   - Rorishper transcribes locally, refines formatting/self-corrections in Smart Dictation mode, and pastes (`Ctrl + V`) into your focused application while preserving your previous clipboard.
2. **Switch Modes & Theme**:
   - Use the **MODE** selector on **Home** (`Instant Dictation`, `Smart Dictation`) and the **Light Mode / Dark Mode** button in the top header.
3. **Personal Dictionary**:
   - Open **Settings -> AI & Dictionary -> Manage Dictionary** to add names, acronyms, product names, and common mishearing aliases.
4. **Performance & Power**:
   - Open **Settings -> Performance & Power** and click **Apply Recommended** or tune VRAM budget, GPU utilization threshold, CPU thread limit, and battery rules.

---

## Configuration (`settings.json`)

Preferences are persisted atomically to `settings.json` in the application directory. Previous v1.x and v2.x configurations are backed up (`settings.v1.backup.json` / `settings.v2.backup.json`) and migrated automatically to schema `v3`.

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `hotkey` | list | `["alt", "shift"]` | Physical keys held to activate voice capture |
| `model` | string | `"large-v3-turbo"` | Whisper model (`tiny`, `base`, `small`, `medium`, `large-v3-turbo`, `large-v3`) |
| `language` | string | `"auto"` | Language mode (`"auto"` for English + Hindi, `"en"`, or `"hi"`) |
| `operating_mode` | string | `"smart"` | Default mode (`"smart"` or `"instant"`) |
| `theme_mode` | string | `"dark"` | UI theme (`"dark"` or `"light"`) |
| `llm_backend` | string | `"llama_cpp"` | Refinement backend (`"llama_cpp"`, `"ollama"`, `"cloud"`, `"disabled"`) |
| `llm_model` | string | `"qwen3-4b-q4_k_m"` | GGUF model key (`"qwen3-4b-q4_k_m"`, `"qwen3-1.7b-q4_k_m"`, `"qwen2.5-3b-q4_k_m"`) |
| `llm_unload_policy` | string | `"immediate"` | Memory policy (`"immediate"`, `"idle_60s"`, `"keep_if_free"`) |
| `gpu_vram_budget_mb` | integer | `3584` | Maximum VRAM budget before CPU fallback |
| `gpu_util_threshold_pct` | integer | `75` | System GPU load threshold for CPU fallback |
| `max_cpu_threads` | integer | `4` | Maximum CPU threads for Whisper and llama.cpp |
| `allow_ai_on_battery` | boolean | `false` | Allow local LLM refinement while unplugged |
| `battery_threshold_pct` | integer | `25` | Auto-switch to Instant Dictation at or below this battery % |
| `context_awareness_enabled` | boolean | `true` | Adapt formatting based on the active foreground application |
| `offline_only` | boolean | `false` | Block cloud backends and external network downloads |
| `config_version` | integer | `3` | Internal settings schema version |

---

## Privacy & Architecture

- **Local-First**: Audio capture, Faster-Whisper transcription, and `llama.cpp` refinement run entirely on your PC. No audio or transcripts leave your machine unless you explicitly enable and configure a Cloud API backend.
- **Zero-Drop Hardware Hotkeys**: Polls `GetAsyncKeyState` in a dedicated background thread, immune to OS hook timeouts.
- **Focus & Clipboard Safety**: `SendInput` paste checks UIPI elevation and restores previous clipboard text cleanly; the overlay uses `WS_EX_NOACTIVATE` so editor focus stays intact.

---

## Author

- Website: [https://rohandas.is-a.dev/](https://rohandas.is-a.dev/)
