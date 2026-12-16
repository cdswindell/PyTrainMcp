"""Sound catalogue covers upstream parser actions and encodes without sending."""

from argparse import _SubParsersAction

import pytest

from pytrain_mcp.sound_catalog import EXTENDED_COMMANDS


def _parser_constants(parser):
    result = []
    seen = set()
    for action in parser._actions:
        if isinstance(action, _SubParsersAction):
            for subparser in action.choices.values():
                if id(subparser) not in seen:
                    seen.add(id(subparser))
                    result.extend(_parser_constants(subparser))
        elif action.dest == "option" and hasattr(action.const, "name"):
            result.append(action)
    return result


def test_complete_dialog_and_railsound_parser_coverage():
    pytest.importorskip("pytrain")
    from pytrain.cli.dialogs import DialogsCli
    from pytrain.cli.sounds import SoundEffectsCli

    for family, parser in (
        ("dialogue", DialogsCli.command_parser()),
        ("railsounds", SoundEffectsCli.command_parser()),
    ):
        manifest = {e["enum_member"]: e for e in EXTENDED_COMMANDS if e["family"] == family}
        actions = _parser_constants(parser)
        assert set(manifest) == {action.const.name for action in actions}
        for action in actions:
            assert set(action.option_strings) <= set(manifest[action.const.name]["cli_options"])


def test_complete_engine_sound_volume_parser_coverage():
    pytest.importorskip("pytrain")
    from pytrain.cli.engine import EngineCli

    parser = EngineCli.command_parser()
    subparsers = next(action for action in parser._actions if isinstance(action, _SubParsersAction))
    for source, family in (("sound", "engine_sound"), ("volume", "volume")):
        manifest = {e["enum_member"]: e for e in EXTENDED_COMMANDS if e["family"] == family}
        for action in subparsers.choices[source]._actions:
            if action.dest != "option":
                continue
            option = getattr(action, "_command_op", action.const)
            if not isinstance(option, str):
                continue
            entry = manifest[option]
            assert set(action.option_strings) <= set(entry["cli_options"])
            if action.choices:
                assert entry["parameter"] == {
                    "type": "integer",
                    "minimum": min(action.choices),
                    "maximum": max(action.choices),
                }
                assert entry["default"] == action.default
    # Top-level toggles and direct sound controls are also represented.
    names = {e["enum_member"] for e in EXTENDED_COMMANDS}
    assert {
        "PRIME_ON",
        "PRIME_OFF",
        "SOUND_ON",
        "SOUND_OFF",
        "SEQUENCE_CONTROL_ON",
        "SEQUENCE_CONTROL_OFF",
        "CYLINDER_HISS",
        "POP_OFF",
        "VOLUME_UP",
        "VOLUME_DOWN",
    } <= names
    assert all(
        e["read_only"] == (e["enum_member"] in {"GET_INFO", "GET_STATUS"})
        for e in EXTENDED_COMMANDS
    )


def test_all_sound_commands_native_encoding_protocol_scope_and_bounds(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.constants import CommandScope
    from pytrain.protocol.multibyte import multibyte_constants
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    monkeypatch.setattr(ComponentStateStore, "get_state", lambda *a, **k: None)
    for entry in EXTENDED_COMMANDS:
        for protocol in entry["protocols"]:
            enum = (
                (TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum)
                if entry["enum_family"] == "engine"
                else getattr(multibyte_constants, entry["enum_family"])
            )
            member = enum[entry["enum_member"]]
            for scope in (CommandScope.ENGINE, CommandScope.TRAIN):
                for address in (37, 737) if protocol == "legacy" else (37,):
                    for data in {entry["parameter"]["minimum"], entry["parameter"]["maximum"]}:
                        req = CommandReq.build(member, address, data=data, scope=scope)
                        assert req.address == address
                        assert req.scope == scope
                        assert req.as_bytes
                        if member.value.is_data:
                            assert member.value.data_min <= entry["parameter"]["minimum"]
                            assert member.value.data_max >= entry["parameter"]["maximum"]
