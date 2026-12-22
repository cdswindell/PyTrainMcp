import pytest

from pytrain_mcp.speech_sherpa_compare import compare, intent


def report(texts, *, sha="same"):
    expected = ["Show my Acela engines", "Set engine 60 to speed ten", "Show my Strasburg engines"]
    return {
        "corpus": [dict(file=str(i), sha256=sha, expected=s) for i, s in enumerate(expected)],
        "trials": [dict(file=str(i), repeat=1, text=s) for i, s in enumerate(texts)],
    }


def test_focus_and_paired_parser_accuracy():
    w = report(["Joe Mike Acela engines", "Set engine 60 to speed n", "Show my Strasburg engines"])
    s = report(
        ["Show my Acela engines", "Set engine 60 to speed 10", "Show my Stroudsburg engines"]
    )
    result = compare(w, s)
    assert result["focus"]["show my"]["whisper_recovered"] == 1
    assert result["focus"]["ten"]["sherpa_recovered"] == 1
    assert result["focus"]["Strasburg"]["sherpa_recovered"] == 0
    assert result["scores"]["whisper"]["parser_rejected"] == 2
    assert result["scores"]["sherpa"]["parser_wrong_intent"] == 1
    assert result["paired"] == {"sherpa_only": 2, "whisper_only": 1}
    assert intent("Select engine ten") != intent("Select engine n")


def test_mismatched_audio_and_missing_trials():
    w = report(["a", "b", "c"])
    with pytest.raises(ValueError, match="identical audio"):
        compare(w, report(["a", "b", "c"], sha="different"))
    s = report(["a", "b", "c"])
    s["trials"].pop()
    with pytest.raises(ValueError, match="missing recordings"):
        compare(w, s)


def test_nonspeech_control_and_unscorable_denominators():
    w = report(["a", "b", "c"])
    w["corpus"][0].update(kind="silence", expected="")
    w["corpus"][1]["expected"] = "unparsed phrase"
    w["trials"][0]["text"] = "halt"
    w["trials"][1]["text"] = "halt"
    result = compare(w, w)
    assert result["scores"]["whisper"]["nonspeech_control_proposals"] == 1
    assert result["scores"]["whisper"]["unscorable_reference"] == 1
    assert result["scores"]["whisper"]["unscorable_control_proposals"] == 1
    assert result["scores"]["whisper"]["parser_scorable"] == 1


def test_roster_case_is_not_an_intent_error():
    assert intent("Show my Acela engines") == intent("SHOW MY ACELA ENGINES")
    assert intent("Show my Acela engines") != intent("SHOW MY A SELLA ENGINES")
