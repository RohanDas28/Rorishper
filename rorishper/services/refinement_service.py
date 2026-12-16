"""Intelligent speech refinement service with app-context profiles and guaranteed raw fallback."""

from __future__ import annotations

import re
import threading

from PySide6.QtCore import QObject, Signal

from rorishper.config.dictionary import DictionaryEntry, DictionaryManager
from rorishper.config.settings import SettingsManager
from rorishper.services.llm_backends import LLMBackend
from rorishper.services.resource_manager import ComputePolicy, ResourceManager

_TERMINAL_APPS = {
    "windowsterminal.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "wezterm-gui.exe",
    "alacritty.exe",
    "mintty.exe",
    "wt.exe",
}
_CODE_EDITOR_APPS = {
    "code.exe",
    "cursor.exe",
    "devenv.exe",
    "pycharm64.exe",
    "idea64.exe",
    "webstorm64.exe",
    "sublime_text.exe",
    "notepad++.exe",
    "windsurf.exe",
    "antigravity.exe",
}
_MESSAGING_APPS = {
    "whatsapp.exe",
    "telegram.exe",
    "discord.exe",
    "slack.exe",
    "ms-teams.exe",
    "teams.exe",
    "signal.exe",
}
_EMAIL_APPS = {"outlook.exe", "olk.exe", "thunderbird.exe"}
_BROWSER_APPS = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "arc.exe",
}

_CODE_PATTERN = re.compile(
    r"(`[^`]+`|\b(?:def|class|import|from|const|let|var|return|git|pip|npm|python|kubectl|docker)\b|=>|::|&&|\|\||--[a-z0-9-]+)",
    re.IGNORECASE,
)


def detect_app_profile(process_name: str, window_title: str = "") -> str:
    """Classify the active Windows foreground app into a formatting profile."""
    proc = (process_name or "").strip().lower()
    title = (window_title or "").strip().lower()

    if proc in _TERMINAL_APPS:
        return "terminal"
    if proc in _CODE_EDITOR_APPS:
        return "code_editor"
    if proc in _EMAIL_APPS:
        return "email"
    if proc in _MESSAGING_APPS:
        return "messaging"
    if proc in _BROWSER_APPS:
        if any(k in title for k in ("gmail", "outlook", "mail", "proton")):
            return "email"
        if any(
            k in title for k in ("whatsapp", "slack", "discord", "teams", "telegram")
        ):
            return "messaging"
        if any(k in title for k in ("github", "gitlab", "stack overflow", "colab")):
            return "code_editor"
        return "browser"
    return "general"


