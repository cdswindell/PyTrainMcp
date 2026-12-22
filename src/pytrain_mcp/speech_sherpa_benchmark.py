"""Offline Sherpa-ONNX study for Steam Deck; no layout or microphone access."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import statistics
import time
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from . import speech_benchmark as bench
from .speech_models import ensure_model
from .speech_sherpa import MODEL, SherpaRecognizer, pcm_samples


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


def run(args):
    if args.final_validation:
        from .speech_final_validation import load_corpus

        samples = load_corpus(args.corpus)
    else:
        samples = bench.load_corpus(args.corpus)
    for sample in samples:
        pcm_samples(sample["audio"])
    output = args.output
    if output.exists():
        raise ValueError("Choose a new output report.")
    started = time.perf_counter()
    recognizer = SherpaRecognizer(
        args.model_dir,
        threads=args.threads,
        chunk_ms=args.chunk_ms,
        tail_ms=args.tail_ms,
        decoding_method=args.decoding_method,
        hotwords_file=args.hotwords_file,
        hotwords_score=args.hotwords_score,
    )
    initialization_seconds = time.perf_counter() - started
    warmup = asdict(recognizer.recognize(samples[0]["audio"]))
    trials = [(repeat, sample) for repeat in range(1, args.repeats + 1) for sample in samples]
    random.Random(0).shuffle(trials)
    rows = []
    for repeat, sample in trials:
        result = recognizer.recognize(sample["audio"], paced=args.mode == "paced")
        errors, words = bench.word_errors(sample["expected"], result.text)
        rows.append(
            dict(
                file=sample["file"],
                repeat=repeat,
                kind=sample.get("kind", "speech"),
                **asdict(result),
                word_errors=errors,
                reference_words=words,
                exact_match=bench._words(sample["expected"]) == bench._words(result.text),
            )
        )
    speech = [row for row in rows if row["kind"] == "speech"]
    nonspeech = [row for row in rows if row["kind"] != "speech"]
    latencies = [row["release_seconds"] if args.mode == "paced" else row["seconds"] for row in rows]
    peak_rss_kib = None
    if platform.system() == "Linux":
        import resource

        peak_rss_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = dict(
        version=1,
        backend="sherpa-onnx",
        model=MODEL.provenance(),
        settings=dict(
            provider="cpu",
            mode=args.mode,
            threads=args.threads,
            chunk_ms=args.chunk_ms,
            tail_ms=args.tail_ms,
            decoding_method=args.decoding_method,
            hotwords_sha256=recognizer.hotwords_sha256,
            hotwords_score=args.hotwords_score,
            seed=0,
            repeats=args.repeats,
        ),
        host=dict(
            system=platform.system(),
            machine=platform.machine(),
            python=platform.python_version(),
            cpu_count=os.cpu_count(),
        ),
        packages={"sherpa-onnx": version("sherpa-onnx")},
        peak_process_rss_kib=peak_rss_kib,
        initialization_seconds=initialization_seconds,
        warmup=warmup,
        corpus=[{k: v for k, v in s.items() if k != "audio"} for s in samples],
        trials=rows,
        summary=dict(
            count=len(rows),
            latency_type="release-to-final" if args.mode == "paced" else "unpaced-decode",
            median_seconds=statistics.median(latencies),
            p95_seconds=percentile(latencies, 0.95),
            speech_exact_fraction=sum(row["exact_match"] for row in speech) / len(speech)
            if speech
            else None,
            speech_word_error_rate=sum(row["word_errors"] for row in speech)
            / max(1, sum(row["reference_words"] for row in speech)),
            nonspeech_trials=len(nonspeech),
            nonspeech_nonempty=sum(bool(row["text"].strip()) for row in nonspeech),
        ),
    )
    bench._private_write(output, bench._json_bytes(report))
    print(json.dumps(report["summary"], indent=2))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Explicitly provision and verify model assets")
    prepare.add_argument("--model-dir", required=True, type=Path)
    replay = commands.add_parser("run", help="Replay a saved corpus without layout control")
    replay.add_argument("--model-dir", required=True, type=Path)
    replay.add_argument("--corpus", required=True, type=Path)
    replay.add_argument("--output", required=True, type=Path)
    replay.add_argument("--mode", choices=("unpaced", "paced"), default="unpaced")
    replay.add_argument("--threads", type=int, choices=range(1, 9), default=2)
    replay.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    replay.add_argument("--chunk-ms", type=int, default=40)
    replay.add_argument("--tail-ms", type=int, default=300)
    replay.add_argument(
        "--decoding-method",
        choices=("greedy_search", "modified_beam_search"),
        default="greedy_search",
    )
    replay.add_argument("--hotwords-file", type=Path)
    replay.add_argument("--hotwords-score", type=float, default=1.5)
    replay.add_argument("--final-validation", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            ensure_model(MODEL, args.model_dir)
            print("Verified model cache.")
        else:
            run(args)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Study failed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
