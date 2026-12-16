"""D/F/G parser coverage and native byte construction, without command sends."""

import argparse

import pytest

from pytrain_mcp.effects_catalog import EXTENDED_COMMANDS


def _actions(parser):
    seen = set()

    def walk(p):
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    if id(child) not in seen:
                        seen.add(id(child))
                        yield from walk(child)
            else:
                yield action

    return list(walk(parser))


def test_lighting_effects_parser_actions_and_dynamic_options_are_all_covered():
    pytest.importorskip("pytrain")
    from pytrain.cli.effects import EffectsCli
    from pytrain.cli.lighting import LightingCli
    from pytrain.protocol.multibyte.multibyte_constants import (
        TMCC2EffectsControl,
        TMCC2LightingControl,
    )

    for parser, family, enum in (
        (EffectsCli.command_parser(), "effects", TMCC2EffectsControl),
        (LightingCli.command_parser(), "lighting", TMCC2LightingControl),
    ):
        native = {
            action.const.name for action in _actions(parser) if isinstance(action.const, enum)
        }
        supplied = {
            entry["enum_member"] for entry in EXTENDED_COMMANDS if entry["family"] == family
        }
        assert native <= supplied
        for action in _actions(parser):
            if isinstance(action.const, enum):
                entry = next(
                    e
                    for e in EXTENDED_COMMANDS
                    if e["family"] == family and e["enum_member"] == action.const.name
                )
                for flag in action.option_strings:
                    assert any(flag in invocation for invocation in entry["cli_invocations"])
    for member in (
        "STOCK_FRED_ON",
        "STOCK_FRED_OFF",
        "STOCK_GAME_ON",
        "STOCK_GAME_OFF",
        "STOCK_WHEEL_ON",
        "STOCK_WHEEL_OFF",
        "STOCK_SCENE_ZERO",
        "STOCK_SCENE_ONE",
        "STOCK_SCENE_TWO",
        "STOCK_SCENE_THREE",
    ):
        assert any(e["enum_member"] == member for e in EXTENDED_COMMANDS)


def test_engine_aux_coupler_numeric_smoke_cli_vocabulary():
    pytest.importorskip("pytrain")
    from pytrain.cli.engine import EngineCli

    for aux in (1, 2, 3):
        for option, suffix in (
            ("on", "ON"),
            ("off", "OFF"),
            ("opt1", "OPTION_ONE"),
            ("opt2", "OPTION_TWO"),
        ):
            member = f"AUX{aux}_{suffix}"
            entry = next(e for e in EXTENDED_COMMANDS if e["enum_member"] == member)
            assert entry["cli_invocations"] == [[f"-aux{aux}", option]]
            for protocol, tmcc in (("legacy", False), ("tmcc", True), ("cab-1", True)):
                command = EngineCli._get_option_enum(member, tmcc)
                assert (protocol in entry["protocols"]) == (command is not None)
    for name in ("FRONT_COUPLER", "REAR_COUPLER", "NUMERIC"):
        assert any(e["enum_member"] == name for e in EXTENDED_COMMANDS)
    for name in ("SMOKE_ON", "SMOKE_OFF", "SMOKE_LOW", "SMOKE_MEDIUM", "SMOKE_HIGH"):
        for protocol, tmcc in (("legacy", False), ("tmcc", True), ("cab-1", True)):
            command = EngineCli._get_option_enum(name, tmcc)
            represented = [
                e
                for e in EXTENDED_COMMANDS
                if e["enum_member"] == name and protocol in e["protocols"]
            ]
            assert bool(represented) == (command is not None)


def test_every_supported_effect_descriptor_native_bytes_and_boundaries():
    pytest.importorskip("pytrain")
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.constants import CommandScope
    from pytrain.protocol.multibyte import multibyte_constants as multibyte
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    names = set()
    for entry in EXTENDED_COMMANDS:
        assert entry["command"] not in names
        names.add(entry["command"])
        for protocol in entry["protocols"]:
            enum = TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum
            if entry["enum_family"] != "engine":
                enum = getattr(multibyte, entry["enum_family"])
            member = enum[entry["enum_member"]]
            definition = member.value
            if definition.is_data:
                assert entry["parameter"]["minimum"] == definition.data_min
                assert entry["parameter"]["maximum"] == definition.data_max
            for scope in (CommandScope.ENGINE, CommandScope.TRAIN):
                for address in (4, 737) if protocol == "legacy" else (4,):
                    for data in {entry["parameter"]["minimum"], entry["parameter"]["maximum"]}:
                        request = CommandReq.build(member, address, data=data, scope=scope)
                        assert request.scope == scope
                        assert request.address == address
                        assert request.as_bytes
    unsupported = {e["enum_member"] for e in EXTENDED_COMMANDS if not e["protocols"]}
    assert unsupported == {"AUX3_ON", "AUX3_OFF", "AUX3_OPTION_TWO"}
