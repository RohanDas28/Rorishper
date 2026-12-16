"""Resumable, SHA-256 verified downloader for official llama.cpp runtime and GGUF models."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from rorishper.constants import (
    DOWNLOADS_CACHE_DIR,
    LLM_MODELS,
    LLM_MODELS_DIR,
    LLM_RUNTIME_DIR,
)

LLAMA_CPP_RELEASES_API = (
    "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class RuntimeDownloader(QObject):
    """Downloads and verifies llama.cpp Windows binaries and quantized GGUF models."""

    progress = Signal(str, int, str)  # task_label, pct, detail
    finished = Signal(bool, str)  # ok, message

    def __init__(
        self,
        runtime_dir: Path | None = None,
        models_dir: Path | None = None,
        downloads_dir: Path | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.runtime_dir = Path(runtime_dir) if runtime_dir else LLM_RUNTIME_DIR
        self.models_dir = Path(models_dir) if models_dir else LLM_MODELS_DIR
        self.downloads_dir = (
            Path(downloads_dir) if downloads_dir else DOWNLOADS_CACHE_DIR
        )
        self._cancel_event = threading.Event()
        self._busy = False
        self._active_model_key: str | None = None
        self._lock = threading.Lock()

    def is_busy(self) -> bool:
        with self._lock:
            return self._busy

    def active_model_key(self) -> str | None:
        with self._lock:
            return self._active_model_key

    def cancel(self) -> None:
        self._cancel_event.set()

    def get_llama_server_path(self) -> Path | None:
        exe = self.runtime_dir / "llama-server.exe"
        if exe.is_file():
            return exe
        for candidate in self.runtime_dir.rglob("llama-server.exe"):
            if candidate.is_file():
                return candidate
        return None

    def get_model_path(self, model_key: str) -> Path | None:
        meta = LLM_MODELS.get(model_key)
        if not meta:
            return None
        target = self.models_dir / meta["filename"]
        if target.is_file() and target.stat().st_size > 10_000_000:
            return target
        return None

    def is_ready_for(self, model_key: str) -> bool:
        return (
            self.get_llama_server_path() is not None
            and self.get_model_path(model_key) is not None
        )

    def remove_model(self, model_key: str) -> bool:
        meta = LLM_MODELS.get(model_key)
        if not meta:
            return False
        target = self.models_dir / meta["filename"]
        part = target.with_suffix(target.suffix + ".part")
        removed = False
        for p in (target, part):
            if p.is_file():
                try:
                    p.unlink()
                    removed = True
                except OSError as exc:
                    logging.getLogger(__name__).debug(
                        "Failed to delete model file %s: %s", p, exc
                    )
        return removed

    def ensure_assets_async(self, model_key: str, prefer_cuda: bool = True) -> bool:
        with self._lock:
            if self._busy:
                return False
            self._busy = True
            self._active_model_key = model_key
            self._cancel_event.clear()

        def _worker() -> None:
            try:
                if self.get_llama_server_path() is None:
                    self._download_llama_cpp(prefer_cuda=prefer_cuda)
                if self._cancel_event.is_set():
                    self.finished.emit(False, "Download cancelled")
                    return
                if self.get_model_path(model_key) is None:
                    self._download_gguf_model(model_key)
                if self._cancel_event.is_set():
                    self.finished.emit(False, "Download cancelled")
                    return
                self.finished.emit(True, "Local AI runtime and model ready")
            except Exception as exc:
                self.finished.emit(False, str(exc))
            finally:
                with self._lock:
                    self._busy = False
                    self._active_model_key = None

        threading.Thread(
            target=_worker, name="RorishperAssetDownloader", daemon=True
        ).start()
        return True

    def _probe_parallel_support(
        self, url: str, timeout: int = 15
    ) -> tuple[str, int, bool]:
        """Resolve redirects and check Content-Length + Accept-Ranges support."""
        req = urllib.request.Request(
            url, method="HEAD", headers={"User-Agent": "Rorishper/2.0"}
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                final_url = resp.geturl()
                clen = resp.headers.get("Content-Length", "")
                accepts = resp.headers.get("Accept-Ranges", "").lower()
                total = int(clen) if clen.isdigit() else 0
                return (
                    final_url,
                    total,
                    ("bytes" in accepts and total >= 8 * 1024 * 1024),
                )
        except Exception:
            return url, 0, False

    def _download_range_chunk(
        self,
        url: str,
        part: Path,
        byte_range: tuple[int, int],
        label: str,
        total_bytes: int,
        timeout: int,
        progress_lock: threading.Lock,
        state: dict[str, float | int],
    ) -> None:
        start, end = byte_range
        if self._cancel_event.is_set():
            return
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Rorishper/2.0", "Range": f"bytes={start}-{end}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) not in (200, 206):
                raise RuntimeError(f"Unexpected HTTP status {resp.status}")
            with open(part, "r+b") as fh:
                fh.seek(start)
                while not self._cancel_event.is_set():
                    buf = resp.read(256 * 1024)
                    if not buf:
                        break
                    fh.write(buf)
                    self._record_parallel_progress(
                        len(buf), label, total_bytes, progress_lock, state
                    )

    def _record_parallel_progress(
        self,
        chunk_len: int,
        label: str,
        total_bytes: int,
        progress_lock: threading.Lock,
        state: dict[str, float | int],
    ) -> None:
        with progress_lock:
            state["downloaded"] = int(state["downloaded"]) + chunk_len
            now = time.monotonic()
            if (
                now - float(state["last_emit"]) < 0.20
                and int(state["downloaded"]) < total_bytes
            ):
                return
            state["last_emit"] = now
            done = int(state["downloaded"])
            pct = min(100, int(round(100.0 * done / total_bytes)))
            self.progress.emit(
                label,
                pct,
                f"{pct}% ({done / (1024 * 1024):.0f}/{total_bytes / (1024 * 1024):.0f} MB)",
            )

    def _download_file_parallel(
        self,
        url: str,
        dest: Path,
        label: str,
        total_bytes: int,
        expected_sha256: str | None = None,
        workers: int = 4,
        timeout: int = 45,
    ) -> Path:
        """Download a large file using parallel HTTP Range requests."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        with open(part, "wb") as f:
            f.truncate(total_bytes)

        chunk_size = max(4 * 1024 * 1024, (total_bytes + workers - 1) // workers)
        ranges: list[tuple[int, int]] = []
        offset = 0
        while offset < total_bytes:
            end = min(total_bytes - 1, offset + chunk_size - 1)
            ranges.append((offset, end))
            offset = end + 1

        progress_lock = threading.Lock()
        state: dict[str, float | int] = {"downloaded": 0, "last_emit": 0.0}

        with ThreadPoolExecutor(max_workers=min(workers, len(ranges))) as pool:
            futures = [
                pool.submit(
                    self._download_range_chunk,
                    url,
                    part,
                    r,
                    label,
                    total_bytes,
                    timeout,
                    progress_lock,
                    state,
                )
                for r in ranges
            ]
            for fut in futures:
                fut.result()

        if self._cancel_event.is_set():
            part.unlink(missing_ok=True)
            raise InterruptedError("Download cancelled")

        if expected_sha256 and _sha256_file(part).lower() != expected_sha256.lower():
            part.unlink(missing_ok=True)
            raise ValueError(f"Checksum mismatch for {dest.name}")

        os.replace(part, dest)
        return dest

    def _download_file_resumable(
        self,
        url: str,
        dest: Path,
        label: str,
        expected_sha256: str | None = None,
        timeout: int = 30,
    ) -> Path:
        part = dest.with_name(dest.name + ".part")
        if not part.exists():
            final_url, total_bytes, can_parallel = self._probe_parallel_support(url)
            if can_parallel and total_bytes > 0:
                try:
                    return self._download_file_parallel(
                        final_url,
                        dest,
                        label,
                        total_bytes=total_bytes,
                        expected_sha256=expected_sha256,
                        timeout=max(timeout, 45),
                    )
                except InterruptedError:
                    raise
                except Exception:
                    part.unlink(missing_ok=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        existing_bytes = part.stat().st_size if part.is_file() else 0

        headers = {"User-Agent": "Rorishper/2.0"}
        if existing_bytes > 0:
            headers["Range"] = f"bytes={existing_bytes}-"

        req = urllib.request.Request(url, headers=headers)
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as err:
            if err.code == 416 and existing_bytes > 0:
                # Range not satisfiable: restart fresh
                part.unlink(missing_ok=True)
                existing_bytes = 0
                req = urllib.request.Request(
                    url, headers={"User-Agent": "Rorishper/2.0"}
                )
                resp = urllib.request.urlopen(req, timeout=timeout)
            else:
                raise

        with resp:
            status = getattr(resp, "status", 200)
            if status == 200 and existing_bytes > 0:
                # Server ignored Range; overwrite from 0
                existing_bytes = 0
                mode = "wb"
            elif status == 206:
                mode = "ab"
            else:
                mode = "wb"

            content_len = resp.headers.get("Content-Length")
            total = (
                (int(content_len) + existing_bytes)
                if content_len and content_len.isdigit()
                else 0
            )
            downloaded = existing_bytes

            with open(part, mode) as f:
                while not self._cancel_event.is_set():
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = min(100, int(round(100.0 * downloaded / total)))
                        mb_d = downloaded / (1024 * 1024)
                        mb_t = total / (1024 * 1024)
                        self.progress.emit(
                            label, pct, f"{pct}% ({mb_d:.0f}/{mb_t:.0f} MB)"
                        )
                    else:
                        mb_d = downloaded / (1024 * 1024)
                        self.progress.emit(label, 0, f"{mb_d:.1f} MB")

        if self._cancel_event.is_set():
            raise InterruptedError("Download cancelled")

        if expected_sha256:
            actual = _sha256_file(part)
            if actual.lower() != expected_sha256.lower():
                part.unlink(missing_ok=True)
                raise ValueError(
                    f"Checksum mismatch for {dest.name} (expected {expected_sha256[:12]}…, got {actual[:12]}…)"
                )

        os.replace(part, dest)
        return dest

    def _download_llama_cpp(self, prefer_cuda: bool = True) -> Path:
        self.progress.emit(
            "Checking official llama.cpp release…", 0, "Querying GitHub Releases"
        )
        req = urllib.request.Request(
            LLAMA_CPP_RELEASES_API, headers={"User-Agent": "Rorishper/2.0"}
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            releases = json.loads(resp.read().decode("utf-8"))
        if isinstance(releases, dict):
            releases = [releases]

        chosen = None
        cudart_asset = None
        # Official asset names: llama-bXXXX-bin-win-cuda-12.4-x64.zip, llama-bXXXX-bin-win-cpu-x64.zip
        patterns = (
            ("bin-win-cuda-12", "bin-win-cpu-x64")
            if prefer_cuda
            else ("bin-win-cpu-x64",)
        )

        for release in releases:
            assets = release.get("assets", [])
            for pat in patterns:
                for asset in assets:
                    name = str(asset.get("name", "")).lower()
                    if (
                        pat in name
                        and name.endswith(".zip")
                        and not name.startswith("cudart")
                    ):
                        chosen = asset
                        break
                if chosen:
                    break
            if chosen:
                if "cuda-12" in str(chosen.get("name", "")).lower():
                    for asset in assets:
                        aname = str(asset.get("name", "")).lower()
                        if aname.startswith(
                            "cudart-llama-bin-win-cuda-12"
                        ) and aname.endswith(".zip"):
                            cudart_asset = asset
                            break
                break

        if not chosen:
            raise RuntimeError(
                "No compatible Windows llama.cpp binary found in recent official releases."
            )

        tmp_extract = self.runtime_dir.with_name("llama.cpp.staging")
        if tmp_extract.exists():
            shutil.rmtree(tmp_extract, ignore_errors=True)
        tmp_extract.mkdir(parents=True, exist_ok=True)

        to_install = [chosen] + ([cudart_asset] if cudart_asset else [])
        for asset in to_install:
            url = str(asset["browser_download_url"])
            asset_name = str(asset["name"])
            digest = str(asset.get("digest") or "")
            expected_sha = (
                digest.split(":", 1)[1] if digest.startswith("sha256:") else None
            )

            zip_path = self.downloads_dir / asset_name
            self._download_file_resumable(
                url, zip_path, f"Downloading {asset_name}", expected_sha256=expected_sha
            )

            with zipfile.ZipFile(zip_path, "r") as zf:
                if zf.testzip() is not None:
                    raise ValueError(
                        f"Downloaded archive {asset_name} failed CRC check"
                    )
                for member in zf.infolist():
                    target = (tmp_extract / member.filename).resolve()
                    if not str(target).startswith(str(tmp_extract.resolve())):
                        raise ValueError(f"Unsafe path in archive {asset_name}")
                zf.extractall(tmp_extract)
            zip_path.unlink(missing_ok=True)

        if self.runtime_dir.exists():
            shutil.rmtree(self.runtime_dir, ignore_errors=True)
        self.runtime_dir.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp_extract, self.runtime_dir)

        exe = self.get_llama_server_path()
        if not exe:
            raise RuntimeError("llama-server.exe missing after archive extraction")
        return exe

    def _download_gguf_model(self, model_key: str) -> Path:
        meta = LLM_MODELS.get(model_key)
        if not meta:
            raise ValueError(f"Unknown LLM model key: {model_key}")
        repo_id = meta["repo_id"]
        filename = meta["filename"]
        hf_base = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        url = f"{hf_base}/{repo_id}/resolve/main/{filename}"
        dest = self.models_dir / filename
        return self._download_file_resumable(
            url, dest, f"Downloading {meta['label']}", timeout=45
        )
