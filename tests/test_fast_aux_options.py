"""Explicit Send Aux1/2/3 maps to OPTION_ONE and retains control safeguards."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp.ai import CommandContext
from pytrain_mcp.ai.approval import ControlApprovalPolicy
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.catalog import native_enum, resolve_command
from pytrain_mcp.demo import DemoBackend


@pytest.mark.parametrize("channel,word", [(1, "one"), (2, "two"), (3, "three")])
@pytest.mark.parametrize("spelling", ["digit", "word"])
def test_send_aux_maps_exact_option_one_without_confirmation(channel, word, spelling):
    provider = ScriptedProvider()
    confirm = AsyncMock(return_value=False)
    approve = ControlApprovalPolicy(request_approval=confirm)
    value = str(channel) if spelling == "digit" else word
    result, backend = asyncio.run(
        run(
            provider,
            "Send Aux " + value,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=approve,
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert not provider.requests
    writes = [event for event in result.executions if not event.invocation.read_only]
    assert len(writes) == 1
    assert writes[0].invocation.name == "control_engine_function"
    assert writes[0].invocation.arguments["command"] == f"aux_aux{channel}_option_one"
    assert writes[0].invocation.arguments["tmcc_id"] == 737
    assert backend.events[-1]["action"] == f"aux_aux{channel}_option_one"
    assert backend.events[-1]["data"] == 0
    confirm.assert_not_called()


@pytest.mark.parametrize("protocol", ["legacy", "tmcc", "cab-1"])
@pytest.mark.parametrize("channel", [1, 2, 3])
def test_send_aux_supported_protocols_keep_catalog_option_one(protocol, channel):
    backend = DemoBackend()
    backend._rows["engine"][0]["control"] = protocol
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            f"Send Aux{channel}",
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 60),
            approve=ControlApprovalPolicy(),
        )
    )
    assert result.status == "completed"
    assert backend.events[-1]["action"] == f"aux_aux{channel}_option_one"


@pytest.mark.parametrize("protocol", ["legacy", "tmcc"])
@pytest.mark.parametrize("channel", [1, 2, 3])
def test_aux_option_one_catalog_resolves_exact_native_enum(protocol, channel):
    pytest.importorskip("pytrain")
    entry = resolve_command("engine", 60, f"aux_aux{channel}_option_one", 0, {"control": protocol})
    enum = native_enum(entry, protocol)
    assert enum[entry["enum_member"]].name == f"AUX{channel}_OPTION_ONE"


@pytest.mark.parametrize(
    "phrase,scope,address",
    [
        ("send aux one on Biden", "engine", 88),
        ("send auxiliary two for my Amtrak switcher", "engine", 737),
        ("send my Amtrak switcher's aux 3", "engine", 737),
        ("send aux three on train 1", "train", 1),
    ],
)
def test_send_aux_named_or_explicit_targets_never_use_previous_selection(phrase, scope, address):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            demo=roster(),
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 37),
            approve=ControlApprovalPolicy(),
        )
    )
    assert result.status == "completed" and not provider.requests
    assert backend.events[-1]["scope"] == scope
    assert backend.events[-1]["tmcc_id"] == address
    assert backend.events[-1]["action"].endswith("_option_one")


@pytest.mark.parametrize("failure", ["unknown_protocol", "unsupported_address", "declined"])
@pytest.mark.parametrize("command", ["send aux 3", "post numeric 7"])
def test_send_aux_rejects_unsupported_or_unauthorized_controls(failure, command):
    backend = DemoBackend()
    if failure == "unknown_protocol":
        backend._rows["engine"][1]["control"] = "unknown"
    elif failure == "unsupported_address":
        backend._rows["engine"][1]["control"] = "tmcc"
    approval = AsyncMock(return_value=failure != "declined")
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            command,
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=approval,
        )
    )
    assert result.status != "completed"
    assert not backend.events


@pytest.mark.parametrize(
    "phrase",
    [
        "send aux 0",
        "send aux 4",
        "send aux 12",
        "send aux three option two",
        "send aux one on",
        "send aux 1 off",
        "do not send aux 1",
        "send aux 1 if the engine stops",
        "send aux 1 on accessory 3",
    ],
)
def test_send_aux_does_not_guess_channels_states_or_execute_partial_requests(phrase):
    assert local_control(phrase, CommandContext("engine", 737)) is None


@pytest.mark.parametrize("verb", ["send", "issue", "post"])
@pytest.mark.parametrize("noun", ["numeric", "number"])
@pytest.mark.parametrize(
    "value,word", list(enumerate("zero one two three four five six seven eight nine".split()))
)
def test_numeric_key_digit_and_word_forms_always_have_explicit_zero_through_nine_value(
    verb, noun, value, word
):
    for spelling in (str(value), word):
        plan = local_control(f"{verb} {noun} {spelling}", CommandContext("engine", 737))
        assert plan.tool == "control_engine_function"
        assert plan.args == {
            "command": "numeric_numeric",
            "value": value,
            "scope": "engine",
            "tmcc_id": 737,
        }


@pytest.mark.parametrize("verb", ["send", "issue", "post"])
@pytest.mark.parametrize("noun", ["numeric", "number"])
@pytest.mark.parametrize("value", [0, 9])
def test_numeric_keys_dispatch_exact_values_without_confirmation(verb, noun, value):
    confirm = AsyncMock(return_value=False)
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            f"{verb} {noun} {value}",
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=ControlApprovalPolicy(request_approval=confirm),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert backend.events[-1]["action"] == "numeric_numeric"
    assert backend.events[-1]["data"] == value
    confirm.assert_not_called()


@pytest.mark.parametrize("verb", ["issue", "post"])
@pytest.mark.parametrize("channel", [1, 2, 3])
def test_aux_additional_verbs_preserve_option_one(verb, channel):
    plan = local_control(f"{verb} Aux{channel}", CommandContext("engine", 737))
    assert plan.args["command"] == f"aux_aux{channel}_option_one"


@pytest.mark.parametrize(
    "phrase,scope,address,value",
    [
        ("issue numeric seven for Biden", "engine", 88, 7),
        ("post number zero on train one", "train", 1, 0),
        ("send my Amtrak switcher's number two", "engine", 737, 2),
    ],
)
def test_numeric_keys_named_targets_do_not_use_previous_selection(phrase, scope, address, value):
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            demo=roster(),
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 37),
            approve=ControlApprovalPolicy(),
        )
    )
    assert result.status == "completed"
    assert backend.events[-1]["scope"] == scope
    assert backend.events[-1]["tmcc_id"] == address
    assert backend.events[-1]["action"] == "numeric_numeric"
    assert backend.events[-1]["data"] == value


@pytest.mark.parametrize("protocol", ["legacy", "tmcc", "cab-1"])
def test_numeric_command_catalog_is_engine_numeric_not_accessory_or_aux(protocol):
    entry = resolve_command("engine", 60, "numeric_numeric", 0, {"control": protocol})
    assert entry["family"] == "numeric" and entry["enum_member"] == "NUMERIC"
    assert entry["parameter"]["minimum"] == 0 and entry["parameter"]["maximum"] == 9


@pytest.mark.parametrize(
    "phrase",
    [
        "send numeric 10",
        "post number ten",
        "issue numeric -1",
        "send number one zero",
        "send number 1 if the engine stops",
        "do not post number 1",
        "issue number 1 twice",
        "send number 1 on accessory 3",
        "post number E",
        "send numeric 9999",
    ],
)
def test_numeric_keys_do_not_guess_digits_targets_or_partial_requests(phrase):
    assert local_control(phrase, CommandContext("engine", 737)) is None


@pytest.mark.parametrize("command", ["send aux one", "issue numeric zero"])
def test_aux_and_numeric_keys_cannot_write_in_read_only_session(command):
    from pytrain_mcp.ai.models import ModelTurn

    provider = ScriptedProvider(ModelTurn("The session is read-only."))
    result, backend = asyncio.run(
        run(
            provider,
            command,
            write=False,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=ControlApprovalPolicy(),
        )
    )
    assert result.status == "completed"
    assert not backend.events
    assert all(event.invocation.read_only for event in result.executions)
