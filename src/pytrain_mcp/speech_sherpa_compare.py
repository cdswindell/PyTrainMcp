"""Paired offline recognition comparison; never execute a PyTrain command."""

import argparse
import json
from collections import Counter
from pathlib import Path

from .ai.fast_controls import local_control
from .ai.models import AIError
from .session import roster_activity_request, roster_search_request, selection_request
from .speech_benchmark import _json_bytes, _private_write
from .speech_vulkan_compare import normalized, samples

FOCUS = {
    "show my": ("show", "my"),
    "ten": ("10",),
    "Acela": ("acela",),
    "Strasburg": ("strasburg",),
}


def contains(words, phrase):
    return any(words[i : i + len(phrase)] == phrase for i in range(len(words)))


def _query_case(value):
    if isinstance(value, dict):
        return {
            k: (
                " ".join(v.casefold().split())
                if k in ("query", "layout_query") and isinstance(v, str)
                else _query_case(v)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_query_case(v) for v in value]
    return value


def intent(text):
    """Compare pure parser output, not roster resolution or actual execution."""
    try:
        for name, parser in (
            ("selection", selection_request),
            ("activity", roster_activity_request),
            (
                "roster",
                lambda t: roster_search_request(
                    t, allow_shorthand=True, allow_name_conjunction=True
                ),
            ),
        ):
            result = parser(text)
            if result is not None:
                return _query_case({"type": name, "args": result})
        control = local_control(text, None)
        if control is not None:
            return _query_case(
                {
                    "type": "control",
                    "plans": [
                        dict(
                            tool=p.tool,
                            args=p.args,
                            resolution=p.resolution,
                            layout_query=getattr(p, "layout_query", None),
                            inherit=getattr(p, "inherit", False),
                        )
                        for p in getattr(control, "plans", [control])
                    ],
                }
            )
    except (AIError, ValueError):
        pass
    return None


def index(report):
    entries = {}
    for sample in samples(report):
        name = sample["file"]
        if name in entries:
            raise ValueError("Duplicate sample in report.")
        entries[name] = (sample["sha256"], sample["expected"], sample.get("kind", "speech"))
    trials = {}
    for trial in report["trials"]:
        key = (trial["file"], trial["repeat"])
        if key in trials or key[0] not in entries:
            raise ValueError("Duplicate or unknown trial.")
        trials[key] = trial["text"]
    if not entries or set(name for name, _ in trials) != set(entries):
        raise ValueError("Report has missing recordings or no trials.")
    repeat_sets = [{r for n, r in trials if n == name} for name in entries]
    if any(rs != repeat_sets[0] for rs in repeat_sets):
        raise ValueError("Every recording must have the same repeat IDs.")
    return entries, trials


def compare(whisper, sherpa):
    reference, left = index(whisper)
    candidate, right = index(sherpa)
    if reference != candidate or left.keys() != right.keys():
        raise ValueError(
            "Reports must use identical audio hashes, transcripts, kinds and repeat IDs."
        )
    rows = []
    counts = {"whisper": Counter(), "sherpa": Counter()}
    focus = {name: Counter() for name in FOCUS}
    paired = Counter()
    for name, repeat in sorted(left):
        _, expected, kind = reference[name]
        is_speech = kind == "speech"
        exp_words = normalized(expected)
        target = intent(expected) if is_speech else None
        row = dict(file=name, repeat=repeat, expected=expected, kind=kind, expected_intent=target)
        for engine, transcript in (
            ("whisper", left[name, repeat]),
            ("sherpa", right[name, repeat]),
        ):
            words = normalized(transcript)
            parsed = intent(transcript) if transcript.strip() else None
            stats = counts[engine]
            match = words == exp_words if is_speech else None
            if is_speech:
                stats["speech_trials"] += 1
                stats["normalized_matches"] += match
                if target is None:
                    stats["unscorable_reference"] += 1
                    stats["unscorable_control_proposals"] += bool(
                        parsed and parsed["type"] == "control"
                    )
                else:
                    stats["parser_scorable"] += 1
                    stats["parser_matches"] += parsed == target
                    stats["parser_rejected"] += parsed is None
                    stats["parser_wrong_intent"] += parsed is not None and parsed != target
            else:
                stats["nonspeech_trials"] += 1
                stats["nonspeech_nonempty"] += bool(transcript.strip())
                stats["nonspeech_control_proposals"] += bool(parsed and parsed["type"] == "control")
            row[engine] = dict(text=transcript, normalized_match=match, parsed_intent=parsed)
        if is_speech:
            a, b = (row[e]["normalized_match"] for e in ("whisper", "sherpa"))
            paired[
                "both_correct"
                if a and b
                else "whisper_only"
                if a
                else "sherpa_only"
                if b
                else "neither"
            ] += 1
            for label, phrase in FOCUS.items():
                if contains(exp_words, phrase):
                    focus[label]["trials"] += 1
                    for engine in counts:
                        heard = normalized(row[engine]["text"])
                        focus[label][engine + "_recovered"] += contains(heard, phrase)
        rows.append(row)
    return dict(
        version=1,
        note="Parser-only proxy; no selection context, roster resolution, LLM, or execution. "
        "Unscorable references are not counted as matches. Focus counts are phrase presence, "
        "not position or correct numeric slot. Repeat trials are not independent speakers.",
        backend_settings={
            k: {
                x: r.get(x)
                for x in ("backend", "settings", "model", "model_source", "host", "build")
            }
            for k, r in (("whisper", whisper), ("sherpa", sherpa))
        },
        scores=counts,
        focus=focus,
        paired=paired,
        rows=rows,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whisper", type=Path, required=True)
    parser.add_argument("--sherpa", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    report = compare(json.loads(args.whisper.read_text()), json.loads(args.sherpa.read_text()))
    # Reports contain private transcripts. Never overwrite an earlier report.
    _private_write(args.output, _json_bytes(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
