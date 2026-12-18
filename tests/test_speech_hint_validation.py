"""Fresh recording wrapper preserves the explicit local recorder boundary."""

import pytest

from pytrain_mcp import speech_hint_validation as h


@pytest.mark.parametrize("count,code", [(20, 0), (12, 2)])
def test_fresh_recording_metadata_and_partial_handling(monkeypatch, tmp_path, count, code):
    marker = object()
    observed = {}
    monkeypatch.setattr(h, "select_recorder", lambda kind, device: (marker, "pipewire"))

    async def record(corpus, **kwargs):
        observed.update(kwargs, corpus=corpus)
        return [{}] * count

    monkeypatch.setattr(h.bench, "record_corpus", record)
    assert h.main(["--corpus", str(tmp_path), "--condition", "layout-noise"]) == code
    assert observed["recorder"] is marker
    assert len(observed["phrases"]) == 20
    assert observed["metadata"]["condition"] == "layout-noise"
    assert observed["metadata"]["phrase_set"] == "vocabulary-held-out-v1"
    assert any("Do not increase" in phrase for phrase in observed["phrases"])
    assert "I was reading a book about trains." in observed["phrases"]