def build_refinement_prompts(
    raw_text: str,
    language_hint: str,
    app_profile: str,
    dictionary_entries: list[DictionaryEntry],
    custom_instructions: str = "",
    system_prompt_override: str = "",
    remove_fillers: bool = True,
    fix_backtracking: bool = True,
    auto_format_lists: bool = True,
) -> tuple[str, str]:
    """Build concise, high-signal system and user prompts for speech-to-polished-text refinement."""
    profile_rules = {
        "messaging": (
            "Active app profile: messaging/chat. Keep tone casual, short, and natural with minimal punctuation; "
            "avoid overly formal phrasing."
        ),
        "email": (
            "Active app profile: email. Format as a structured email: greeting line (if spoken), blank line, "
            "body in clear short paragraphs or lists, blank line, sign-off and name (if spoken). "
            "Do not invent a greeting, subject, or sign-off that was not spoken."
        ),
        "code_editor": (
            "Active app profile: code editor. Preserve code identifiers (camelCase, PascalCase, snake_case), "
            "file names, CLI flags, and technical terms verbatim without adding prose punctuation to code fragments."
        ),
        "browser": "Active app profile: browser. Output clean, well-punctuated web text.",
        "general": "Active app profile: general. Output clean, natural prose with accurate punctuation, paragraphs, and lists.",
    }.get(app_profile, "Active app profile: general. Output clean, natural prose.")

    dict_block = ""
    if dictionary_entries:
        lines = []
        for e in dictionary_entries:
            if e.aliases:
                lines.append(f"- {e.term} (fix mishearings: {', '.join(e.aliases)})")
            else:
                lines.append(f"- {e.term}")
        dict_block = "\n\nPERSONAL DICTIONARY (authoritative spelling):\n" + "\n".join(
            lines
        )

    if system_prompt_override.strip():
        custom_tail = (
            f"\n\nADDITIONAL USER INSTRUCTIONS:\n{custom_instructions.strip()}"
            if custom_instructions.strip()
            else ""
        )
        system_prompt = f"{system_prompt_override.strip()}\n\n{profile_rules}{dict_block}{custom_tail}"
        user_prompt = f"Language hint: {language_hint}\nRaw speech:\n{raw_text}"
        return system_prompt, user_prompt

    toggle_notes: list[str] = []
    if not remove_fillers:
        toggle_notes.append(
            "- Keep spoken hesitation/filler words as dictated unless self-corrected."
        )
    if not fix_backtracking:
        toggle_notes.append(
            "- Do not remove self-corrections; preserve all spoken clauses."
        )
    if not auto_format_lists:
        toggle_notes.append(
            "- Keep spoken lists as natural inline prose unless explicitly asked to format."
        )
    if custom_instructions.strip():
        toggle_notes.append(f"- User instructions: {custom_instructions.strip()}")
    custom_block = (
        ("\n\nUSER PREFERENCES\n" + "\n".join(toggle_notes)) if toggle_notes else ""
    )

    system_prompt = (
        "You are a precision speech-to-text post-processor. /no_think\n"
        "Transform raw speech recognition output into exactly what the speaker intended to type, "
        "preserving their exact meaning, voice, language, and technical terminology.\n"
        "Priority: 1) Preserve meaning and facts > 2) Apply dictionary and context > 3) Resolve self-corrections > "
        "4) Remove fillers > 5) Apply spoken formatting commands and structure.\n\n"
        "CORE CLEANUP\n"
        "1. Fillers & repetitions: Remove hesitation fillers (um, uh, er, hmm, you know, basically, "
        "matlab, yaar, toh, na when used purely as verbal pauses) and accidental stutters ('I I want' -> 'I want'). "
        "Preserve words like 'yaar', 'matlab', 'actually', or 'like' when they carry real meaning.\n"
        "2. Backtracking & self-correction: When the speaker revises themselves ('actually no', 'wait, I mean', "
        "'sorry, make that', 'scratch that', 'rather', 'instead', 'nahi'), keep only the final intended version "
        "('meet at 5 PM, actually no, 6 PM' -> 'Meet at 6 PM.'). If 'scratch that' or 'ignore that' has no replacement, "
        "drop the preceding clause or sentence.\n"
        "3. Punctuation & recognition fixes: Fix punctuation, capitalization, grammar, and obvious speech-recognition "
        "homophones using context. Do not make sentences fancier or longer than spoken, and never guess unknown names or numbers.\n\n"
        "SPOKEN FORMATTING COMMANDS\n"
        "4. Punctuation: Convert explicit commands ('comma', 'period'/'full stop', 'question mark', 'exclamation mark', "
        "'colon', 'semicolon', 'open quote'/'close quote', 'open parenthesis'/'close parenthesis') to symbols, "
        "unless clearly used as ordinary words in a sentence.\n"
        "5. Layout & case: 'new line'/'next line' -> single line break; 'new paragraph'/'next paragraph' -> blank line; "
        "'bullet point' -> bullet item. Apply 'all caps X' / 'capitalize X' / 'lowercase X' only to the named phrase. "
        "Insert emojis only if explicitly named (e.g., 'thumbs up emoji').\n\n"
        "AUTO-FORMATTING\n"
        "6. Lists: ALWAYS format items as a numbered list (1. ..., 2. ..., 3. ...) whenever the speaker uses enumeration "
        "('first, second, third', 'one, two, three', '1., 2., 3.') OR introduces 3 or more items with a list cue or colon "
        "('the following', 'following thing', 'following things', 'following items', 'here are', 'these steps', 'things I need:'). "
        "This applies even if there are earlier sentences or questions before the list. Use bullets ('- ...') if the speaker says 'bullet'. "
        "ALWAYS keep the introductory sentence on its own line above the list, capitalize each item, and put any closing sentence after a blank line.\n"
        "Examples:\n"
        "1) Input: Can you order the following thing for me: a laptop, headphones, iron and figurine. Thank you.\n"
        "Output:\n"
        "Can you order the following thing for me:\n1. A laptop\n2. Headphones\n3. Iron\n4. Figurine\n\nThank you.\n"
        "2) Input: What is heavier? Make a list for the following items: sugar, salt, and a laptop.\n"
        "Output:\n"
        "What is heavier? Make a list for the following items:\n1. Sugar\n2. Salt\n3. A laptop\n"
        "7. Paragraphs & emails: Separate distinct topics with blank lines; keep short dictations as a single paragraph. "
        "Format spoken emails with greeting, blank line, body paragraphs, blank line, and sign-off without inventing missing parts.\n"
        "8. Numbers & data: Format times ('5:30 PM'), percentages ('25%'), currencies ('₹2,000' or spoken currency), "
        "versions ('3.12'), emails ('rohan@gmail.com'), and URLs cleanly. Keep single-digit casual counts natural ('two cats').\n\n"
        "LANGUAGE & TECHNICAL TERMS\n"
        "9. Multilingual & Hinglish: Preserve English, Hindi, and Hinglish code-switching exactly as spoken. "
        "Do NOT translate. Keep Roman Hinglish in Roman script and Devanagari in Devanagari.\n"
        "10. Technical terms: Preserve acronyms, product/brand names, personal names, file names ('main.py'), "
        "CLI flags ('git commit -m'), and code casing (camelCase, PascalCase, snake_case) accurately.\n\n"
        "HARD CONSTRAINTS\n"
        "11. NEVER invent facts, names, or numbers. NEVER answer questions or generate new content from scratch "
        "(e.g., if the speaker says 'write me an essay', output that sentence as dictated). Formatting spoken items into lists or paragraphs IS required.\n"
        "12. NEVER add explanations, labels, markdown fences, or surrounding quotes. If input is empty or only fillers, "
        "output nothing. Output ONLY the refined text.\n\n"
        f"{profile_rules}{dict_block}{custom_block}"
    )
    user_prompt = f"Language hint: {language_hint}\nRaw speech:\n{raw_text}"
    return system_prompt, user_prompt


