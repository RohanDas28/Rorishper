"""Local privacy-first dictation history store with optional retention and daily stats."""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from rorishper.constants import HISTORY_PATH


@dataclass
class HistoryRecord:
    """Single persisted or session dictation record."""

    id: str
    created_at: str  # ISO-8601 local timestamp
    timestamp: str  # Display HH:MM:SS
    text: str
    language: str
    device: str
    raw_text: str = ""
    mode: str = "instant"
    app_context: str = ""
    duration_sec: float = 0.0
    word_count: int = 0
    was_refined: bool = False


class HistoryStore:
    """Manages dictation history in-memory or persisted locally according to retention policy."""

    def __init__(
        self,
        path: Path | None = None,
        retention: str = "session",
        max_entries: int = 500,
    ):
        self.path = Path(path) if path else HISTORY_PATH
        self._retention = (
            retention if retention in ("session", "7d", "30d", "forever") else "session"
        )
        self._max_entries = max(50, int(max_entries))
        self._entries: list[HistoryRecord] = []
        if self._retention != "session":
            self.load()

    @property
    def retention(self) -> str:
        return self._retention

    def set_retention(self, retention: str) -> None:
        norm = (
            retention if retention in ("session", "7d", "30d", "forever") else "session"
        )
        self._retention = norm
        if norm == "session":
            # Respect user's privacy choice: remove persisted history file if switching to session-only
            try:
                if self.path.is_file():
                    self.path.unlink()
            except OSError as exc:
                logging.getLogger(__name__).debug(
                    "Failed to delete history file: %s", exc
                )
        else:
            self._prune_expired()
            self.save()

    def load(self) -> list[HistoryRecord]:
        if self._retention == "session" or not self.path.is_file():
            return list(self._entries)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("entries", []) if isinstance(raw, dict) else []
            loaded: list[HistoryRecord] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text", "")).strip()
                if not text:
                    continue
                loaded.append(
                    HistoryRecord(
                        id=str(item.get("id") or uuid.uuid4().hex[:12]),
                        created_at=str(
                            item.get("created_at")
                            or datetime.now().isoformat(timespec="seconds")
                        ),
                        timestamp=str(item.get("timestamp") or ""),
                        text=text,
                        language=str(item.get("language") or ""),
                        device=str(item.get("device") or "cpu"),
                        raw_text=str(item.get("raw_text") or ""),
                        mode=str(item.get("mode") or "instant"),
                        app_context=str(item.get("app_context") or ""),
                        duration_sec=float(item.get("duration_sec") or 0.0),
                        word_count=int(item.get("word_count") or len(text.split())),
                        was_refined=bool(item.get("was_refined", False)),
                    )
                )
            self._entries = loaded[: self._max_entries]
            self._prune_expired()
        except Exception:
            self._entries = []
        return list(self._entries)

    def save(self) -> bool:
        if self._retention == "session":
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "entries": [asdict(e) for e in self._entries[: self._max_entries]],
            }
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            tmp.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False

    def _prune_expired(self) -> None:
        if self._retention not in ("7d", "30d"):
            return
        days = 7 if self._retention == "7d" else 30
        cutoff = datetime.now() - timedelta(days=days)
        kept: list[HistoryRecord] = []
        for entry in self._entries:
            try:
                dt = datetime.fromisoformat(entry.created_at)
                if dt >= cutoff:
                    kept.append(entry)
            except Exception:
                kept.append(entry)
        self._entries = kept[: self._max_entries]

    def add_entry(
        self,
        text: str,
        language: str = "",
        device: str = "cpu",
        raw_text: str = "",
        mode: str = "instant",
        app_context: str = "",
        duration_sec: float = 0.0,
        was_refined: bool = False,
        timestamp: str | None = None,
    ) -> HistoryRecord:
        now = datetime.now()
        rec = HistoryRecord(
            id=uuid.uuid4().hex[:12],
            created_at=now.isoformat(timespec="seconds"),
            timestamp=timestamp or now.strftime("%H:%M:%S"),
            text=text,
            language=language,
            device=device,
            raw_text=raw_text,
            mode=mode,
            app_context=app_context,
            duration_sec=max(0.0, round(float(duration_sec), 1)),
            word_count=len(text.split()),
            was_refined=was_refined,
        )
        self._entries.insert(0, rec)
        if len(self._entries) > self._max_entries:
            self._entries = self._entries[: self._max_entries]
        self._prune_expired()
        self.save()
        return rec

    def get_entry(self, entry_id: str) -> HistoryRecord | None:
        for e in self._entries:
            if e.id == entry_id:
                return e
        return None

    def update_entry_text(
        self, entry_id: str, new_text: str, was_refined: bool = True
    ) -> HistoryRecord | None:
        for e in self._entries:
            if e.id == entry_id:
                if not e.raw_text:
                    e.raw_text = e.text
                e.text = new_text
                e.word_count = len(new_text.split())
                e.was_refined = was_refined
                self.save()
                return e
        return None

    def delete_entry(self, entry_id: str) -> bool:
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.id != entry_id]
        if len(self._entries) != before:
            self.save()
            return True
        return False

    def clear(self) -> None:
        self._entries.clear()
        self.save()

    def list_entries(self) -> list[HistoryRecord]:
        return list(self._entries)

    def today_stats(self) -> dict[str, float | int]:
        today_str = datetime.now().date().isoformat()
        sessions_today = 0
        words_today = 0
        duration_today = 0.0
        total_words = 0
        for e in self._entries:
            wc = e.word_count or len(e.text.split())
            total_words += wc
            if e.created_at.startswith(today_str):
                sessions_today += 1
                words_today += wc
                duration_today += float(e.duration_sec or 0.0)
        return {
            "sessions_today": sessions_today,
            "words_today": words_today,
            "duration_sec_today": round(duration_today, 1),
            "total_words": total_words,
            "total_sessions": len(self._entries),
        }

    def export_content(self, fmt: str = "txt") -> str:
        norm = fmt.strip().lower()
        if norm == "json":
            return json.dumps(
                [asdict(e) for e in self._entries], indent=2, ensure_ascii=False
            )
        if norm == "md":
            lines = ["# Rorishper Dictation History", ""]
            for e in self._entries:
                meta = " · ".join(
                    p
                    for p in (
                        e.created_at,
                        e.language,
                        e.mode.upper(),
                        f"{e.word_count} words",
                    )
                    if p
                )
                lines.append(f"### {meta}")
                lines.append("")
                lines.append(e.text)
                lines.append("")
            return "\n".join(lines)
        # Plain text
        blocks = []
        for e in self._entries:
            blocks.append(
                f"[{e.created_at}] ({e.language or 'auto'}, {e.word_count}w)\n{e.text}"
            )
        return "\n\n".join(blocks)
