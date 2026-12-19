"""Offline Deck comparison using a persistent, loopback-only whisper.cpp server."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
from pathlib import Path

from . import speech_benchmark as bench
from .speech_models import GGML_SMALL_EN, ModelCacheError, ensure_model, invalid_files
from .speech_speed import capture_metadata
from .version import add_version_argument
from .whisper_local import Server as Server
from .whisper_local import check_binary as check_binary
from .whisper_local import multipart as multipart
from .whisper_local import read_prompt as read_prompt
from .whisper_local import validate_prompt as validate_prompt
from .whisper_local import verify_backend as verify_backend


def load_study_corpus(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest.get("study") == "final-horn-v1":
        from .speech_final_validation import load_corpus

        return load_corpus(folder)
    return bench.load_corpus(folder)


async def run(args):
    initial_prompt = read_prompt(args.prompt_file)
    if invalid_files(GGML_SMALL_EN, args.model_dir):
        raise ModelCacheError("GGML model missing/corrupt. Run prepare first.")
    binary, build = check_binary(args.native)
    # Validate all inputs before starting either native backend.
    corpora = [(corpus, load_study_corpus(corpus)) for corpus in args.corpora]
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    reports = []
    modes = ("cpu", "vulkan") if args.backend == "both" else (args.backend,)
    for mode in modes:
        temporary = args.output / f"tmp-{mode}"
        temporary.mkdir(mode=0o700)
        with Server(
            binary,
            (args.model_dir / GGML_SMALL_EN.weights_file).resolve(),
            mode,
            args.output / f"{mode}.log",
            temporary.resolve(),
            beam_size=args.beam_size,
            initial_prompt=initial_prompt,
        ) as server:
            for index, (corpus, samples) in enumerate(corpora, 1):
                result = await bench.measure(samples, server, repeats=args.repeats)
                result.update(
                    backend=f"whisper.cpp-{mode}",
                    case=args.case,
                    corpus=str(corpus),
                    capture=capture_metadata(corpus),
                    samples=[
                        {key: value for key, value in sample.items() if key != "audio"}
                        for sample in samples
                    ],
                    hardware=server.hardware,
                    load_seconds=server.load_seconds,
                    build=build,
                    model_source=GGML_SMALL_EN.provenance(),
                    host=platform.platform(),
                    settings=dict(
                        initial_prompt=initial_prompt,
                        threads=4,
                        beam_size=args.beam_size,
                        best_of=1,
                        temperature=0,
                        flash_attention=False,
                        no_context=True,
                    ),
                )
                path = args.output / f"{mode}-{index}.json"
                bench._private_write(path, bench._json_bytes(result))
                reports.append(result)
                print(f"{mode} {corpus}: {result['summary']}", flush=True)
        temporary.rmdir()
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_version_argument(parser)
    commands = parser.add_subparsers(dest="mode", required=True)
    check = commands.add_parser("check")
    check.add_argument("--native", type=Path, default=Path("whisper-vulkan"))
    check.add_argument("-prompt-file", "--prompt-file", type=Path)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--model-dir", type=Path, default=Path("models/ggml-small.en"))
    run_parser = commands.add_parser("run")
    run_parser.add_argument("--model-dir", type=Path, default=Path("models/ggml-small.en"))
    run_parser.add_argument("--native", type=Path, default=Path("whisper-vulkan"))
    run_parser.add_argument("--output", type=Path, required=True)
    run_parser.add_argument("--repeats", type=bench._positive, default=3)
    run_parser.add_argument("-prompt-file", "--prompt-file", type=Path)
    run_parser.add_argument("-beam-size", "--beam-size", type=int, choices=(1, 3, 5), default=1)
    run_parser.add_argument(
        "-backend", "--backend", choices=("both", "cpu", "vulkan"), default="both"
    )
    run_parser.add_argument(
        "-case",
        "--case",
        default="candidate",
        choices=("reference-start", "candidate", "reference-end"),
    )
    compare = commands.add_parser("compare")
    compare.add_argument("-output", "--output", type=Path, required=True)
    compare.add_argument(
        "-reference-dir", "--reference-dir", type=Path, default=Path("vulkan-beam-reference")
    )
    compare.add_argument("reports", type=Path, nargs="+")
    compare.add_argument("-study", "--study", choices=("beam", "hint"), default="beam")
    compare.add_argument("--without-history", action="store_true")
    run_parser.add_argument("corpora", type=Path, nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.mode == "check":
            read_prompt(args.prompt_file)
            _, build = check_binary(args.native)
            print("Verified native binary:", build["revision"])
        elif args.mode == "compare":
            from .speech_vulkan_compare import compare_reports

            result = compare_reports(
                args.reports,
                () if args.without_history else args.reference_dir.glob("*.json"),
                study=args.study,
            )
            bench._private_write(args.output, bench._json_bytes(result))
            for row in result["comparisons"]:
                print(
                    f"{row['condition']} {row['case']} beam {row['beam_size']}: "
                    f"{row['median_seconds']:.3f}s; normalized accuracy "
                    f"{row['number_normalized_match_fraction']:.0%}; "
                    f"{len(row['changed_files'])} transcripts changed"
                )
                if "non_speech_trials" in row:
                    print(
                        f"  Speech matches: {row['speech_match_fraction']:.0%}; "
                        f"non-speech captures producing text: "
                        f"{row['non_speech_nonempty_trials']}/{row['non_speech_trials']}"
                    )
        elif args.mode == "prepare":
            changed = ensure_model(GGML_SMALL_EN, args.model_dir)
            print(
                "Downloaded verified GGML small.en."
                if changed
                else "Verified cached GGML small.en."
            )
        else:
            asyncio.run(run(args))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Vulkan study failed: {exc}")
        return 1