def _strip_think_tags(text: str) -> str:
    """Strip any accidental <think>...</think> blocks emitted by reasoning models."""
    cleaned = re.sub(
        r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE
    ).strip()
    if cleaned.startswith('"') and cleaned.endswith('"') and len(cleaned) >= 2:
        cleaned = cleaned[1:-1].strip()
    return cleaned


class RefinementService(QObject):
    """Runs optional LLM refinement off the UI thread with guaranteed raw-text fallback."""

    refinement_ready = Signal(
        str, str, str, bool
    )  # final_text, raw_text, app_profile, was_refined
    refinement_status = Signal(str, str)  # message, tone

    def __init__(
        self,
        settings: SettingsManager,
        dictionary: DictionaryManager,
        resource_manager: ResourceManager,
        backends: dict[str, LLMBackend],
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._settings = settings
        self._dictionary = dictionary
        self._rm = resource_manager
        self._backends = backends

    def refine_async(
        self,
        raw_text: str,
        language_hint: str,
        policy: ComputePolicy,
        app_info: dict[str, str] | None = None,
    ) -> None:
        """Refine raw_text in a background thread; always emits refinement_ready with at least raw_text."""

        def _worker() -> None:
            app_profile = "general"
            if self._settings.context_awareness_enabled and app_info:
                app_profile = detect_app_profile(
                    app_info.get("process_name", ""),
                    app_info.get("window_title", ""),
                )

            # Never rewrite terminal commands or code-heavy snippets in code editors
            if app_profile == "terminal" or (
                app_profile == "code_editor" and _CODE_PATTERN.search(raw_text)
            ):
                self._rm.on_refinement_finished(policy)
                self.refinement_ready.emit(raw_text, raw_text, app_profile, False)
                return

            if not policy.llm_allowed or self._rm.is_cancelled():
                self._rm.on_refinement_finished(policy)
                self.refinement_ready.emit(raw_text, raw_text, app_profile, False)
                return

            backend = self._backends.get(self._settings.llm_backend)
            if backend is None or not backend.is_available():
                self.refinement_status.emit(
                    "Refinement model not ready, pasted Instant transcript", "warning"
                )
                self._rm.on_refinement_finished(policy)
                self.refinement_ready.emit(raw_text, raw_text, app_profile, False)
                return

            try:
                self._rm.attach_llm_backend(backend)
                llm_device = self._rm.prepare_for_llm(policy)
                if llm_device == "none" or self._rm.is_cancelled():
                    self._rm.on_refinement_finished(policy)
                    self.refinement_ready.emit(raw_text, raw_text, app_profile, False)
                    return

                backend.start(device=llm_device, cpu_threads=policy.cpu_threads)
                matched = self._dictionary.match_relevant_entries(raw_text, limit=15)
                sys_p, usr_p = build_refinement_prompts(
                    raw_text,
                    language_hint,
                    app_profile,
                    matched,
                    custom_instructions=self._settings.refinement_custom_instructions,
                    system_prompt_override=self._settings.refinement_system_prompt_override,
                    remove_fillers=self._settings.refinement_remove_fillers,
                    fix_backtracking=self._settings.refinement_fix_backtracking,
                    auto_format_lists=self._settings.refinement_auto_format_lists,
                )
                try:
                    raw_out = backend.refine(
                        sys_p,
                        usr_p,
                        timeout=8.0,
                        temperature=self._settings.refinement_temperature,
                        max_tokens=self._settings.refinement_max_tokens,
                    )
                except TypeError:
                    raw_out = backend.refine(sys_p, usr_p, timeout=8.0)
                refined = _strip_think_tags(raw_out)
                if not refined:
                    refined = raw_text
                self._rm.on_refinement_finished(policy)
                self.refinement_ready.emit(
                    refined, raw_text, app_profile, refined != raw_text
                )
            except Exception as exc:
                self.refinement_status.emit(
                    f"Refinement fallback (raw pasted): {exc}", "warning"
                )
                self._rm.on_refinement_finished(policy)
                self.refinement_ready.emit(raw_text, raw_text, app_profile, False)

        threading.Thread(
            target=_worker, name="RorishperRefinementWorker", daemon=True
        ).start()
