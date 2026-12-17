"""Launch a local stdio MCP server with an explicit layout connection mode."""

import argparse
import asyncio
import math
import os
import sys
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import anyio

from .backend import BackendError
from .demo import DemoBackend
from .server import create_server
from .startup import add_connection_options, finalize_connection_options


def _timeout(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Enter a positive number of seconds.") from None
    if not math.isfinite(seconds) or not 0 < seconds <= 600:
        raise argparse.ArgumentTypeError("Timeout must be greater than 0 and at most 600 seconds.")
    return seconds


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        add_help=False,
        prog="pytrain-mcp",
        description="Model Context Protocol server for PyTrain (stdio transport).",
    )
    parser.add_argument(
        "-h", "-help", "--help", action="help", help="Show this help message and exit."
    )
    add_connection_options(parser, require_mode=True)
    parser.add_argument(
        "-startup-timeout",
        "--startup-timeout",
        type=_timeout,
        default=30.0,
        metavar="SECONDS",
        help="Maximum wait for PyTrain startup and initial synchronization (default: 30).",
    )
    parser.add_argument(
        "-write", "--write", action="store_true", help="Enable layout control tools."
    )
    try:
        installed_version = version("pytrain-mcp")
    except PackageNotFoundError:
        installed_version = "development"
    parser.add_argument(
        "-version", "--version", action="version", version=f"%(prog)s {installed_version}"
    )
    return finalize_connection_options(parser, parser.parse_args(argv), default_client=False)


def _configure_native_logging() -> None:
    # This is a dedicated native subprocess. Initialize PyTrain's shared root
    # logger first so MCP's basicConfig does not install a second console
    # handler. Keep diagnostics off protocol stdout, including early startup.
    os.environ["PYTRAIN_DISABLE_SELF_UPDATE"] = "1"
    try:
        from pytrain.utils.logging_manager import LoggingManager
    except ImportError:
        raise BackendError(
            "Native PyTrain logging unavailable; install compatible PyTrain in this environment."
        ) from None
    if not LoggingManager.initialize(console_log_output="stderr"):
        raise BackendError("Could not initialize PyTrain logging.")


async def _serve(args: argparse.Namespace) -> None:
    if args.demo:
        await create_server(DemoBackend(), demo=True, write=args.write).run_stdio_async()
        return

    # The optional PyTrain library is not imported in demo mode.
    from .native import NativeBackend

    try:
        backend = NativeBackend(
            server=args.server,
            discover=args.discover,
            base=args.base,
            ser2=args.ser2,
            echo=args.echo,
            debug=args.debug,
            startup_timeout=args.startup_timeout,
            write=args.write,
        )
    except ValueError as exc:
        raise BackendError(str(exc)) from None

    _configure_native_logging()

    @asynccontextmanager
    async def lifespan(_server):
        # SDK 2.3 claims stdin/stdout before entering this lifespan, so
        # PyTrain startup/shutdown and background prints stay off the MCP wire.
        try:
            await backend.start()
            yield None
        finally:
            try:
                with anyio.CancelScope(shield=True):
                    await backend.aclose()
            finally:
                sys.stdout.flush()

    try:
        await create_server(
            backend,
            lifespan=lifespan,
            write=args.write,
            echo_control=backend.set_command_echo,
            speed_preview=backend.preview_engine_speed,
        ).run_stdio_async()
    finally:
        # This is a dedicated MCP subprocess, not a reusable application
        # lifecycle. Keep background output off the wire during process exit,
        # including when a timed-out PyTrain daemon worker is still unwinding.
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        sys.stdout.flush()


def _backend_error(exc: BaseException) -> BackendError | None:
    if isinstance(exc, BackendError):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for child in exc.exceptions:
            if error := _backend_error(child):
                return error
    return None


def main(argv: list[str] | None = None) -> int:
    """Console entry point. Never print diagnostics on protocol stdout."""
    args = _parse_args(argv)
    try:
        from .environment import load_environment

        load_environment(Path.cwd() / ".env")
        asyncio.run(_serve(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        if error := _backend_error(exc):
            print(f"PyTrainMcp: {error}", file=sys.stderr)
        else:
            print(f"PyTrainMcp failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
