"""Profile CPU small.en transcription while keeping model/decoding fixed."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from . import speech_benchmark as bench
from .speech_models import SMALL_EN, ModelCacheError, ensure_model, invalid_files
from .version import add_version_argument


class ProfiledTranscriber(bench.LocalTranscriber):
    def __init__(self, args, *, clock=time.perf_counter):
        super().__init__(args)
        self.clock = clock
        self.phases = []
        self.encoder_seconds = 0.0
        encode = self.model.encode
        self.original_encode = encode

        def measured_encode(*values, **keywords):
            started = self.clock()
            try:
                return encode(*values, **keywords)
            finally:
                self.encoder_seconds += self.clock() - started

        self.model.encode = measured_encode

    async def transcribe(self, audio):
        self.encoder_seconds = 0.0
        started = self.clock()
        text = await super().transcribe(audio)
        total = self.clock() - started
        self.phases.append(
            dict(
                encoder_seconds=self.encoder_seconds,
                other_seconds=max(0.0, total - self.encoder_seconds),
            )
        )
        return text

    async def aclose(self):
        if self.model is not None:
            self.model.encode = self.original_encode
        self.original_encode = None
        await super().aclose()


def capture_metadata(corpus):
    value = json.loads((corpus / "manifest.json").read_text()).get("capture", {})
    return (
        {
            key: text
            for key, text in value.items()
            if key in {"condition", "recorder", "input_device", "phrase_set"}
            and isinstance(text, str)
            and len(text) <= 256
        }
        if isinstance(value, dict)
        else {}
    )


async def run_profile(args):
    samples = bench.load_corpus(args.corpus)
    if args.output.exists():
        raise ModelCacheError("Output already exists; choose a new report filename.")
    if invalid_files(SMALL_EN, args.model_dir):
        raise ModelCacheError("Model cache needs preparation. Run the prepare command first.")
    config = SimpleNamespace(
        backend="faster-whisper",
        whisper_model=str(args.model_dir),
        threads=args.threads,
        whisper_beam_size=1,
    )
    started = time.perf_counter()
    transcriber = ProfiledTranscriber(config)
    initialized = time.perf_counter() - started
    try:
        report = await bench.measure(samples, transcriber, repeats=args.repeats)
        assert len(transcriber.phases) == len(report["trials"]) + 1
        report["warmup"].update(transcriber.phases[0])
        for row, phase in zip(report["trials"], transcriber.phases[1:], strict=True):
            row.update(phase)
    finally:
        await transcriber.aclose()
    report.update(
        version=1,
        backend="faster-whisper",
        model=str(args.model_dir),
        model_source=SMALL_EN.provenance(),
        case=args.case,
        created_at=datetime.now(timezone.utc).isoformat(),
        settings=dict(
            threads=args.threads,
            cpu_int8=True,
            whisper_beam_size=1,
            language="en",
            seed=0,
            timing_profile="encoder+other-v1",
        ),
        host=dict(
            system=platform.system(),
            machine=platform.machine(),
            python=platform.python_version(),
            cpu_count=os.cpu_count(),
        ),
        runtime_environment={
            key: os.environ[key]
            for key in (
                "CT2_USE_MKL",
                "CT2_FORCE_CPU_ISA",
                "CT2_CPU_ALLOCATOR_CACHE_MB",
                "OMP_NUM_THREADS",
                "OMP_PROC_BIND",
                "OMP_PLACES",
            )
            if key in os.environ
        },
        packages=bench._versions(),
        capture=capture_metadata(args.corpus),
        initialization_seconds=initialized,
        corpus=[{k: v for k, v in sample.items() if k != "audio"} for sample in samples],
    )
    bench._private_write(args.output, bench._json_bytes(report))
    summary = report["summary"]
    print(
        f"{args.case}, {args.threads} threads: median {summary['median_seconds']:.3f}s; "
        f"p95 {summary['p95_seconds']:.3f}s; exact {summary['exact_match_fraction']:.0%}"
    )
    print(f"Report: {args.output}")
    return report


def compare_profiles(paths):
    groups = defaultdict(list)
    for path in paths:
        report = json.loads(Path(path).read_text())
        if report["model_source"] != SMALL_EN.provenance():
            raise ModelCacheError("Speed reports used a different model revision/content.")
        identity = tuple((s["file"], s["sha256"], s["expected"]) for s in report["corpus"])
        groups[identity].append(report)
    rows = []
    drift = []
    for reports in groups.values():
        starts = [r for r in reports if r["case"] == "reference-start"]
        ends = [r for r in reports if r["case"] == "reference-end"]
        if len(starts) != 1 or len(ends) != 1:
            raise ModelCacheError("Each corpus needs one start and one end reference.")
        reference = starts[0]
        baseline = defaultdict(set)
        for trial in reference["trials"]:
            baseline[trial["file"]].add(tuple(bench._words(trial["text"])))
        condition = reference["capture"].get("condition", "unspecified")
        unstable = sorted(name for name, values in baseline.items() if len(values) != 1)
        for report in reports:
            settings = {k: v for k, v in report["settings"].items() if k != "threads"}
            expected = {k: v for k, v in reference["settings"].items() if k != "threads"}
            if settings != expected or report["packages"] != reference["packages"]:
                raise ModelCacheError("Speed reports changed settings other than thread count.")
            observed = defaultdict(set)
            for trial in report["trials"]:
                observed[trial["file"]].add(tuple(bench._words(trial["text"])))
            if set(observed) != set(baseline):
                raise ModelCacheError("A speed report has missing/extra recordings.")
            changed = sorted(name for name in baseline if observed[name] != baseline[name])
            row = dict(
                case=report["case"],
                threads=report["settings"]["threads"],
                condition=condition,
                median_seconds=report["summary"]["median_seconds"],
                p95_seconds=report["summary"]["p95_seconds"],
                changed_files=changed,
                reference_unstable_files=unstable,
            )
            rows.append(row)
            print(
                f"{condition}: {row['case']}, {row['threads']} threads, "
                f"{row['median_seconds']:.3f}s median; {len(changed)} changed transcripts"
            )
        start = reference["summary"]["median_seconds"]
        end = ends[0]["summary"]["median_seconds"]
        drift.append(
            dict(
                condition=condition,
                start_median_seconds=start,
                end_median_seconds=end,
                change_fraction=(end / start - 1) if start > 0 else None,
            )
        )
    return dict(
        version=1,
        comparisons=rows,
        reference_drift=drift,
        comparison="word tokens, ignoring case/punctuation only; review all changes",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_version_argument(parser)
    commands = parser.add_subparsers(dest="mode", required=True)
    prepare = commands.add_parser("prepare", help="Verify cache; fetch only missing/changed files")
    prepare.add_argument("-model-dir", "--model-dir", type=Path, default=Path("models/small.en"))
    prepare.add_argument("-metadata", "--metadata", type=Path, required=True)
    run = commands.add_parser("run", help="Use the verified local model; never download")
    run.add_argument("-model-dir", "--model-dir", type=Path, default=Path("models/small.en"))
    run.add_argument("-corpus", "--corpus", type=Path, required=True)
    run.add_argument("-output", "--output", type=Path, required=True)
    run.add_argument("-threads", "--threads", type=bench._positive, default=4)
    run.add_argument("-repeats", "--repeats", type=bench._positive, default=2)
    run.add_argument(
        "-case",
        "--case",
        choices=["reference-start", "candidate", "reference-end"],
        default="candidate",
    )
    compare = commands.add_parser("compare", help="Flag every candidate transcript change")
    compare.add_argument("-output", "--output", type=Path, required=True)
    compare.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.mode == "prepare":
            if args.metadata.exists():
                raise ModelCacheError("Metadata output already exists.")
            downloaded = ensure_model(SMALL_EN, args.model_dir)
            source = dict(
                SMALL_EN.provenance(), model_path=str(args.model_dir), downloaded=downloaded
            )
            bench._private_write(args.metadata, bench._json_bytes(source))
            print(
                "Model cache repaired/downloaded."
                if downloaded
                else "Using verified cached small.en model; no network request needed."
            )
        elif args.mode == "compare":
            report = compare_profiles(args.reports)
            bench._private_write(args.output, bench._json_bytes(report))
        else:
            asyncio.run(run_profile(args))
        return 0
    except KeyboardInterrupt:
        print("Speed study stopped.", file=sys.stderr)
        return 130
    except Exception as exc:
        detail = (
            str(exc) if isinstance(exc, (ModelCacheError, bench.VoiceError)) else type(exc).__name__
        )
        print(f"Speed study failed: {detail}", file=sys.stderr)
        return 1
