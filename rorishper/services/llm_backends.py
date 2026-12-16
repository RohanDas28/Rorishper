"""Interchangeable LLM backend abstraction: llama.cpp subprocess, Ollama, and Cloud API."""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod

from rorishper.config.settings import SettingsManager
from rorishper.services.runtime_downloader import RuntimeDownloader


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _win32_subprocess_kwargs(below_normal: bool = True) -> dict:
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    flags = subprocess.CREATE_NO_WINDOW
    if below_normal:
        flags |= 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
    return {"creationflags": flags, "startupinfo": si}


class LLMBackend(ABC):
    """Abstract interface for text-refinement LLM backends."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def start(self, device: str, cpu_threads: int) -> None: ...

    @abstractmethod
    def refine(
        self,
        system_prompt: str,
        user_prompt: str,
        timeout: float = 8.0,
        temperature: float = 0.1,
        max_tokens: int = 512,
    ) -> str: ...

    @abstractmethod
    def stop(self) -> None: ...


class LlamaCppServerBackend(LLMBackend):
    """Self-managed llama-server.exe subprocess backend (zero Ollama dependency)."""

    def __init__(self, settings: SettingsManager, downloader: RuntimeDownloader):
        self._settings = settings
        self._downloader = downloader
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._port: int = 0
        self._active_device: str = ""
        self._active_model: str = ""

    @property
    def name(self) -> str:
        return "llama_cpp"

    def is_available(self) -> bool:
        return self._downloader.is_ready_for(self._settings.llm_model)

    def start(self, device: str, cpu_threads: int) -> None:
        exe = self._downloader.get_llama_server_path()
        model_path = self._downloader.get_model_path(self._settings.llm_model)
        if not exe or not model_path:
            raise RuntimeError(
                "Local llama.cpp runtime or GGUF model is not installed."
            )

        with self._lock:
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._active_device == device
                and self._active_model == str(model_path)
            ):
                return
            self._stop_locked()

            port = _find_free_port()
            ngl = "99" if device == "cuda" else "0"
            cmd = [
                str(exe),
                "-m",
                str(model_path),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "-ngl",
                ngl,
                "--threads",
                str(max(1, cpu_threads)),
                "--ctx-size",
                "1536",
                "--parallel",
                "1",
                "--flash-attn",
                "on",
                "--no-webui",
                "--log-disable",
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(exe.parent),
                **_win32_subprocess_kwargs(below_normal=True),
            )
            self._proc = proc
            self._port = port
            self._active_device = device
            self._active_model = str(model_path)

        # Wait for /health outside lock (up to 15s, fast 30ms poll)
        deadline = time.monotonic() + 15.0
        health_url = f"http://127.0.0.1:{port}/health"
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                self.stop()
                raise RuntimeError(
                    f"llama-server exited early with code {proc.returncode}"
                )
            try:
                with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                    if resp.status == 200:
                        return
            except Exception:
                time.sleep(0.03)
        self.stop()
        raise TimeoutError("Timed out waiting for local llama-server to become ready.")

    def prewarm_async(self, device: str, cpu_threads: int) -> None:
        """Warm up llama-server in a background thread so it is ready when speech finishes."""

        def _warm() -> None:
            try:
                if self.is_available():
                    self.start(device=device, cpu_threads=cpu_threads)
            except Exception as exc:
                logging.getLogger(__name__).debug("LLM prewarm skipped: %s", exc)

        threading.Thread(target=_warm, name="RorishperLLMPrewarm", daemon=True).start()

    def refine(
        self,
        system_prompt: str,
        user_prompt: str,
        timeout: float = 8.0,
        temperature: float = 0.1,
        max_tokens: int = 512,
    ) -> str:
        with self._lock:
            port = self._port
            proc = self._proc
        if proc is None or proc.poll() is not None or not port:
            raise RuntimeError("llama-server is not running")

        payload = {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": max(0.0, min(1.0, float(temperature))),
            "max_tokens": max(64, min(2048, int(max_tokens))),
            "stream": False,
        }
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        return str(content).strip()

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = 0
        self._active_device = ""
        self._active_model = ""
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception as exc:
                    logging.getLogger(__name__).debug(
                        "llama-server kill wait error: %s", exc
                    )

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()


class OllamaBackend(LLMBackend):
    """Optional external Ollama backend (never required)."""

    def __init__(self, settings: SettingsManager):
        self._settings = settings

    @property
    def name(self) -> str:
        return "ollama"

    def is_available(self) -> bool:
        base = str(self._settings.get("ollama_url", "http://127.0.0.1:11434")).rstrip(
            "/"
        )
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=1.2) as resp:
                return resp.status == 200
        except Exception:
            return False

    def start(self, device: str, cpu_threads: int) -> None:
        if not self.is_available():
            raise RuntimeError("Ollama server is not reachable.")

    def refine(
        self,
        system_prompt: str,
        user_prompt: str,
        timeout: float = 8.0,
        temperature: float = 0.1,
        max_tokens: int = 512,
    ) -> str:
        base = str(self._settings.get("ollama_url", "http://127.0.0.1:11434")).rstrip(
            "/"
        )
        model = str(self._settings.get("ollama_model", "qwen3:4b"))
        keep_alive = "0" if self._settings.llm_unload_policy == "immediate" else "60s"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "temperature": max(0.0, min(1.0, float(temperature))),
                "num_predict": max(64, min(2048, int(max_tokens))),
            },
        }
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data["message"]["content"]).strip()

    def stop(self) -> None:
        pass


class CloudOpenAICompatBackend(LLMBackend):
    """Opt-in cloud OpenAI-compatible backend (blocked when offline_only is enabled)."""

    def __init__(self, settings: SettingsManager):
        self._settings = settings

    @property
    def name(self) -> str:
        return "cloud"

    def is_available(self) -> bool:
        if self._settings.offline_only:
            return False
        return bool(str(self._settings.get("cloud_api_key", "")).strip())

    def start(self, device: str, cpu_threads: int) -> None:
        if self._settings.offline_only:
            raise RuntimeError(
                "Cloud backend blocked because Offline-Only Mode is enabled."
            )
        if not self.is_available():
            raise RuntimeError("Cloud API key is not configured.")

    def refine(
        self,
        system_prompt: str,
        user_prompt: str,
        timeout: float = 10.0,
        temperature: float = 0.1,
        max_tokens: int = 512,
    ) -> str:
        if self._settings.offline_only:
            raise RuntimeError("Offline-Only Mode is enabled.")
        base = str(
            self._settings.get("cloud_api_url", "https://api.openai.com/v1")
        ).rstrip("/")
        key = str(self._settings.get("cloud_api_key", "")).strip()
        model = str(self._settings.get("cloud_model", "gpt-4o-mini")).strip()
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": max(0.0, min(1.0, float(temperature))),
            "max_tokens": max(64, min(2048, int(max_tokens))),
        }
        req = urllib.request.Request(
            f"{base}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data["choices"][0]["message"]["content"]).strip()

    def stop(self) -> None:
        pass
