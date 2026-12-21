"""Shared sessions preserve control checks without owning a terminal or runtime."""

import asyncio
import os
import subprocess
import sys
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call
from test_session_startups import roster

from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.ai.approval import ControlApprovalPolicy
from pytrain_mcp.ai.models import ModelTurn, ToolInvocation
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController, roster_search_request, selection_request


def make_interpreter(client, *, approve=None, write=True):
    return CommandInterpreter(
        client,
        ScriptedProvider(),
        write=write,
        fast_controls=True,
        remember_control_target=True,
        approve=approve,
    )


def test_headless_session_selection_commands_echo_and_host_lifetime():
    async def exercise():
        backend = DemoBackend()
        events = []
        echo = AsyncMock(side_effect=lambda value: value)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                set_echo=echo,
                on_event=events.append,
            )
            assert session.state.target_label == "engine 60"
            assert (await session.submit("/engine 737")).exit_code == 0
            assert session.state.selection == CommandContext("engine", 737)
            assert (
                await session.submit("enable command echo")
            ).text == "PyTrain command echo enabled."
            assert session.state.echo
            assert (await session.submit("Reset")).result.status == "completed"
            assert backend.events[-1]["tmcc_id"] == 737
            assert session.state.target_label == "last engine 737"
            assert (await session.submit("/help")).kind == "help"
            assert (await session.submit("Q")).kind == "quit"
            assert any(e.kind == "response" and e.response.result is not None for e in events)
            assert any(e.kind == "timing" for e in events)
            await session.clear()
            assert session.state.target_label == "no selection"
            await session.close()
            await session.close()
            assert session.state.phase == "closed"
            assert not (await client.call_tool("list_engines", {})).is_error
            with pytest.raises(RuntimeError, match="closed"):
                await session.submit("Reset")

    asyncio.run(exercise())


@pytest.mark.parametrize("approved", [None, False, True])
def test_controller_does_not_add_or_bypass_write_authorization(approved):
    async def exercise():
        backend = DemoBackend()
        callback = AsyncMock(return_value=approved) if approved is not None else None
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=callback), selection=CommandContext("engine", 60)
            )
            result = (await session.submit("Reset")).result
        assert result.status == ("completed" if approved is True else "blocked")
        assert bool(backend.events) is (approved is True)

    asyncio.run(exercise())


def test_changed_gui_selection_cancels_active_and_queued_old_target_requests():
    async def exercise():
        entered = asyncio.Event()

        async def approve(_):
            entered.set()
            await asyncio.Event().wait()

        backend = DemoBackend()
        events = []
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = make_interpreter(client, approve=approve)
            session = SessionController(
                interpreter, selection=CommandContext("engine", 60), on_event=events.append
            )
            active = asyncio.create_task(session.submit("Reset"))
            await asyncio.wait_for(entered.wait(), 2)
            queued = asyncio.create_task(session.submit("Ring the bell once"))
            await asyncio.sleep(0)
            assert await session.select(CommandContext("train", 1), origin="gui")
            for task in (active, queued):
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert not backend.events
            assert session.state.selection == CommandContext("train", 1)
            interpreter.approve = AsyncMock(return_value=True)
            assert (await session.submit("Reset")).result.status == "completed"
            assert backend.events[-1]["scope"] == "train" and backend.events[-1]["tmcc_id"] == 1
            assert any(e.kind == "cancelled" for e in events)

    asyncio.run(exercise())


def test_rapid_selection_changes_do_not_interrupt_cancellation_cleanup_or_admit_old_focus():
    async def exercise():
        entered = asyncio.Event()
        cleaning = asyncio.Event()
        release = asyncio.Event()

        async def approve(_):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await release.wait()

        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=approve), selection=CommandContext("engine", 60)
            )
            active = asyncio.create_task(session.submit("Reset"))
            await asyncio.wait_for(entered.wait(), 2)
            first = asyncio.create_task(session.select(CommandContext("engine", 737)))
            await asyncio.wait_for(cleaning.wait(), 2)
            second = asyncio.create_task(session.select(CommandContext("train", 1)))
            await asyncio.sleep(0)
            with pytest.raises(asyncio.CancelledError):
                await session.submit("Reset")
            assert not active.done()
            release.set()
            assert await asyncio.wait_for(asyncio.gather(first, second), 2) == [False, True]
            with pytest.raises(asyncio.CancelledError):
                await active
            assert session.state.selection == CommandContext("train", 1)
            assert not backend.events

    asyncio.run(exercise())


