"""Launch a local stdio MCP server with an explicit layout connection mode."""

import argparse
import asyncio
import math
import os
import sys
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

import anyio

from .backend import BackendError
from .demo import DemoBackend
from .server import create_server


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
        prog="pytrain-mcp",
        description="Model Context Protocol server for PyTrain (stdio transport).",
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--demo", action="store_true", help="Use a fictional, offline layout.")
    modes.add_argument(
        "--server",
        metavar="HOST[:PORT]",
        help="Connect as a client to an existing PyTrain server.",
    )
    modes.add_argument(
        "--discover", action="store_true", help="Explicitly discover an existing PyTrain server."
    )
    modes.add_argument(
        "--base",
        metavar="IP[:PORT]",
        help="Start PyTrain in direct Base mode. Do not use alongside another PyTrain server.",
    )
    parser.add_argument(
        "--startup-timeout",
        type=_timeout,
        default=30.0,
        metavar="SECONDS",
        help="Maximum wait for PyTrain startup and initial synchronization (default: 30).",
    )
    parser.add_argument("--write", action="store_true", help="Enable layout control tools.")
    try:
        installed_version = version("pytrain-mcp")
    except PackageNotFoundError:
        installed_version = "development"
    parser.add_argument("--version", action="version", version=f"%(prog)s {installed_version}")
    return parser.parse_args(argv)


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
            startup_timeout=args.startup_timeout,
            write=args.write,
        )
    except ValueError as exc:
        raise BackendError(str(exc)) from None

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
        await create_server(backend, lifespan=lifespan, write=args.write).run_stdio_async()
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
