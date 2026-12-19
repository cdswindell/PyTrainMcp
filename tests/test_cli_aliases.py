"""Single-dash PyTrain conventions and existing double-dash forms are equivalent."""

import pytest

from pytrain_mcp import chat
from pytrain_mcp.__main__ import _parse_args as parse_server


@pytest.mark.parametrize("parser", [chat._parse_args, parse_server])
@pytest.mark.parametrize(
    "single,double",
    [
        (["-demo"], ["--demo"]),
        (["-client"], ["--client"]),
        (["-discover"], ["--discover"]),
        (["-server", "host:5110"], ["--server", "host:5110"]),
        (["-base"], ["--base"]),
        (
            ["-base", "192.168.1.124", "-ser2", "-echo", "-debug"],
            ["--base", "192.168.1.124", "--ser2", "--echo", "--debug"],
        ),
        (
            ["-client", "-write", "-startup-timeout", "60"],
            ["--client", "--write", "--startup-timeout", "60"],
        ),
    ],
)
def test_shared_options_match(parser, single, double):
    assert vars(parser(single)) == vars(parser(double))


@pytest.mark.parametrize(
    "single,double",
    [
        (["-write"], ["--write"]),
        (["-confirm-all"], ["--confirm-all"]),
        (["-model", "example-model"], ["--model", "example-model"]),
        (["-ai-timeout", "60"], ["--ai-timeout", "60"]),
        (["-command", "List my diesels"], ["--command", "List my diesels"]),
        (["-history-turns", "0"], ["--history-turns", "0"]),
        (["-trace"], ["--trace"]),
        (["-no-control-context"], ["--no-control-context"]),
        (["-no-fast-controls"], ["--no-fast-controls"]),
        (["-engine", "37"], ["--engine", "37"]),
        (["-train", "1"], ["--train", "1"]),
    ],
)
def test_chat_options_match(single, double):
    assert vars(chat._parse_args(single)) == vars(chat._parse_args(double))


@pytest.mark.parametrize("parser", [chat._parse_args, parse_server])
@pytest.mark.parametrize("option", ["-h", "-help", "--help"])
def test_help_forms_exit_without_startup(parser, option, capsys):
    with pytest.raises(SystemExit) as exc:
        parser([option])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "[-write]" in help_text
    assert "[-demo" in help_text or "-demo |" in help_text


@pytest.mark.parametrize("option", ["-version", "--version"])
def test_mcp_version_forms(option, capsys):
    with pytest.raises(SystemExit) as exc:
        parse_server([option])
    assert exc.value.code == 0
    assert "pytrain-mcp" in capsys.readouterr().out


@pytest.mark.parametrize("parser", [chat._parse_args, parse_server])
@pytest.mark.parametrize(
    "options",
    [
        ["-demo", "-client"],
        ["-client", "-base"],
        ["-client", "-ser2"],
        ["-demo", "-debug"],
        ["-client", "-startup-timeout", "nan"],
    ],
)
def test_single_dash_keeps_startup_validation(parser, options):
    with pytest.raises(SystemExit) as exc:
        parser(options)
    assert exc.value.code == 2


def test_chat_single_dash_selection_conflict_is_rejected():
    with pytest.raises(SystemExit) as exc:
        chat._parse_args(["-engine", "37", "-train", "1"])
    assert exc.value.code == 2


@pytest.mark.parametrize("program", ["pytrain-mcp", "pytrain-chat", "pytrain-voice"])
def test_all_standalone_programs_default_to_client_discovery(program):
    from pytrain_mcp.voice import _voice_options

    args = (
        parse_server([])
        if program == "pytrain-mcp"
        else chat._parse_args(
            [],
            prog=program,
            configure_parser=_voice_options if program == "pytrain-voice" else None,
        )
    )
    assert args.discover is True
    assert args.base is None and args.server is None and args.demo is False
    assert args.write is False