def test_input_generation_rejects_stale_completed_transcription():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
            )
            captured = session.state.generation
            await session.select(CommandContext("engine", 737), origin="gui")
            with pytest.raises(asyncio.CancelledError):
                await session.submit("Reset", expected_generation=captured)
            assert not backend.events
            assert (
                await session.submit("Reset", expected_generation=session.state.generation)
            ).result.status == "completed"
            assert backend.events[-1]["tmcc_id"] == 737

    asyncio.run(exercise())


def test_ui_selection_rejection_keeps_displayed_target_and_does_not_send_a_control():
    async def exercise():
        backend = DemoBackend()
        host = AsyncMock(side_effect=RuntimeError("private unsaved panel details"))
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                request_selection=host,
            )
            response = await session.submit("Select engine 737")
            assert response.error and "private" not in response.text
            assert session.state.selection == CommandContext("engine", 60)
            assert not backend.events
            host.assert_awaited_once_with(CommandContext("engine", 737))

    asyncio.run(exercise())


def test_observer_mutation_or_failure_does_not_change_receipt_or_delivery(caplog):
    async def exercise():
        backend = DemoBackend()

        def observer(event):
            if event.response and event.response.result:
                event.response.result.executions[-1].invocation.arguments["tmcc_id"] = 9999
            raise RuntimeError("private secret")

        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                on_event=observer,
            )
            response = await session.submit("Reset")
            assert response.result.executions[-1].invocation.arguments["tmcc_id"] == 60
            assert backend.events[-1]["tmcc_id"] == 60

    asyncio.run(exercise())
    assert "private secret" not in caplog.text


def test_shared_approval_policy_works_without_stdin_and_fails_closed_for_unknown_speed():
    async def exercise():
        bell = ToolInvocation(
            "set_engine_bell", {"scope": "engine", "tmcc_id": 60, "state": "ding"}, False, "bell"
        )
        speed = ToolInvocation(
            "set_engine_speed", {"scope": "engine", "tmcc_id": 60, "speed": 10}, False, "speed"
        )
        assert await ControlApprovalPolicy()(bell)
        assert not await ControlApprovalPolicy()(speed)
        reader = AsyncMock(return_value=True)
        preview = AsyncMock(
            return_value={
                "scope": "engine",
                "tmcc_id": 60,
                "requested_speed": 10,
                "current_speed": 20,
                "target_speed": 20,
            }
        )
        assert await ControlApprovalPolicy(preview_speed=preview, request_approval=reader)(speed)
        reader.assert_not_called()
        assert await ControlApprovalPolicy(confirm_all=True, request_approval=reader)(bell)
        reader.assert_awaited_once()

    asyncio.run(exercise())


