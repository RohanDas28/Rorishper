"""Personal dictionary persistence, Whisper prompt/hotword hints, and selective LLM matching."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import difflib
import json
import os
from pathlib import Path
import re

from rorishper.constants import DICTIONARY_PATH

DICTIONARY_CATEGORIES: tuple[str, ...] = (
    "name",
    "technical",
    "product",
    "acronym",
    "custom",
)


@dataclass
class DictionaryEntry:
    """Single personal dictionary term with optional mishearing aliases."""

    term: str
    aliases: list[str] = field(default_factory=list)
    category: str = "custom"
    case_sensitive: bool = True


class DictionaryManager:
    """Manages user-defined terms, Whisper contextual hints, and selective LLM injection."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DICTIONARY_PATH
        self._entries: list[DictionaryEntry] = []
        self.load()

    def load(self) -> list[DictionaryEntry]:
        if not self.path.is_file():
            self._entries = []
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("entries", []) if isinstance(raw, dict) else []
            loaded: list[DictionaryEntry] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                term = str(item.get("term", "")).strip()
                if not term:
                    continue
                aliases = [str(a).strip() for a in item.get("aliases", []) if str(a).strip()]
                cat = str(item.get("category", "custom")).strip().lower()
                if cat not in DICTIONARY_CATEGORIES:
                    cat = "custom"
                loaded.append(
                    DictionaryEntry(
                        term=term,
                        aliases=aliases,
                        category=cat,
                        case_sensitive=bool(item.get("case_sensitive", True)),
                    )
                )
            self._entries = loaded
        except Exception:
            self._entries = []
        return list(self._entries)

    def save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "entries": [asdict(e) for e in self._entries],
            }
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False

    def list_entries(self) -> list[DictionaryEntry]:
        return list(self._entries)

    def upsert_entry(self, entry: DictionaryEntry) -> bool:
        term_clean = entry.term.strip()
        if not term_clean:
            return False
        norm = DictionaryEntry(
            term=term_clean,
            aliases=[a.strip() for a in entry.aliases if a.strip()],
            category=entry.category if entry.category in DICTIONARY_CATEGORIES else "custom",
            case_sensitive=entry.case_sensitive,
        )
        for idx, existing in enumerate(self._entries):
            if existing.term.lower() == term_clean.lower():
                self._entries[idx] = norm
                return self.save()
        self._entries.append(norm)
        return self.save()

    def remove_entry(self, term: str) -> bool:
        key = term.strip().lower()
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.term.lower() != key]
        if len(self._entries) != before:
            return self.save()
        return False

    def build_whisper_hints(self, max_terms: int = 20) -> tuple[str | None, str | None]:
        """Build concise initial_prompt and hotwords strings for Faster-Whisper."""
        if not self._entries:
            return None, None
        terms = [e.term for e in self._entries[:max_terms]]
        hotwords = ", ".join(terms)
        # Keep initial_prompt short so Whisper doesn't hallucinate dictionary words on silence
        prompt = "Vocabulary: " + ", ".join(terms[:12]) + "."
        return prompt[:180], hotwords[:240]

    def match_relevant_entries(self, transcript: str, limit: int = 15) -> list[DictionaryEntry]:
        """Select only dictionary entries relevant to the current transcript (never dumps entire dict)."""
        if not self._entries or not transcript.strip():
            return []
        text_low = transcript.lower()
        words = set(re.findall(r"[a-z0-9_]+", text_low))
        scored: list[tuple[float, DictionaryEntry]] = []

        for entry in self._entries:
            best = 0.0
            candidates = [entry.term, *entry.aliases]
            for cand in candidates:
                c_low = cand.lower()
                if c_low in text_low:
                    best = max(best, 1.0)
                    continue
                for c_tok in re.findall(r"[a-z0-9_]+", c_low):
                    if c_tok in words:
                        best = max(best, 0.9)
                    else:
                        for w in words:
                            if abs(len(w) - len(c_tok)) <= 3:
                                ratio = difflib.SequenceMatcher(None, c_tok, w).ratio()
                                if ratio >= 0.72:
                                    best = max(best, ratio)
            if best >= 0.72:
                scored.append((best, entry))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [entry for _, entry in scored[:limit]]
