"""Interactive natural-language console; PyTrain commands stay local to MCP."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

from mcp import Client, StdioServerParameters

from .__main__ import _timeout
from .ai import AIError, CommandContext, CommandInterpreter
from .ai.approval import SPEED_TOOLS, requires_confirmation
from .ai.models import ToolInvocation
from .ai.providers.openai import DEFAULT_MODEL, OpenAIProvider
from .demo import DemoBackend
from .server import create_server
from .startup import add_connection_options, finalize_connection_options


def _id(value: str) -> int:
    try:
        address = int(value)
        if 1 <= address <= 9999:
            return address
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("TMCC ID must be between 1 and 9999.")


def _parse_args(
    argv: list[str] | None, *, prog="pytrain-chat", configure_parser=None
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        add_help=False,
        prog=prog,
        description="Interpret model railroad commands via local PyTrain MCP.",
    )
    parser.add_argument(
        "-h", "-help", "--help", action="help", help="Show this help message and exit."
    )
    add_connection_options(parser, require_mode=False)
    parser.epilog = "With no connection options, discover an existing PyTrain server (client mode)."
    parser.add_argument(
        "-write",
        "--write",
        action="store_true",
        help="Enable writes; only speed increases require confirmation.",
    )
    parser.add_argument(
        "-confirm-all",
        "--confirm-all",
        action="store_true",
        help="Confirm every live write, instead of only speed increases.",
    )
    parser.add_argument(
        "-no-fast-controls",
        "--no-fast-controls",
        action="store_true",
        help="Disable local parsing of simple controls; use the model instead.",
    )
    parser.add_argument(
        "-model", "--model", help="Override PYTRAIN_MCP_MODEL and the default model."
    )
    parser.add_argument(
        "-ai-timeout", "--ai-timeout", type=_timeout, default=45.0, metavar="SECONDS"
    )
    parser.add_argument(
        "-startup-timeout", "--startup-timeout", type=_timeout, default=30.0, metavar="SECONDS"
    )
    parser.add_argument(
        "-command", "--command", metavar="TEXT", help="Process one command, then exit."
    )
    parser.add_argument(
        "-history-turns",
        "--history-turns",
        type=int,
        choices=range(21),
        default=6,
        metavar="N",
        help="Remember up to N query exchanges (0–20; default 6; 0 disables history).",
    )
    parser.add_argument(
        "-no-control-context",
        "--no-control-context",
        action="store_true",
        help="Do not remember the last approved engine/train control target.",
    )
    parser.add_argument(
        "-trace", "--trace", action="store_true", help="Show local MCP calls and results."
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "-engine", "--engine", type=_id, metavar="TMCC_ID", help="Set the selected engine."
    )
    selection.add_argument(
        "-train", "--train", type=_id, metavar="TMCC_ID", help="Set the selected train."
    )
    if configure_parser is not None:
        configure_parser(parser)
    return finalize_connection_options(parser, parser.parse_args(argv), default_client=True)


def _target(args, *, source_launcher: Path | None = None):
    if args.demo:
        return create_server(DemoBackend(), demo=True, write=args.write)
    # This is an external standalone console, not an embedded GUI. Reuse the
    # tested stdio launcher for native startup, sync and shielded shutdown.
    # The checkout launcher explicitly supplies its sibling MCP script.
    # Do not rely on an installed (possibly stale) pytrain_mcp or the cwd.
    cmd = [str(source_launcher.resolve())] if source_launcher else ["-m", "pytrain_mcp"]
    cmd.extend(["--startup-timeout", str(args.startup_timeout)])
    if args.server is not None:
        cmd.extend(["--server", args.server])
    elif args.base is not None:
        cmd.append("--base")
        if args.base:
            cmd.append(args.base)
    else:
        cmd.append("--discover")
    for option in ("ser2", "echo", "debug"):
        if getattr(args, option):
            cmd.append(f"--{option}")
    if args.write:
        cmd.append("--write")
    # The SDK does not inherit PYTHONPATH by default. Preserve an explicitly
    # configured source dependency path (e.g. a PyTrain checkout), but do not
    # pass the AI key or the rest of the parent environment to the MCP process.
    env = (
        {"PYTHONPATH": os.environ["PYTHONPATH"]}
        if source_launcher and os.environ.get("PYTHONPATH")
        else None
    )
    return StdioServerParameters(command=sys.executable, args=cmd, env=env)


async def _approve_live(
    invocation: ToolInvocation, *, read_line=None, confirm_all=False, preview_speed=None
) -> bool:
    # The user selects a local policy; a model never chooses its approval class.
    # Piped input still cannot authorize live writes, including sounds and reset.
    if not sys.stdin.isatty():
        print("Live writes require an interactive terminal.", file=sys.stderr)
        return False
    preview = None
    if not confirm_all and invocation.name in SPEED_TOOLS and requires_confirmation(invocation):
        if preview_speed is not None:
            try:
                preview = await preview_speed(invocation)
            except Exception:
                pass
    if not confirm_all and not requires_confirmation(invocation, preview):
        return True
    print(
        "LIVE CONTROL: "
        + invocation.name
        + " "
        + json.dumps(invocation.arguments, ensure_ascii=True, sort_keys=True),
        file=sys.stderr,
    )
    try:
        prompt = "Submit this command? [y/N] "
        answer = await read_line(prompt) if read_line else input(prompt)
        return answer.strip().lower() in {"y", "yes"}
    except (EOFError, OSError):
        return False


async def _approve_demo(_invocation: ToolInvocation) -> bool:
    return True


_HELP = (
    "Enter a natural-language command or question. /engine ID, /train ID, "
    "/clear, /echo [on|off], /help or /quit (also quit or q). "
    "Query follow-ups use recent history; /clear forgets all targets and history."
)


def _selection(text: str) -> CommandContext | None:
    if text == "/clear":
        return None
    parts = text.split()
    if len(parts) != 2 or parts[0] not in ("/engine", "/train"):
        raise ValueError("Use /engine ID, /train ID or /clear.")
    try:
        return CommandContext(parts[0][1:], _id(parts[1]))
    except argparse.ArgumentTypeError as exc:
        raise ValueError(str(exc)) from None


def _print_result(result, trace):
    for event in result.executions:
        if trace or not event.invocation.read_only:
            call = event.invocation
            line = (
                f"MCP {call.name} {json.dumps(call.arguments, ensure_ascii=True)}: {event.status}"
            )
            if trace:
                line += " " + json.dumps(event.output, ensure_ascii=True)
            print(line, file=sys.stderr)
    print(result.text)
    if result.status != "completed":
        print(f"Command status: {result.status}", file=sys.stderr)


def _echo_request(text: str) -> bool | None:
    """Recognize complete local diagnostic requests, never partial AI commands."""
    text = " ".join(text.casefold().split()).rstrip(".!?")
    text = re.sub(r"^please\s+", "", text)
    if text in {"/noecho", "/echooff"}:
        return False
    if text.startswith("/echo"):
        text = text[1:]
    feature = r"(?:pytrain )?(?:command )?echo(?:ing)?"
    if re.fullmatch(feature, text):
        return True
    for enabled, state, verbs in (
        (True, "on", "enable|start|turn on"),
        (False, "off", "disable|stop|turn off"),
    ):
        if any(
            re.fullmatch(pattern, text)
            for pattern in (
                rf"{feature} {state}",
                rf"(?:{verbs}) (?:the )?{feature}",
                rf"turn (?:the )?{feature} {state}",
            )
        ):
            return enabled
    return None


async def _set_command_echo(client, enabled: bool) -> bool:
    result = await client.call_tool("set_command_echo", {"enabled": enabled})
    if result.is_error or not isinstance(result.structured_content, dict):
        raise AIError("Could not change command echo. Check or restart the native MCP connection.")
    actual = result.structured_content.get("enabled")
    if actual is not enabled:
        raise AIError("PyTrain did not confirm the requested command echo setting.")
    return actual


def _selection_request(command):
    match = re.fullmatch(
        r"\s*(?:please\s+)?(?:select|choose|focus on)\s+(.+?)[.!?]*\s*", command, re.IGNORECASE
    )
    if not match:
        return None
    target = re.sub(r"^(?:the|my)\s+", "", match.group(1), flags=re.IGNORECASE).strip()
    exact = re.fullmatch(r"(engine|train)\s+(?:TMCC(?: ID)?\s+)?#?(\d+)", target, re.IGNORECASE)
    if exact:
        return {"scope": exact.group(1).casefold(), "tmcc_id": int(exact.group(2))}
    scope = "train" if target.casefold().startswith("train ") else "engine"
    if scope == "train":
        target = target[6:].strip()
    return {"query": target, "scope": scope}


async def _console(args, interpreter, *, set_echo=None, read_command=None, on_timing=None):
    context = (
        CommandContext("engine", args.engine)
        if args.engine is not None
        else CommandContext("train", args.train)
        if args.train is not None
        else None
    )

    async def process(command):
        nonlocal context
        selection = _selection_request(command)
        if selection is not None:
            try:
                context = await interpreter.resolve_selection(**selection)
            except (AIError, ValueError) as exc:
                context = None
                interpreter.clear_reference()
                print(str(exc), file=sys.stderr)
                return 1
            print(f"Selected {context.scope} {context.tmcc_id}.")
            return 0
        echo = _echo_request(command)
        echo_slash = command.strip().casefold().partition(" ")[0] in {
            "/echo",
            "/echooff",
            "/noecho",
        }
        if echo is not None or echo_slash:
            if echo is None:
                print("Use /echo [on|off].", file=sys.stderr)
                return 1
            if args.demo:
                print(
                    "PyTrain command echo is unavailable in demo mode; use -trace.", file=sys.stderr
                )
                return 1
            if set_echo is None:
                print("Command echo is unavailable in this console connection.", file=sys.stderr)
                return 1
            try:
                actual = await set_echo(echo)
                if actual is not echo:
                    raise AIError("PyTrain did not confirm the command echo setting.")
            except Exception:
                print(
                    "Could not change command echo. Check or restart the native MCP connection.",
                    file=sys.stderr,
                )
                return 1
            args.echo = actual
            print(f"PyTrain command echo {'enabled' if actual else 'disabled'}.")
            return 0
        started = time.perf_counter()
        try:
            result = await interpreter.execute(command, context=context)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        finally:
            if on_timing is not None:
                on_timing(
                    "interpretation/control including approval", time.perf_counter() - started
                )
        if on_timing is not None:
            for phase, seconds in result.timings:
                on_timing(phase, seconds)
            path = (
                "local"
                if result.local_control
                else "model"
                if result.model_requests
                else "preflight"
            )
            print(
                f"Voice control | {path} path | model requests: {result.model_requests}",
                file=sys.stderr,
            )
        _print_result(result, args.trace)
        return 0 if result.status == "completed" else 1

    if args.command is not None:
        return await process(args.command)

    print(_HELP)
    while True:
        try:
            last = interpreter.last_control_target
            label = (
                f"last {last.scope} {last.tmcc_id}"
                if last
                else f"{context.scope} {context.tmcc_id}"
                if context
                else "no selection"
            )
            prompt = f"PyTrain [{label}]> "
            text = (await read_command(prompt) if read_command else input(prompt)).strip()
        except EOFError:
            return 0
        if not text:
            continue
        if text.casefold() in {"/quit", "quit", "q"}:
            return 0
        if text == "/help":
            print(_HELP)
        elif text.casefold().split()[0] in {"/echo", "/echooff", "/noecho"}:
            await process(text)
        elif text.startswith("/"):
            try:
                context = _selection(text)
                if text == "/clear":
                    interpreter.clear_context()
                else:
                    interpreter.clear_reference()
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
        else:
            await process(text)


async def _run(args, *, source_launcher: Path | None = None, console=None, approval_reader=None):
    provider = OpenAIProvider(model=args.model, timeout=args.ai_timeout)
    try:
        await provider.check_model()
        print(
            f"{'SIMULATED DEMO' if args.demo else 'LIVE LAYOUT'} | "
            f"{'write enabled' if args.write else 'read-only'} | model {args.model}",
            file=sys.stderr,
        )
        async with Client(
            _target(args, source_launcher=source_launcher),
            read_timeout_seconds=max(args.startup_timeout + 10, 35),
        ) as client:

            async def preview_speed(invocation):
                args = invocation.arguments
                result = await client.call_tool(
                    "preview_engine_speed",
                    {
                        "scope": args.get("scope", "engine"),
                        "tmcc_id": args["tmcc_id"],
                        "speed": args["speed"],
                    },
                )
                if result.is_error or not isinstance(result.structured_content, dict):
                    return None
                return result.structured_content

            async def approve(invocation):
                return await _approve_live(
                    invocation,
                    read_line=approval_reader,
                    confirm_all=args.confirm_all,
                    preview_speed=preview_speed,
                )

            interpreter = CommandInterpreter(
                client,
                provider,
                write=args.write,
                demo=args.demo,
                approve=_approve_demo if args.demo else approve,
                model_timeout=args.ai_timeout,
                history_turns=args.history_turns,
                remember_control_target=not args.no_control_context,
                fast_controls=not args.no_fast_controls,
                max_tool_calls=16,  # Three preflighted clauses plus fresh identity checks.
            )

            async def set_echo(enabled):
                return await _set_command_echo(client, enabled)

            return await (console or _console)(args, interpreter, set_echo=set_echo)
    finally:
        await provider.aclose()


def _load_env(*, source_launcher: Path | None = None) -> None:
    # Select exactly one file; never search parent directories or the host's
    # package installation. The standalone MCP server does not load this file.
    directory = source_launcher.resolve().parents[1] if source_launcher else Path.cwd()
    path = directory / ".env"
    if not path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        raise AIError(
            "Loading .env requires pip install -r requirements.txt from the checkout, "
            "or the openai package extra with a package installation."
        ) from None
    load_dotenv(dotenv_path=path, override=False, interpolate=False)


def main(argv: list[str] | None = None, *, source_launcher: Path | None = None) -> int:
    args = _parse_args(argv)
    try:
        _load_env(source_launcher=source_launcher)
        args.model = args.model or os.environ.get("PYTRAIN_MCP_MODEL") or DEFAULT_MODEL
        return asyncio.run(_run(args, source_launcher=source_launcher))
    except KeyboardInterrupt:
        print("Cancelled. Check layout state if a live command was in progress.", file=sys.stderr)
        return 130
    except AIError as exc:
        print(f"PyTrain chat: {exc}", file=sys.stderr)
    except Exception:
        print("PyTrain chat failed. Check MCP connection and configuration.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