def test_session_import_does_not_load_terminal_audio_gui_or_native_runtime():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from pytrain_mcp.session import SessionController; "
            "assert not any(m in sys.modules for m in ("
            "'pytrain_mcp.chat','pytrain_mcp.voice','pytrain_ui','PySide6',"
            "'sounddevice','openai','pytrain','mcp'))",
        ],
        env=dict(os.environ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("follow", [False, True])
@pytest.mark.parametrize("failure", ["missing_name", "rejected_display", "invalid_id"])
def test_failed_selection_blocks_followups_until_a_confirmed_target(failure, follow):
    async def exercise():
        backend = DemoBackend()
        approval = AsyncMock(return_value=True)
        host = AsyncMock(side_effect=lambda target: target)
        if failure == "rejected_display":
            host.side_effect = AIError("The display rejected the selection")
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=approval),
                selection=CommandContext("engine", 60),
                request_selection=host,
                follow_control_target=follow,
            )
            phrase = {
                "missing_name": "Select my new track switcher",
                "rejected_display": "Select engine 737",
                "invalid_id": "/engine invalid",
            }[failure]
            assert (await session.submit(phrase)).error
            assert session.state.selection == CommandContext("engine", 60)
            response = await session.submit("Start up")
            assert response.error and response.result.status == "blocked"
            assert "previous selection failed" in response.text
            assert not backend.events
            approval.assert_not_called()
            # Engine selection failures never disable the explicit global HALT path.
            assert (await session.submit("all stop")).result.status == "completed"
            assert backend.events[-1]["operation"] == "halt"
            host.side_effect = lambda target: target
            assert not (await session.submit("Select engine 737")).error
            assert (await session.submit("Start up")).result.status == "completed"
            assert backend.events[-1]["tmcc_id"] == 737
            assert not any(item.get("tmcc_id") == 60 for item in backend.events)
            await session.close()

    asyncio.run(exercise())


def test_gui_selection_can_recover_after_voice_resolution_failure():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                request_selection=AsyncMock(side_effect=lambda target: target),
                follow_control_target=True,
            )
            assert (await session.submit("Select missing engine")).error
            assert (await session.submit("Ring the bell once")).error
            assert not backend.events
            await session.select(CommandContext("engine", 737), origin="gui")
            assert (await session.submit("Ring the bell once")).result.status == "completed"
            assert backend.events[-1]["tmcc_id"] == 737
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "Select my Amtrak switcher.",
        "Could you select my Amtrak switcher?",
        "Would you please select my Amtrak switcher?",
        "Can you choose my Amtrak switcher?",
    ],
)
def test_conversational_selection_prefixes_stay_local(phrase):
    assert selection_request(phrase) == {"query": "Amtrak switcher", "scope": "engine"}


