"""Fixed-corpus accuracy/drift comparison and rejected incompatible reports."""

import copy
import json

import pytest

from pytrain_mcp import speech_vulkan as v
from pytrain_mcp import speech_vulkan_compare as c
from pytrain_mcp.speech_models import ModelCacheError


def report(beam=1, case="candidate", text="Set the train brake to 2."):
    return dict(
        backend="whisper.cpp-vulkan",
        case=case,
        corpus="quiet",
        host="deck",
        hardware={"device": "AMD"},
        build={"revision": "pin"},
        model_source={"sha": "pin"},
        samples=[dict(file="01.wav", sha256="abc", expected="Set the train brake to two.")],
        trials=[dict(file="01.wav", text=text)],
        summary=dict(median_seconds=0.6, p95_seconds=0.7),
        settings=dict(beam_size=beam, threads=4, best_of=1),
    )


def write_reports(tmp_path, values):
    paths = []
    for index, value in enumerate(values):
        path = tmp_path / f"{index}.json"
        path.write_text(json.dumps(value))
        paths.append(path)
    return paths


def reports():
    return [
        report(case="reference-start"),
        report(3),
        report(5, text="Set the train break to 2."),
        report(case="reference-end"),
    ]


def test_accuracy_changes_and_reference_drift(tmp_path):
    values = reports()
    values[-1]["summary"]["median_seconds"] = 0.66
    historical = copy.deepcopy(values[0])
    historical["backend"] = "faster-whisper"
    historical["corpus"] = historical.pop("samples")
    path = tmp_path / "previous.json"
    path.write_text(json.dumps(historical))
    result = c.compare_reports(write_reports(tmp_path, values), [path])
    assert result["comparisons"][1]["number_normalized_match_fraction"] == 1
    assert result["comparisons"][2]["number_normalized_match_fraction"] == 0
    assert result["comparisons"][2]["changed_files"] == ["01.wav"]
    assert result["reference_drift"][0]["change_fraction"] == pytest.approx(0.1)
    assert result["historical"][0]["number_normalized_match_fraction"] == 1


@pytest.mark.parametrize("field,value", [("build", {}), ("hardware", {}), ("host", "other")])
def test_reject_changed_runtime(tmp_path, field, value):
    values = reports()
    values[1][field] = value
    with pytest.raises(ModelCacheError, match="changed settings"):
        c.compare_reports(write_reports(tmp_path, values))


def test_requires_reference_at_both_ends(tmp_path):
    with pytest.raises(ModelCacheError, match="reference"):
        c.compare_reports(write_reports(tmp_path, reports()[:-1]))


def test_reject_different_historical_recordings(tmp_path):
    old = report()
    old["samples"][0]["sha256"] = "different"
    path = tmp_path / "old.json"
    path.write_text(json.dumps(old))
    with pytest.raises(ModelCacheError, match="different recordings"):
        c.compare_reports(write_reports(tmp_path, reports()), [path])


def test_normalization_does_not_repair_critical_words():
    assert c.normalized("Set it to two!") == c.normalized("set it to 2")
    assert c.normalized("brake") != c.normalized("break")
    assert c.normalized("Do not blow") != c.normalized("Blow")
    assert c.normalized("increase") != c.normalized("decrease")


@pytest.mark.parametrize("beam", [0, 2, 6, True])
def test_reject_unsupported_beam(tmp_path, beam):
    with pytest.raises(ValueError, match="Beam"):
        v.Server(None, None, "vulkan", tmp_path / "log", tmp_path, beam_size=beam)


def test_requires_both_candidates(tmp_path):
    values = reports()
    del values[2]
    with pytest.raises(ModelCacheError, match="candidate"):
        c.compare_reports(write_reports(tmp_path, values))


def test_reject_unequal_repeats(tmp_path):
    values = reports()
    values[1]["trials"] *= 2
    with pytest.raises(ModelCacheError, match="repeat counts"):
        c.compare_reports(write_reports(tmp_path, values))


def hint_reports():
    values = [report(5, "reference-start"), report(5), report(5, "reference-end")]
    for r in values:
        r["settings"]["initial_prompt"] = ""
    values[1]["settings"]["initial_prompt"] = "Railway: train brake."
    return values


def test_hint_comparison_changes_only_prompt(tmp_path):
    values = hint_reports()
    result = c.compare_reports(write_reports(tmp_path, values), study="hint")
    assert result["study"] == "hint"
    assert result["comparisons"][1]["initial_prompt"] == "Railway: train brake."
    values[1]["settings"]["threads"] = 8
    with pytest.raises(ModelCacheError, match="changed settings"):
        c.compare_reports(write_reports(tmp_path, values), study="hint")


@pytest.mark.parametrize("mutation", ["reference-hint", "candidate-empty", "beam"])
def test_hint_study_rejects_invalid_conditions(tmp_path, mutation):
    values = hint_reports()
    if mutation == "reference-hint":
        values[0]["settings"]["initial_prompt"] = "Railway"
    elif mutation == "candidate-empty":
        values[1]["settings"]["initial_prompt"] = ""
    else:
        values[1]["settings"]["beam_size"] = 3
    with pytest.raises(ModelCacheError):
        c.compare_reports(write_reports(tmp_path, values), study="hint")
