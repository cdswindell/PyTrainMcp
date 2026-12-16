"""Focused catalog parity with installed PyTrain's command lexicon; no sends."""

import pytest

from pytrain_mcp.backend import BackendError
from pytrain_mcp.catalog import describe_command, list_capabilities, resolve_command
from pytrain_mcp.controls import build_request


def test_catalog_descriptors_are_independent_and_validate_purely():
    catalog = list_capabilities()
    assert catalog["catalog_version"] == 3
    assert {"momentum", "train_brake", "startup", "shutdown", "bell", "horn"} <= {
        entry["family"] for entry in catalog["commands"]
    }
    for entry in catalog["commands"]:
        if entry["family"] not in {
            "momentum",
            "train_brake",
            "startup",
            "shutdown",
            "bell",
            "horn",
        }:
            continue
        name = entry["command"]
        assert entry["source"] and entry["parameter"] and entry["scopes"]
        for protocol in ("legacy", "tmcc", "cab-1"):
            data = entry["parameter"]["minimum"]
            if protocol in entry["protocols"]:
                result = resolve_command("engine", 4, name, data, {"control": protocol})
                assert result["family"] == entry["family"]
            else:
                with pytest.raises(BackendError):
                    resolve_command("engine", 4, name, data, {"control": protocol})
        for invalid in (True, entry["parameter"]["minimum"] - 1, entry["parameter"]["maximum"] + 1):
            with pytest.raises(BackendError):
                resolve_command("engine", 4, name, invalid, {"control": "legacy"})
    catalog["commands"][0]["parameter"]["maximum"] = -999
    assert list_capabilities()["commands"][0]["parameter"]["maximum"] == 0
    with pytest.raises(BackendError):
        describe_command("bogus")


def test_every_focused_command_encodes_all_supported_protocols_scopes_addresses(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore
    from pytrain.protocol.constants import CommandScope

    monkeypatch.setattr(ComponentStateStore, "get_state", lambda *a, **k: None)

    for entry in list_capabilities()["commands"]:
        if entry["family"] not in {
            "momentum",
            "train_brake",
            "startup",
            "shutdown",
            "bell",
            "horn",
        }:
            continue
        for protocol in entry["protocols"]:
            for scope, native_scope in (
                ("engine", CommandScope.ENGINE),
                ("train", CommandScope.TRAIN),
            ):
                for address in (4, 737) if protocol == "legacy" else (4,):
                    for data in {entry["parameter"]["minimum"], entry["parameter"]["maximum"]}:
                        req = build_request(
                            scope, address, entry["command"], data, {"control": protocol}
                        )
                        expected = resolve_command(
                            scope, address, entry["command"], data, {"control": protocol}
                        )
                        assert req.command.name == expected["enum_member"]
                        assert req.scope == native_scope
                        assert req.address == address
                        assert req.as_bytes
                        if entry["parameter"]["maximum"]:
                            assert req.data == data
                        meta = describe_command(entry["command"])["native_metadata"][protocol]
                        assert meta["enum_member"] == expected["enum_member"]


def test_cli_family_options_match_catalog_enum_names():
    pytest.importorskip("pytrain")
    from pytrain.cli.engine import EngineCli

    parser = EngineCli.command_parser()
    cases = {
        "momentum": ["4", "momentum", "-absolute", "7"],
        "momentum_low": ["4", "momentum", "-low"],
        "momentum_medium": ["4", "momentum", "-medium"],
        "momentum_high": ["4", "momentum", "-high"],
        "train_brake": ["4", "-train_brake", "7"],
        "startup_delayed": ["4", "-sud"],
        "startup_immediate": ["4", "-sui"],
        "shutdown_delayed": ["4", "-sdd"],
        "shutdown_immediate": ["4", "-sdi"],
        "bell_toggle": ["4", "bell", "-ring"],
        "bell_on": ["4", "bell", "-on"],
        "bell_off": ["4", "bell", "-off"],
        "bell_ding": ["4", "bell", "-ding", "3"],
        "bell_slider": ["4", "bell", "-slider", "5"],
        "horn": ["4", "horn", "-1"],
        "horn_two": ["4", "horn", "-2"],
        "quilling": ["4", "horn", "-intensity", "15"],
        "grade_crossing": ["4", "horn", "-grade_crossing"],
    }
    for action, args in cases.items():
        assert parser.parse_args(args).option == describe_command(action)["enum_member"]


def test_sequences_keep_upstream_timing_and_protocol_restrictions(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore

    monkeypatch.setattr(ComponentStateStore, "get_state", lambda *a, **k: None)
    for action in ("bell_cycle", "horn_cycle", "grade_crossing"):
        req = build_request("train", 737, action, 0, {"control": "legacy"})
        assert len(req.requests) > 1
        assert any(child.delay > 0 for child in req.requests)
        assert describe_command(action)["timing"] is False
        with pytest.raises(BackendError):
            build_request("train", 4, action, 0, {"control": "tmcc"})
    assert describe_command("bell_ding")["native_metadata"]["legacy"]["interval_ms"] == 1000
    assert describe_command("quilling")["native_metadata"]["legacy"]["interval_ms"] == 100