@pytest.mark.parametrize("owner", ["its", "it's"])
@pytest.mark.parametrize("prefix", ["", "- ", "-"])
def test_named_compound_with_speech_list_marker_uses_fresh_target(owner, prefix):
    async def exercise():
        backend = roster()
        provider = ScriptedProvider()
        approval = AsyncMock(return_value=True)
        host = AsyncMock(side_effect=lambda target: target)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=approval,
                max_tool_calls=16,
            )
            session = SessionController(
                interpreter,
                selection=CommandContext("engine", 737),
                request_selection=host,
                follow_control_target=True,
            )
            response = await session.submit(
                f"{prefix}Fire up my Biden engine and blow {owner} horn twice.",
                navigation=False,
            )
            assert not response.error
            assert response.result.local_control and response.result.model_requests == 0
            assert not provider.requests
            assert session.state.selection == CommandContext("engine", 88)
            host.assert_awaited_once_with(CommandContext("engine", 88))
            assert [event["tmcc_id"] for event in backend.events] == [88, 88, 88]
            assert [event["action"] for event in backend.events] == [
                "startup_delayed",
                "horn",
                "horn",
            ]
            assert approval.await_count == 2
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("- Do not start Biden.", "Do not start Biden."),
        ("-Do not start Biden.", "Do not start Biden."),
        ("- 20 steps", "- 20 steps"),
        ("-- Fire up Biden", "-- Fire up Biden"),
        ("- Fire up Biden\n- blow its horn twice", "- Fire up Biden\n- blow its horn twice"),
    ],
)
def test_speech_marker_normalization_preserves_negation_signs_and_multiple_lines(phrase, expected):
    async def exercise():
        backend = roster()
        provider = ScriptedProvider(ModelTurn("Please clarify."))
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
            )
            await session.submit(phrase, navigation=False)
            assert provider.requests[0][1] == expected
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("prefix", ["", "- ", "-"])
@pytest.mark.parametrize("position", ["out", "thru"])
def test_switch_direction_comes_from_position_not_throw_verb(prefix, position):
    async def exercise():
        backend = DemoBackend()
        backend._rows["switch"].append(
            {**backend._rows["switch"][0], "tmcc_id": 12, "road_name": "Test switch 12"}
        )
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 737),
            )
            response = await session.submit(f"{prefix}Throw switch 12 {position}")
            assert not response.error and response.result.model_requests == 0
            writes = [
                event for event in response.result.executions if not event.invocation.read_only
            ]
            assert len(writes) == 1
            assert writes[0].invocation.name == "set_switch"
            assert writes[0].invocation.arguments == {"tmcc_id": 12, "position": position}
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("scope", ["engine", "train"])
def test_ambiguous_selection_opens_host_roster_without_changing_the_target(scope):
    async def exercise():
        backend = DemoBackend()
        backend._rows[scope] = [
            {
                "scope": scope,
                "tmcc_id": address,
                "road_name": "Union Pacific GP35",
                "road_number": number,
                "control": "legacy",
                "is_known": True,
            }
            for address, number in [(53, "0753"), (72, "0742")]
        ]
        host = AsyncMock(side_effect=lambda target: target)
        roster_search = AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                request_selection=host,
                request_roster_search=roster_search,
            )
            response = await session.submit(
                "Select " + ("train " if scope == "train" else "") + "Union Pacific GP35"
            )
            assert response.error
            assert "53" in response.text and "0753" in response.text
            assert "72" in response.text and "0742" in response.text
            roster_search.assert_awaited_once_with(scope, "Union Pacific GP35")
            host.assert_not_called()
            assert session.state.selection == CommandContext("engine", 60)
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "claim",
    [
        "Selected the Amtrak switcher, TMCC ID 737.",
        "**Selected** the Amtrak switcher, TMCC ID 737.",
        "I've selected engine 737.",
        "I selected engine 737.",
    ],
)
def test_model_cannot_claim_selection_after_only_resolving_an_engine(claim):
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            ModelTurn(calls=(call("resolve_engine", {"tmcc_id": 737}),)),
            ModelTurn(claim),
        )
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client,
                    provider,
                    write=True,
                    fast_controls=True,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 60),
                request_selection=AsyncMock(side_effect=lambda target: target),
            )
            response = await session.submit("Bring up the Amtrak switcher on the controller")
            assert response.error and "selection did not change" in response.text
            assert session.state.selection == CommandContext("engine", 60)
            assert (await session.submit("Start up")).error
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_word_separating_commas_from_speech_still_route_locally():
    async def exercise():
        backend = DemoBackend()
        backend._rows["switch"].append({**backend._rows["switch"][0], "tmcc_id": 12})
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True))
            )
            response = await session.submit("- Throw, switch, 12, through.")
            assert not response.error and response.result.model_requests == 0
            writes = [e for e in response.result.executions if not e.invocation.read_only]
            assert writes[0].invocation.arguments == {"tmcc_id": 12, "position": "thru"}
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("phrase", ["Do it again", "repeat that", "please repeat the last command"])
def test_bare_repeat_never_reuses_an_earlier_action(phrase):
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
            )
            assert not (await session.submit("Start up")).error
            before = list(backend.events)
            response = await session.submit(phrase)
            assert response.error and "Specify the action" in response.text
            assert backend.events == before
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("scope", ["engine", "train"])
def test_missing_named_selection_opens_editable_roster_but_blocks_old_target(scope):
    async def exercise():
        backend = DemoBackend()
        host = AsyncMock(side_effect=lambda target: target)
        search = AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                request_selection=host,
                request_roster_search=search,
            )
            prefix = "train " if scope == "train" else ""
            response = await session.submit("Select my " + prefix + "new Pacific GP35")
            assert response.error and "No unique" in response.text
            search.assert_awaited_once_with(scope, "new Pacific GP35")
            host.assert_not_called()
            assert session.state.selection == CommandContext("engine", 60)
            blocked = await session.submit("Start up")
            assert blocked.error and not backend.events
            await session.select(CommandContext("engine", 737), origin="gui")
            started = await session.submit("Start up")
            assert not started.error
            assert backend.events[-1]["tmcc_id"] == 737
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase,scope,query",
    [
        ("Show my Pacific engines", "engine", "Pacific"),
        ("show all my Union Pacific engines", "engine", "Union Pacific"),
        ("Please list the Amtrak trains", "train", "Amtrak"),
        ("Find my GP35 locomotives", "engine", "GP35"),
    ],
)
def test_browse_roster_uses_host_search_without_resolving_or_selecting(phrase, scope, query):
    async def exercise():
        backend = DemoBackend()
        search = AsyncMock()
        host = AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = make_interpreter(client, approve=AsyncMock(return_value=True))
            session = SessionController(
                interpreter,
                selection=CommandContext("engine", 60),
                request_selection=host,
                request_roster_search=search,
            )
            response = await session.submit(phrase, navigation=False)
            assert response.kind == "roster" and not response.error
            search.assert_awaited_once_with(scope, query)
            host.assert_not_called()
            assert session.state.selection == CommandContext("engine", 60)
            assert not interpreter.provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "Do not show my Pacific engines",
        "Show my Pacific engines then start all engines",
        "Show my Pacific engines if the layout is stopped",
        "Show my Pacific engines\nstop engines",
    ],
)
def test_roster_browse_does_not_consume_a_negated_or_compound_prefix(phrase):
    assert roster_search_request(phrase) is None


