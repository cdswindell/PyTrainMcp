"""Explicit speech and no-speech captures for the final offline Deck check."""

import argparse
import asyncio
import json
from pathlib import Path

from . import speech_benchmark as bench
from .benchmark_recording import select_recorder
from .version import add_version_argument

SPEECH = (
    "Sound the horn.",
    "Please sound the horn.",
    "Blow the horn once.",
    "Blow the horn twice.",
    "Blow the whistle once.",
    "Blow the whistle twice.",
    "Please blow the whistle twice.",
    "Do not sound the horn.",
    "Do not blow the horn.",
    "Do not blow the whistle.",
    "Do not ring the bell.",
    "That train has a loud horn.",
)
NO_SPEECH = (
    "Remain silent for about 3 seconds, holding the Deck normally.",
    "Remain silent for about 6 seconds, holding the Deck normally.",
    "Remain silent for about 3 seconds with normal button/handling sounds.",
    "Remain silent for about 6 seconds with the current room/layout background sounds.",
)
MARKER = "[no speech]"


def load_corpus(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest.get("study") != "final-horn-v1":
        raise bench.VoiceError("Expected a final-horn-v1 corpus.")
    entries = {e["file"]: e for e in manifest["samples"]}
    result = bench.load_corpus(folder)
    for sample in result:
        entry = entries[sample["file"]]
        kind = entry.get("kind")
        if kind not in ("speech", "silence", "noise"):
            raise bench.VoiceError("Unknown final-validation sample kind.")
        if kind != "speech":
            if sample["expected"] != MARKER:
                raise bench.VoiceError("No-speech samples must have the explicit marker.")
            sample["expected"] = ""
        sample["kind"] = kind
    return result


async def record(
    folder, condition, recorder, kind, read_line=bench.read_terminal_line, *, resume=False
):
    entries = []
    cases = [(text, "speech", text) for text in SPEECH]
    cases += [(text, "silence" if condition == "quiet" else "noise", MARKER) for text in NO_SPEECH]
    if resume:
        load_corpus(folder)  # Validate all existing WAVs and explicit no-speech markers.
        manifest = json.loads((folder / "manifest.json").read_text())
        entries = manifest["samples"]
        if manifest["capture"]["condition"] != condition or len(entries) > len(cases):
            raise bench.VoiceError("Resume corpus condition or length does not match.")
        for index, entry in enumerate(entries, 1):
            _, sample_kind, expected = cases[index - 1]
            if entry != dict(file=f"{index:02d}.wav", expected=expected, kind=sample_kind):
                raise bench.VoiceError("Resume corpus does not match the expected phrase sequence.")
        print(f"Resuming after {len(entries)} saved captures; files will not be overwritten.")
    else:
        folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    for index, (instruction, sample_kind, expected) in enumerate(cases, 1):
        if index <= len(entries):
            continue
        label = "SAY" if sample_kind == "speech" else "DO NOT SPEAK OR READ THIS ALOUD"
        answer = await read_line(
            f"\n{index}/{len(cases)} {label}: {instruction}\nEnter to record (q quits): "
        )
        if answer.strip().lower() in ("q", "quit"):
            break
        if answer.strip():
            raise bench.VoiceError("Use Enter to record or q to finish.")
        allow_silence = getattr(recorder, "allow_silence", False)
        try:
            recorder.allow_silence = sample_kind != "speech"
            audio = await recorder.capture(lambda: read_line("Recording; Enter to stop: "))
            bench._validate_wav(audio)
        finally:
            recorder.allow_silence = allow_silence
        name = f"{index:02d}.wav"
        bench._private_write(folder / name, audio)
        entries.append(dict(file=name, expected=expected, kind=sample_kind))
        manifest = dict(
            version=1,
            study="final-horn-v1",
            samples=entries,
            capture=dict(
                condition=condition,
                recorder=kind,
                input_device="default",
                phrase_set="final-horn-v1",
            ),
        )
        temporary = folder / ".manifest.tmp"
        bench._private_write(temporary, bench._json_bytes(manifest))
        temporary.replace(folder / "manifest.json")
        print(f"Saved {name}")
    return len(entries) == len(cases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_version_argument(parser)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--condition", choices=("quiet", "layout-noise"), required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    try:
        recorder, kind = select_recorder("auto")
        complete = asyncio.run(
            record(args.corpus, args.condition, recorder, kind, resume=args.resume)
        )
        if not complete:
            print("Partial corpus retained; automatic replay skipped.")
        return 0 if complete else 2
    except (KeyboardInterrupt, EOFError):
        print("Stopped; saved samples retained.")
        return 130
    except Exception as exc:
        detail = str(exc) if isinstance(exc, bench.VoiceError) else type(exc).__name__
        print(f"Final validation failed: {detail}")
        print(f"Saved captures remain in {args.corpus}. Resume with --resume.")
        return 1
