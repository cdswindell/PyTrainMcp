"""Explicit microphone capture -> transcription -> the existing chat/control path."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import time
import wave
from array import array
from pathlib import Path
from typing import Protocol

from . import chat
from .__main__ import _timeout
from .ai import AIError
from .ai.providers.openai import DEFAULT_MODEL, _failure_detail
from .interfaces import Transcriber

DEFAULT_TRANSCRIPTION_MODEL = "gpt-transcribe"
SAMPLE_RATE = 16000
MAX_AUDIO_BYTES = 4 * 1024 * 1024


class VoiceError(AIError):
    """Credential-safe voice diagnostic; no command should be submitted."""


class Recorder(Protocol):
    async def capture(self, stop) -> bytes: ...


def _wav(pcm: bytes) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(SAMPLE_RATE)
        stream.writeframes(pcm)
    return output.getvalue()


def _validate_wav(audio: bytes) -> None:
    if not isinstance(audio, bytes) or not 44 < len(audio) <= MAX_AUDIO_BYTES:
        raise VoiceError("Audio is empty or too large; no transcription was requested.")
    try:
        with wave.open(io.BytesIO(audio), "rb") as stream:
            valid = (
                stream.getnchannels() == 1
                and stream.getsampwidth() == 2
                and stream.getframerate() == SAMPLE_RATE
                and stream.getnframes() > 0
            )
            pcm = stream.readframes(stream.getnframes())
            valid = valid and len(pcm) == stream.getnframes() * 2
    except (wave.Error, EOFError):
        valid = False
    if not valid:
        raise VoiceError("Audio capture was incomplete or invalid; no transcription was requested.")


async def read_terminal_line(prompt: str) -> str:
    """Unix terminal input without a blocked executor thread during cancellation."""
    if not sys.stdin.isatty():
        raise VoiceError("Voice capture requires an interactive terminal.")
    print(prompt, end="", flush=True)
    loop = asyncio.get_running_loop()
    ready = loop.create_future()
    fd = sys.stdin.fileno()

    data = bytearray()

    def readable():
        if ready.done():
            return
        try:
            byte = os.read(fd, 1)
            if not byte:
                ready.set_exception(EOFError())
            elif byte == b"\n":
                ready.set_result(bytes(data).decode(sys.stdin.encoding or "utf-8"))
            elif len(data) >= 4000:
                ready.set_exception(VoiceError("Terminal input is too long."))
            else:
                data.extend(byte)
        except (OSError, UnicodeError):
            ready.set_exception(VoiceError("Could not read terminal input."))

    loop.add_reader(fd, readable)
    try:
        return await ready
    finally:
        loop.remove_reader(fd)


class SoundDeviceRecorder:
    def __init__(
        self, *, max_seconds: float = 20, device=None, stream_factory=None, allow_silence=False
    ):
        self.allow_silence = allow_silence
        if not 1 <= max_seconds <= 60:
            raise ValueError("Capture duration must be between 1 and 60 seconds.")
        self.max_seconds = max_seconds
        self.device = device
        self.stream_factory = stream_factory

    async def capture(self, stop) -> bytes:
        factory = self.stream_factory
        if factory is None:
            try:
                import sounddevice
            except (ImportError, OSError):
                raise VoiceError(
                    "Microphone support requires requirements-voice.txt and PortAudio."
                ) from None
            factory = sounddevice.RawInputStream
        chunks = []
        count = 0
        failed = False
        max_bytes = int(self.max_seconds * SAMPLE_RATE) * 2

        def collect(data, frames, _timing, status):
            nonlocal count, failed
            chunk = bytes(data)
            if status or len(chunk) != frames * 2 or count + len(chunk) > max_bytes:
                failed = True
                return
            if not failed:
                chunks.append(chunk)
                count += len(chunk)

        try:
            with factory(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=1600,
                device=self.device,
                callback=collect,
            ):
                try:
                    stop_text = await asyncio.wait_for(stop(), timeout=self.max_seconds)
                    if stop_text.strip():
                        raise VoiceError("Recording cancelled; no audio was sent.")
                except TimeoutError:
                    raise VoiceError(
                        "Recording limit reached; audio discarded. Use a shorter command."
                    ) from None
        except (VoiceError, EOFError, asyncio.CancelledError):
            raise
        except Exception:
            raise VoiceError(
                "Microphone unavailable. Check the input device and OS microphone permission."
            ) from None
        if failed:
            raise VoiceError("Audio overflow or capture error; the utterance was discarded.")
        pcm = b"".join(chunks)
        samples = array("h", pcm)
        if not samples or (not self.allow_silence and max(abs(value) for value in samples) < 64):
            raise VoiceError("No audible input captured; no audio was sent.")
        return _wav(pcm)


class OpenAITranscriber:
    def __init__(self, *, model=DEFAULT_TRANSCRIPTION_MODEL, timeout=45.0, client=None):
        from pytrain_mcp.http_logging import configure_http_logging

        configure_http_logging()
        self.model = model
        self.timeout = timeout
        self.owns_client = client is None
        if client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError:
                raise VoiceError(
                    "OpenAI speech support requires the voice package extra."
                ) from None
            if not os.environ.get("OPENAI_API_KEY", "").strip():
                raise VoiceError(
                    "Set OPENAI_API_KEY in your environment or .env before voice startup."
                )
            client = AsyncOpenAI(timeout=timeout, max_retries=0)
        self.client = client

    async def check_model(self):
        try:
            await asyncio.wait_for(self.client.models.retrieve(self.model), self.timeout)
        except Exception as exc:
            raise VoiceError(
                f"Transcription model unavailable: {json.dumps(self.model)}. "
                f"{_failure_detail(exc)} Use -transcription-model MODEL. "
                "No layout connection was opened."
            ) from None

    async def transcribe(self, audio: bytes) -> str:
        _validate_wav(audio)
        try:
            response = await asyncio.wait_for(
                self.client.audio.transcriptions.create(
                    model=self.model, file=("utterance.wav", audio, "audio/wav")
                ),
                self.timeout,
            )
        except Exception as exc:
            raise VoiceError(f"Transcription failed. {_failure_detail(exc)}") from None
        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise VoiceError("No usable transcript returned; no command was submitted.")
        return text.strip()

    async def aclose(self):
        if self.owns_client:
            await self.client.close()


class VoiceInput:
    def __init__(
        self,
        recorder: Recorder,
        transcriber: Transcriber,
        *,
        read_line=read_terminal_line,
        report=None,
        clock=time.perf_counter,
    ):
        self.recorder = recorder
        self.transcriber = transcriber
        self.read_line = read_line
        self.report = report
        self.clock = clock

    async def read(self, prompt):
        text = await self.read_line(prompt + "(Enter to record, or type a command) ")
        if text.strip():
            return text
        try:
            started = self.clock()
            audio = await self.recorder.capture(
                lambda: self.read_line("Recording; press Enter to stop: ")
            )
            if self.report:
                self.report("capture", self.clock() - started)
            started = self.clock()
            text = await self.transcriber.transcribe(audio)
            if not isinstance(text, str) or not text.strip() or len(text) > 4000:
                raise VoiceError("No usable transcript returned; no command was submitted.")
            if self.report:
                self.report("transcription", self.clock() - started)
            print("Heard: " + json.dumps(text.strip(), ensure_ascii=False))
            return text.strip()
        except VoiceError as exc:
            print(str(exc), file=sys.stderr)
            return ""


def _capture_seconds(value):
    seconds = _timeout(value)
    if seconds > 60 or seconds < 1:
        raise argparse.ArgumentTypeError("Capture duration must be between 1 and 60 seconds.")
    return seconds


def _voice_options(parser):
    parser.add_argument("-transcription-model", "--transcription-model", metavar="MODEL")
    parser.add_argument(
        "-capture-seconds",
        "--capture-seconds",
        type=_capture_seconds,
        default=20,
        metavar="SECONDS",
        help="Discard recording at this limit (1–60; default 20).",
    )
    parser.add_argument("-input-device", "--input-device", metavar="DEVICE")
    parser.add_argument(
        "-voice-timings",
        "--voice-timings",
        action="store_true",
        help="Show capture, transcription and interpretation/control durations.",
    )


async def _run(args, *, source_launcher=None):
    if args.command is not None:
        return await chat._run(args, source_launcher=source_launcher)
    transcriber = OpenAITranscriber(model=args.transcription_model, timeout=args.ai_timeout)
    try:
        await transcriber.check_model()
        device = args.input_device
        if device is not None and device.isdecimal():
            device = int(device)
        recorder = SoundDeviceRecorder(max_seconds=args.capture_seconds, device=device)

        def report(phase, seconds):
            print(f"Voice timing | {phase}: {seconds:.2f}s", file=sys.stderr)

        timing = report if args.voice_timings else None
        source = VoiceInput(recorder, transcriber, report=timing)

        async def console(options, interpreter, *, set_echo):
            print(
                "Voice sends explicitly recorded utterances to OpenAI for transcription. "
                "Audio stays in memory locally; provider data policies apply. "
                "Press Enter to start/stop recording. "
                + (
                    "Demo controls are simulated."
                    if options.demo
                    else "Live controls are disabled (read-only)."
                    if not options.write
                    else "Every live control requires confirmation."
                    if options.confirm_all
                    else "Speed increases and unknown positive speed changes require confirmation."
                )
            )
            return await chat._console(
                options, interpreter, set_echo=set_echo, read_command=source.read, on_timing=timing
            )

        return await chat._run(
            args,
            source_launcher=source_launcher,
            console=console,
            approval_reader=read_terminal_line,
        )
    finally:
        await transcriber.aclose()


def main(argv=None, *, source_launcher: Path | None = None):
    args = chat._parse_args(argv, prog="pytrain-voice", configure_parser=_voice_options)
    try:
        chat._load_env(source_launcher=source_launcher)
        args.model = args.model or os.environ.get("PYTRAIN_MCP_MODEL") or DEFAULT_MODEL
        args.transcription_model = (
            args.transcription_model
            or os.environ.get("PYTRAIN_MCP_TRANSCRIPTION_MODEL")
            or DEFAULT_TRANSCRIPTION_MODEL
        )
        return asyncio.run(_run(args, source_launcher=source_launcher))
    except KeyboardInterrupt:
        print(
            "Voice cancelled. Check layout state if a live command was in progress.",
            file=sys.stderr,
        )
        return 130
    except AIError as exc:
        print(f"PyTrain voice: {exc}", file=sys.stderr)
    except Exception:
        print("PyTrain voice failed. Check audio, API and MCP configuration.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
