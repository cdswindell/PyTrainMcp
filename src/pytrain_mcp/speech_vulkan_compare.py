"""Compare fixed-input Vulkan beam trials without repairing recognition mistakes."""

import json
from collections import Counter, defaultdict

from .speech_benchmark import _words
from .speech_models import ModelCacheError


def normalized(text):
    numbers = dict(
        zip("zero one two three four five six seven eight nine ten".split(), map(str, range(11)))
    )
    return tuple(numbers.get(word, word) for word in _words(text))


def signatures(report):
    return tuple(sorted((s["file"], s["sha256"], s["expected"]) for s in samples(report)))


def samples(report):
    return report["samples"] if "samples" in report else report["corpus"]


def transcripts(report):
    result = defaultdict(set)
    for trial in report["trials"]:
        result[trial["file"]].add(normalized(trial["text"]))
    return dict(result)


def score(report):
    expected = {s["file"]: normalized(s["expected"]) for s in samples(report)}
    observed = transcripts(report)
    if set(expected) != set(observed):
        raise ModelCacheError("Missing/extra recordings in beam report.")
    result = dict(
        number_normalized_match_fraction=sum(
            normalized(t["text"]) == expected[t["file"]] for t in report["trials"]
        )
        / len(report["trials"]),
        mismatches=[
            dict(file=name, expected=expected[name], transcripts=sorted(values))
            for name, values in sorted(observed.items())
            if values != {expected[name]}
        ],
    )

    kinds = {s["file"]: s.get("kind", "speech") for s in samples(report)}
    speech = [t for t in report["trials"] if kinds[t["file"]] == "speech"]
    non_speech = [t for t in report["trials"] if kinds[t["file"]] != "speech"]
    if non_speech:
        result.update(
            speech_match_fraction=sum(normalized(t["text"]) == expected[t["file"]] for t in speech)
            / len(speech)
            if speech
            else None,
            non_speech_trials=len(non_speech),
            non_speech_nonempty_trials=sum(bool(t["text"].strip()) for t in non_speech),
            non_speech_outputs=[
                dict(file=t["file"], text=t["text"]) for t in non_speech if t["text"].strip()
            ],
        )
    return result


def compare_reports(paths, historical_paths=(), *, study="beam"):
    if study not in ("beam", "hint"):
        raise ValueError("Unknown study.")
    varying = "beam_size" if study == "beam" else "initial_prompt"
    groups = defaultdict(list)
    for path in paths:
        report = json.loads(path.read_text())
        if report["backend"] != "whisper.cpp-vulkan":
            raise ModelCacheError("Beam comparisons require Vulkan reports.")
        groups[signatures(report)].append(report)
    rows, drift = [], []
    for reports in groups.values():
        starts = [r for r in reports if r["case"] == "reference-start"]
        ends = [r for r in reports if r["case"] == "reference-end"]
        if len(starts) != 1 or len(ends) != 1:
            raise ModelCacheError("One unmodified reference at each end is required per corpus.")
        candidates = [r for r in reports if r["case"] == "candidate"]
        if study == "beam" and sorted(r["settings"]["beam_size"] for r in candidates) != [3, 5]:
            raise ModelCacheError("One candidate each for beam sizes 3 and 5 is required.")
        reference = starts[0]
        if study == "beam" and any(r["settings"]["beam_size"] != 1 for r in starts + ends):
            raise ModelCacheError("References must use beam size 1.")
        if study == "hint":
            if len(candidates) != 1 or not candidates[0]["settings"].get("initial_prompt"):
                raise ModelCacheError("One nonempty vocabulary-hint candidate is required.")
            if any(r["settings"]["beam_size"] != 5 for r in reports):
                raise ModelCacheError("Hint studies require beam size 5 throughout.")
            if any(r["settings"].get("initial_prompt", "") for r in starts + ends):
                raise ModelCacheError("Hint references must have no initial prompt.")
        baseline = transcripts(reference)
        settings = {k: v for k, v in reference["settings"].items() if k != varying}
        for report in reports:
            comparable = {k: v for k, v in report["settings"].items() if k != varying}
            if comparable != settings or any(
                report[k] != reference[k] for k in ("build", "model_source", "hardware", "host")
            ):
                raise ModelCacheError("Beam reports changed settings, model, binary or hardware.")
            counts = Counter(t["file"] for t in report["trials"])
            if counts != Counter(t["file"] for t in reference["trials"]):
                raise ModelCacheError("Beam reports have different repeat counts.")
            observed = transcripts(report)
            row = dict(
                condition=report["corpus"],
                case=report["case"],
                beam_size=report["settings"]["beam_size"],
                initial_prompt=report["settings"].get("initial_prompt", ""),
                **report["summary"],
                **score(report),
                changed_files=sorted(name for name in baseline if observed[name] != baseline[name]),
                reference_unstable_files=sorted(
                    name for name, values in baseline.items() if len(values) > 1
                ),
            )
            rows.append(row)
        start = reference["summary"]["median_seconds"]
        end = ends[0]["summary"]["median_seconds"]
        drift.append(
            dict(
                condition=reference["corpus"],
                start_median_seconds=start,
                end_median_seconds=end,
                change_fraction=end / start - 1,
            )
        )
    historical = []
    for path in historical_paths:
        report = json.loads(path.read_text())
        if signatures(report) not in groups:
            raise ModelCacheError("Historical report uses different recordings or expected text.")
        historical.append(
            dict(source=path.name, backend=report["backend"], **report["summary"], **score(report))
        )
    return dict(
        version=1,
        study=study,
        comparisons=rows,
        reference_drift=drift,
        historical=historical,
        accuracy_normalization="case/punctuation and number words zero through ten only",
    )
