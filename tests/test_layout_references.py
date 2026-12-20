"""Layout follow-ups keep one verified identity per scope, never an action or approval."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def layout():
    backend = DemoBackend()
    backend._rows["switch"].append(
        {**backend._rows["switch"][0], "tmcc_id": 12, "road_name": "Yard turnout"}
    )
    return backend


def interpreter(client, *, provider=None, approve=None, remember=True):
    return CommandInterpreter(
        client,
        provider or ScriptedProvider(),
        write=True,
        fast_controls=True,
        remember_control_target=remember,
        approve=approve or AsyncMock(return_value=True),
        max_tool_calls=20,
    )


def controls(result):
    return [e.invocation for e in result.executions if not e.invocation.read_only]


def test_layout_scopes_remember_independent_targets_across_engine_selection_changes():
    async def exercise():
        backend = layout()
        approve = AsyncMock(return_value=True)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            commands = interpreter(client, approve=approve)
            for text in ("Throw switch 12 out", "Activate route 2", "Aux1 on accessory 3"):
                result = await commands.execute(text, context=CommandContext("engine", 60))
                assert result.status == "completed", result.text
            expected = {
                "throw thru": ("set_switch", 12, "position", "thru"),
                "run route again": ("fire_route", 2, None, None),
                "turn aux2 off": ("control_accessory", 3, "command", "aux2_off"),
            }
            for text, (tool, address, key, value) in expected.items():
                result = await commands.execute(text, context=CommandContext("engine", 737))
                assert result.status == "completed" and result.model_requests == 0, result.text
                writes = controls(result)
                assert len(writes) == 1 and writes[0].name == tool
                assert writes[0].arguments["tmcc_id"] == address
                if key:
                    assert writes[0].arguments[key] == value
            assert {scope: row["tmcc_id"] for scope, row in commands.layout_references.items()} == {
                "switch": 12,
                "route": 2,
                "accessory": 3,
            }
            assert approve.await_count == 6
            copy = commands.layout_references
            copy["switch"]["tmcc_id"] = 99
            assert commands.layout_references["switch"]["tmcc_id"] == 12
            commands.clear_context()
            assert not commands.layout_references
            assert (await commands.execute("throw thru")).status == "error"

    asyncio.run(exercise())


@pytest.mark.parametrize("phrase", ["throw thru", "fire route again", "aux1 off"])
def test_missing_layout_reference_never_guesses_a_target_or_requests_a_model(phrase):
    async def exercise():
        provider = ScriptedProvider()
        approve = AsyncMock(return_value=True)
        async with Client(create_server(layout(), write=True, demo=True)) as client:
            commands = interpreter(client, provider=provider, approve=approve)
            result = await commands.execute(phrase, context=CommandContext("engine", 60))
            assert result.status == "error" and "Specify its TMCC ID" in result.text
            assert not controls(result) and not provider.requests
            approve.assert_not_called()

    asyncio.run(exercise())


@pytest.mark.parametrize("change", ["delete", "decline"])
def test_missing_or_declined_switch_reference_is_forgotten_without_submission(change):
    async def exercise():
        backend = layout()
        approve = AsyncMock(return_value=True)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            commands = interpreter(client, approve=approve)
            assert (await commands.execute("throw switch 12 out")).status == "completed"
            if change == "delete":
                backend._rows["switch"].pop()
            else:
                approve.return_value = False
            result = await commands.execute("throw thru")
            assert result.status != "completed"
            assert not any(e.status in {"submitted", "simulated"} for e in result.executions)
            assert not commands.layout_references
            assert "Specify its TMCC ID" in (await commands.execute("throw out")).text

    asyncio.run(exercise())


def test_successful_single_state_query_supplies_reference_but_multi_target_query_does_not():
    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call("get_component_state", {"scope": "switch", "tmcc_id": 12}),)),
            ModelTurn("Switch 12 is available."),
            ModelTurn(calls=(call("get_component_state", {"scope": "switch", "tmcc_id": 1}, "a"),)),
            ModelTurn(
                calls=(call("get_component_state", {"scope": "switch", "tmcc_id": 12}, "b"),)
            ),
            ModelTurn("Both switches are available."),
        )
        async with Client(create_server(layout(), write=True, demo=True)) as client:
            commands = interpreter(client, provider=provider)
            assert (await commands.execute("Show switch 12")).status == "completed"
            assert controls(await commands.execute("throw out"))[0].arguments["tmcc_id"] == 12
            assert (await commands.execute("Compare switches 1 and 12")).status == "completed"
            assert "switch" not in commands.layout_references
            assert not controls(await commands.execute("throw thru"))

    asyncio.run(exercise())


def test_explicit_new_layout_target_failure_does_not_reuse_an_older_target():
    async def exercise():
        async with Client(create_server(layout(), write=True, demo=True)) as client:
            commands = interpreter(client)
            assert (await commands.execute("throw switch 12 out")).status == "completed"
            assert (await commands.execute("throw switch 99 out")).status != "completed"
            assert not commands.layout_references
            assert not controls(await commands.execute("throw thru"))

    asyncio.run(exercise())


def test_compound_layout_clauses_bind_the_new_target_before_any_write():
    async def exercise():
        async with Client(create_server(layout(), write=True, demo=True)) as client:
            commands = interpreter(client)
            result = await commands.execute("Throw switch 12 out then throw thru")
            assert result.status == "completed", result.text
            assert [write.arguments for write in controls(result)] == [
                {"tmcc_id": 12, "position": "out"},
                {"tmcc_id": 12, "position": "thru"},
            ]
            assert commands.layout_references["switch"]["tmcc_id"] == 12

    asyncio.run(exercise())


def test_disabled_reference_memory_never_retains_layout_targets():
    async def exercise():
        async with Client(create_server(layout(), write=True, demo=True)) as client:
            commands = interpreter(client, remember=False)
            assert (await commands.execute("throw switch 12 out")).status == "completed"
            assert not commands.layout_references
            assert not controls(await commands.execute("throw thru"))

    asyncio.run(exercise())


def test_gui_layout_selection_replaces_its_scope_without_guessing_an_engine():
    async def exercise():
        from pytrain_mcp.session import SessionController

        backend = layout()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            commands = interpreter(client)
            session = SessionController(commands, selection=CommandContext("engine", 60))
            assert (await session.submit("throw switch 1 out")).result.status == "completed"
            await session.select_layout("switch", 12)
            assert session.state.selection is None
            response = await session.submit("throw thru")
            assert not response.error
            assert controls(response.result)[0].arguments == {"tmcc_id": 12, "position": "thru"}
            assert commands.layout_references["switch"] == {"scope": "switch", "tmcc_id": 12}
            await session.select_layout("switch", None)
            assert not controls((await session.submit("throw out")).result)
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "scope,address,phrase",
    [
        ("switch", 12, "Throw switch 12 out"),
        ("route", 2, "Activate route 2"),
        ("accessory", 3, "Aux1 on accessory 3"),
    ],
)
def test_layout_identity_does_not_require_a_known_operating_state(scope, address, phrase):
    async def exercise():
        backend = layout()
        row = next(r for r in backend._rows[scope] if r["tmcc_id"] == address)
        row["is_known"] = False
        row["state"] = None
        async with Client(create_server(backend, write=True, demo=True)) as client:
            commands = interpreter(client)
            result = await commands.execute(phrase)
            assert result.status == "completed", result.text
            assert result.model_requests == 0
            assert len(controls(result)) == 1
            assert controls(result)[0].arguments["tmcc_id"] == address
            assert commands.layout_references[scope]["tmcc_id"] == address

    asyncio.run(exercise())


def test_native_switch_with_unknown_position_uses_exact_roster_identity(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from test_native import Runtime, State, make_backend

    from pytrain_mcp.session import SessionController

    state = State("SWITCH", 12, raw={"state": None}, known=False)
    state.road_name = "Lower Passing East"
    runtime = Runtime(states=[state])
    backend = make_backend(runtime, server="localhost", write=True)
    send = Mock()
    builder = Mock(return_value=SimpleNamespace(send=send, data=0))
    monkeypatch.setattr("pytrain_mcp.controls.build_request", builder)

    async def exercise():
        await backend.start()
        try:
            async with Client(create_server(backend, write=True)) as client:
                commands = interpreter(client)
                session = SessionController(commands)
                result = (await session.submit("- Throw switch 12 out.")).result
                assert result.status == "completed", result.text
                send.assert_called_once_with()
                assert builder.call_args.args[:3] == ("switch", 12, "out")
                assert builder.call_args.args[4]["is_known"] is False
                assert builder.call_args.args[4]["state"] is None
                runtime.store.states.pop(("SWITCH", 12))
                missing = (await session.submit("throw through")).result
                assert missing.status != "completed" and not controls(missing)
                assert not commands.layout_references
                assert send.call_count == 1
        finally:
            await backend.aclose()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "scope,address,initial,followup",
    [
        ("switch", 12, "throw switch 12 out", "throw through"),
        ("route", 2, "activate route 2", "run route again"),
        ("accessory", 3, "aux1 on accessory 3", "aux2 off"),
    ],
)
@pytest.mark.parametrize("when", ["before_followup", "during_approval"])
def test_numbered_layout_metadata_changes_do_not_change_the_requested_address(
    scope, address, initial, followup, when
):
    async def exercise():
        backend = layout()
        approve = AsyncMock(return_value=True)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            commands = interpreter(client, approve=approve)
            assert (await commands.execute(initial)).status == "completed"

            def rename():
                row = next(r for r in backend._rows[scope] if r["tmcc_id"] == address)
                row.update(road_name="Edited component name", road_number="0012", is_known=False)

            if when == "before_followup":
                rename()
            else:

                async def rename_during_approval(_invocation):
                    rename()
                    return True

                approve.side_effect = rename_during_approval
            result = await commands.execute(followup)
            assert result.status == "completed", result.text
            assert len(controls(result)) == 1
            assert controls(result)[0].arguments["tmcc_id"] == address

    asyncio.run(exercise())