def test_browse_without_a_host_retains_the_terminal_query_path():
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Reported Pacific engines."))
        async with Client(create_server(DemoBackend(), write=False)) as client:
            session = SessionController(CommandInterpreter(client, provider, fast_controls=True))
            response = await session.submit("Show my Pacific engines")
            assert response.kind == "result" and response.result.model_requests == 1
            assert provider.requests[0][1] == "Show my Pacific engines"
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("failure", ["lookup", "display", "exact_id"])
def test_transport_display_and_exact_id_errors_do_not_become_name_searches(failure):
    async def exercise():
        search = AsyncMock()
        host = AsyncMock(side_effect=RuntimeError("Display unavailable"))
        async with Client(create_server(DemoBackend(), write=True, demo=True)) as client:
            interpreter = make_interpreter(client, approve=AsyncMock(return_value=True))
            if failure == "lookup":
                interpreter.resolve_selection = AsyncMock(side_effect=AIError("Lookup unavailable"))
            session = SessionController(
                interpreter,
                selection=CommandContext("engine", 60),
                request_selection=host,
                request_roster_search=search,
            )
            phrase = "Select engine 9999" if failure == "exact_id" else "Select Demo Berkshire"
            response = await session.submit(phrase)
            assert response.error
            search.assert_not_called()
            await session.close()

    asyncio.run(exercise())


