"""Capture fresh held-out utterances for the offline Vulkan vocabulary study."""

import argparse
import asyncio
from pathlib import Path

from . import speech_benchmark as bench
from .benchmark_recording import select_recorder
from .version import add_version_argument

FRESH_PHRASES = bench.VALIDATION_PHRASES[:12] + (
    "Please ring the bell twice.",
    "Do not start my Amtrak switcher.",
    "Do not increase the speed.",
    "Lower the momentum.",
    "Select my Amtrak switcher.",
    "Fire up Biden.",
    "The locomotive has a brass bell.",
    "I was reading a book about trains.",
)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_version_argument(parser)
    parser.add_argument("-corpus", "--corpus", type=Path, required=True)
    parser.add_argument(
        "-condition", "--condition", choices=("quiet", "layout-noise"), default="layout-noise"
    )
    parser.add_argument("-input-device", "--input-device")
    args = parser.parse_args(argv)
    try:
        recorder, kind = select_recorder("auto", args.input_device)
        print(
            "Record all 20 phrases naturally at the usual distance. These never control a layout."
        )
        entries = asyncio.run(
            bench.record_corpus(
                args.corpus,
                phrases=FRESH_PHRASES,
                recorder=recorder,
                metadata=dict(
                    condition=args.condition,
                    recorder=kind,
                    input_device=args.input_device or "default",
                    phrase_set="vocabulary-held-out-v1",
                ),
            )
        )
        if len(entries) != len(FRESH_PHRASES):
            print(
                "Partial corpus retained; automatic replay skipped. Record all 20 for validation."
            )
            return 2
        return 0
    except (KeyboardInterrupt, EOFError):
        print("Recording stopped; saved samples remain on disk.")
        return 130
    except Exception as exc:
        print(f"Recording failed: {type(exc).__name__}")
        return 1
