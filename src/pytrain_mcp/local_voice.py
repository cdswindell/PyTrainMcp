"""Warm local transcription, opt-in configuration, and no-speech annotation rejection."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from .ai import AIError
from .native import _run_daemon
from .speech_models import GGML_SMALL_EN, invalid_files
from .voice import _validate_wav, _wav
from .whisper_local import Server, check_binary, read_prompt
from .whisper_prompt import WhisperPromptTokenizer

log = logging.getLogger(__name__)

WHISPER_REVISION = "96ec4d9823e9d0211944172da35f9f29134af990"


def speech_text(text):
    """Reject exact observed no-speech annotations; never repair commands/negations."""
    if not isinstance(text, str):
        raise AIError("Invalid local transcription response.")
    text = text.strip()
    annotation = r"(?:\[blank_audio\]|\(keyboard clicking\))"
    if not text or re.fullmatch(rf"(?:{annotation}\s*)+", text, re.IGNORECASE):
        return ""
    # Mixed/unknown annotation-bearing output is ambiguous: never turn it into a command.
    if any(character in text for character in "[]()"):
        raise AIError("Uncertain speech/annotation output discarded. Please repeat the command.")
    if len(text) > 4000:
        raise AIError("Oversized transcription discarded.")
    return text


def _word_counts(words):
    counts = Counter()
    for word, count in words.items() if isinstance(words, Mapping) else ((w, 1) for w in words):
        if (
            isinstance(word, str)
            and any(c.isalpha() for c in word)
            and not any(c.isspace() or ord(c) < 32 for c in word)
        ):
            normalized = word.casefold().strip(".,;:!?")
            counts[normalized] = (
                counts[normalized] + count
                if isinstance(words, Mapping) and type(count) is int and count > 0
                else 1
            )
    return counts


def roster_hint(base, words, *, warn=True, tokenizer=None):
    """Pack unique road-name words by frequency, respecting native token and byte budgets."""
    present = {word.casefold() for word in re.findall(r"[\w&/-]+", base)}
    counts = _word_counts(words)
    candidates = sorted(
        (word for word in counts if word and word not in present),
        key=lambda word: (-counts[word], word),
    )
    if tokenizer is not None and tokenizer.count(base) > tokenizer.budget:
        raise AIError("Base railway vocabulary exceeds Whisper's prompt token budget.")
    hint = base
    used = 0
    included = []
    for word in candidates if tokenizer is not None else candidates[:64]:
        separator = ", " if tokenizer is None else " "
        addition = ("\nRoster vocabulary: " if used == 0 else separator) + word
        if len((hint + addition).encode("utf-8")) > 2048:
            continue
        if tokenizer is not None and tokenizer.count(hint + addition) > tokenizer.budget:
            continue
        hint += addition
        used += 1
        included.append(word)
    if warn:
        selected = set(included)
        log.debug("Additional roster words available: %s", ", ".join(candidates))
        log.debug("Additional roster words included: %s", ", ".join(included))
        log.debug(
            "Additional roster words omitted: %s",
            ", ".join(word for word in candidates if word not in selected),
        )
    if warn and used < len(candidates) and tokenizer is not None:
        log.warning(
            "Roster speech hint shortened: %d of %d additional words included; "
            "%d of %d Whisper tokens used by the complete hint.",
            used,
            len(candidates),
            tokenizer.count(hint),
            tokenizer.budget,
        )
    elif warn and used < len(candidates):
        log.warning(
            "Roster speech context shortened: %d of %d additional unique words.",
            used,
            len(candidates),
        )
    return hint


@dataclass(frozen=True)
class LocalVoiceConfig:
    native_dir: Path
    model_dir: Path
    vocabulary_file: Path
    roster_vocabulary: bool = True
    cloud_env_file: Path | None = None
    cloud_model: str | None = None
    backend: str = "vulkan"

    @classmethod
    def read(cls, path):
        path = Path(path).expanduser().resolve()
        with path.open("rb") as stream:
            raw = stream.read(8193)
        if len(raw) > 8192:
            raise AIError("Local voice configuration is too large.")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("enabled") is not True:
            raise AIError("Local voice is not explicitly enabled in its configuration.")
        paths = []
        for key in ("native_dir", "model_dir", "vocabulary_file"):
            value = data.get(key)
            if not isinstance(value, str) or not value.strip():
                raise AIError(f"Local voice configuration requires {key}.")
            candidate = Path(value).expanduser()
            paths.append((path.parent / candidate).resolve())
        enabled = data.get("roster_vocabulary", True)
        if type(enabled) is not bool:
            raise AIError("roster_vocabulary must be true or false.")
        env_file = data.get("cloud_env_file")
        if env_file is not None and (not isinstance(env_file, str) or not env_file.strip()):
            raise AIError("cloud_env_file must name an explicit .env file.")
        env_path = (path.parent / Path(env_file).expanduser()).resolve() if env_file else None
        model = data.get("cloud_model")
        if model is not None and (not isinstance(model, str) or not model.strip()):
            raise AIError("cloud_model must be a nonempty model name.")
        backend = data.get("backend", "vulkan")
        if backend not in ("vulkan", "metal"):
            raise AIError("Local voice backend must be vulkan or metal.")
        return cls(
            *paths,
            roster_vocabulary=enabled,
            cloud_env_file=env_path,
            cloud_model=model,
            backend=backend,
        )


class LocalWhisperTranscriber:
    """One model/server per feature lifetime; no download or cloud fallback."""

    def __init__(self, config, *, words_provider=None):
        self._words_provider = words_provider
        self._base_hint = ""
        self.last_hint = ""
        self._hint_vocabulary = None
        self._prompt_tokenizer = None
        self.config = config
        self._closing = Event()
        self._folder = None
        self._server = None
        self._lock = asyncio.Lock()

    def _hint(self):
        if not self.config.roster_vocabulary:
            self.last_hint = roster_hint(
                self._base_hint, (), warn=False, tokenizer=self._prompt_tokenizer
            )
            return self.last_hint
        provider = self._words_provider
        if provider is None:
            from pytrain.db.component_state import ComponentState

            frequencies = getattr(ComponentState, "road_name_words_count", None)
            unique_words = getattr(ComponentState, "road_name_words", None)
            if frequencies is not None:

                def provider():
                    counts = frequencies()
                    return dict.fromkeys(unique_words(), 1) | counts if unique_words else counts
            else:
                provider = unique_words
            if provider is None:
                raise AIError("Roster vocabulary requires PyTrain/nogpio 2.20.2 or newer.")
        supplied = provider()
        words = _word_counts(supplied)
        vocabulary = (self._base_hint, tuple(sorted(words.items())), self._prompt_tokenizer)
        if vocabulary == self._hint_vocabulary:
            return self.last_hint
        self.last_hint = roster_hint(
            self._base_hint,
            words,
            warn=vocabulary != self._hint_vocabulary,
            tokenizer=self._prompt_tokenizer,
        )
        self._hint_vocabulary = vocabulary
        return self.last_hint

    async def start(self):
        if self.config.backend == "metal" and sys.platform != "darwin":
            raise AIError("The Metal speech backend requires macOS.")

        def open_server():
            if invalid_files(GGML_SMALL_EN, self.config.model_dir):
                raise AIError("Local small.en model is missing or corrupt; provision it first.")
            binary, build = check_binary(self.config.native_dir)
            if build.get("revision") != WHISPER_REVISION:
                raise AIError("Unsupported whisper.cpp revision; use the pinned voice build.")
            if build.get("gpu_backend", "Vulkan").casefold() != self.config.backend:
                raise AIError("Native speech build does not match the configured backend.")
            self._prompt_tokenizer = WhisperPromptTokenizer(
                self.config.model_dir / GGML_SMALL_EN.weights_file
            )
            self._base_hint = read_prompt(self.config.vocabulary_file)
            hint = self._hint()
            if self._closing.is_set():
                raise AIError("Voice startup cancelled.")
            self._folder = tempfile.TemporaryDirectory(prefix="pycab-voice-")
            folder = Path(self._folder.name)
            self._server = Server(
                binary,
                self.config.model_dir / GGML_SMALL_EN.weights_file,
                self.config.backend,
                folder / "native.log",
                folder,
                beam_size=5,
                initial_prompt=hint,
            )
            try:
                self._server.__enter__()
                if self._closing.is_set():
                    raise AIError("Voice startup cancelled.")
                self._server.request(
                    _wav(b"\0\0" * 16000)
                )  # Warm shaders/decoder; no interpretation.
            except BaseException:
                self._server.__exit__(None, None, None)
                self._folder.cleanup()
                raise

        await _run_daemon(open_server, 200)

    async def transcribe(self, audio):
        _validate_wav(audio)
        async with self._lock:
            if self._server is None or self._server.process.poll() is not None:
                raise AIError("Local speech server is unavailable.")
            hint = await _run_daemon(self._hint, 5)
            self._server.initial_prompt = hint
            text = await _run_daemon(lambda: self._server.request(audio), 125)
            # Native logs contain request metadata; discard them after each serialized request.
            self._server.stream.seek(0)
            self._server.stream.truncate(0)
            return speech_text(text)

    def cancel_startup(self):
        self._closing.set()
        server = self._server
        if server is not None and server.process is not None and server.process.poll() is None:
            server.process.terminate()

    async def aclose(self):
        self.cancel_startup()
        if self._server is not None:
            await _run_daemon(lambda: self._server.__exit__(None, None, None), 12)
        if self._folder is not None:
            self._folder.cleanup()
        self._server = None
        self._folder = None