def test_roster_search_failure_keeps_controls_blocked_after_a_missing_selection():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 60),
                request_selection=AsyncMock(side_effect=lambda target: target),
                request_roster_search=AsyncMock(side_effect=RuntimeError("Roster unavailable")),
            )
            assert (await session.submit("Select missing engine")).error
            assert (await session.submit("Show my Pacific engines")).error
            assert (await session.submit("Start up")).error
            assert not backend.events and session.state.selection == CommandContext("engine", 60)
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("elapsed,expected", [(110, 737), (121, 88)])
def test_model_clarification_keeps_resolved_target_and_bounded_history(
    monkeypatch, elapsed, expected
):
    now = [100.0]
    monkeypatch.setattr("pytrain_mcp.session.monotonic", lambda: now[0])

    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call("resolve_engine", {"scope": "engine", "tmcc_id": 737}),)),
            ModelTurn("Which smoke level for engine 737?"),
            ModelTurn("Please specify the smoke setting."),
        )
        async with Client(create_server(roster(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(client, provider, write=True, history_turns=6)
            session = SessionController(interpreter, selection=CommandContext("engine", 88))
            await session.submit("Adjust the smoke on my Amtrak switcher")
            now[0] += elapsed
            await session.submit("High please")
            instructions, prompt, _ = provider.requests[-1]
            assert f'"tmcc_id": {expected}' in instructions
            assert ("Adjust the smoke on my Amtrak switcher" in prompt) == (expected == 737)
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "command,scope,address",
    [
        ("Throw switch 1 out", "switch", 1),
        ("Fire route 2", "route", 2),
        ("Turn aux one on accessory 3", "accessory", 3),
    ],
)
def test_layout_controls_commit_display_before_submission(command, scope, address):
    async def exercise():
        backend = DemoBackend()
        displayed = []

        async def select_layout(selected_scope, selected_address):
            assert not backend.events
            displayed.append((selected_scope, selected_address))

        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                request_selection=AsyncMock(side_effect=lambda context: context),
                request_layout_selection=select_layout,
                follow_control_target=True,
            )
            response = await session.submit(command)
            assert not response.error
            assert displayed == [(scope, address)]
            writes = [
                event for event in response.result.executions if not event.invocation.read_only
            ]
            assert len(writes) == 1 and writes[0].status == "simulated"
            assert writes[0].invocation.arguments["tmcc_id"] == address
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "command",
    ["Throw switch 1 out", "Fire route 2", "Turn aux one on accessory 3"],
)
def test_rejected_layout_display_commit_blocks_control(command):
    async def exercise():
        backend = DemoBackend()
        approve = AsyncMock(return_value=True)
        select_layout = AsyncMock(side_effect=AIError("Destination has unsaved changes"))
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=approve),
                request_selection=AsyncMock(side_effect=lambda context: context),
                request_layout_selection=select_layout,
                follow_control_target=True,
            )
            response = await session.submit(command)
            assert response.error
            select_layout.assert_awaited_once()
            approve.assert_not_awaited()
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "noun,scope",
    [
        ("engine", "engine"),
        ("engines", "engine"),
        ("Train", "train"),
        ("trains", "train"),
        ("Locomotive", "engine"),
        ("locomotives", "engine"),
    ],
)
@pytest.mark.parametrize("target", ["Biden {noun}", "{noun} Biden"])
def test_selection_separates_equipment_words_from_roster_names(noun, scope, target):
    assert selection_request("Select my " + target.format(noun=noun)) == {
        "scope": scope,
        "query": "Biden",
    }


@pytest.mark.parametrize("noun", ["engine", "train", "locomotive"])
def test_selection_of_only_equipment_category_requires_a_target(noun):
    with pytest.raises(ValueError, match="name or TMCC ID"):
        selection_request("Select my " + noun)


@pytest.mark.parametrize(
    "scope,noun",
    [
        ("engine", "engine"),
        ("engine", "engines"),
        ("train", "train"),
        ("train", "trains"),
        ("engine", "locomotive"),
        ("engine", "locomotives"),
    ],
)
def test_missing_named_selection_opens_roster_without_equipment_words(scope, noun):
    async def exercise():
        search = AsyncMock()
        async with Client(create_server(DemoBackend(), write=True, demo=True)) as client:
            session = SessionController(
                make_interpreter(client, approve=AsyncMock(return_value=True)),
                selection=CommandContext("engine", 737),
                request_selection=AsyncMock(side_effect=lambda target: target),
                request_roster_search=search,
            )
            response = await session.submit("Select my Missing Railway " + noun)
            assert response.error
            search.assert_awaited_once_with(scope, "Missing Railway")
            assert session.state.selection == CommandContext("engine", 737)
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "noun,scope", [("engine", "engine"), ("locomotive", "engine"), ("train", "train")]
)
def test_category_normalization_preserves_explicit_numbered_selection(noun, scope):
    assert selection_request("Select " + noun + " 737") == {"scope": scope, "tmcc_id": 737}


@pytest.mark.parametrize("word", ["engineering", "trainmaster", "drivetrain"])
def test_category_normalization_preserves_words_containing_category_names(word):
    assert selection_request("Select my " + word + " engine") == {"scope": "engine", "query": word}


@pytest.mark.parametrize(
    "noun,scope", [("engines", "engine"), ("locomotives", "engine"), ("trains", "train")]
)
def test_roster_browse_also_separates_equipment_words(noun, scope):
    assert roster_search_request("Show my " + noun + " Biden", allow_shorthand=True) == {
        "scope": scope,
        "query": "Biden",
    }
