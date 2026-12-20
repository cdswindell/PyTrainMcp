"""Native PyTrain backend with opt-in controls; no MCP, GUI or PyTrainApi dependency."""

from __future__ import annotations

import asyncio
import ipaddress
import math
import os
import re
import threading
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

from .backend import BackendError, Scope

T = TypeVar("T")

_SCOPES: dict[Scope, str] = {
    "engine": "ENGINE",
    "train": "TRAIN",
    "switch": "SWITCH",
    "route": "ROUTE",
    "accessory": "ACC",
    "block": "BLOCK",
}
_MOTIVE_NUMBERS = (
    "fuel_level",
    "labor",
    "max_speed",
    "momentum",
    "record_no",
    "rpm",
    "speed",
    "speed_limit",
    "target_speed",
    "train_brake",
    "water_level",
    "year",
)
_MOTIVE_LABELS = ("direction", "smoke", "control", "sound_type", "engine_type", "engine_class")


def _validate_id(scope: Scope, address: Any) -> bool:
    return type(address) is int and 1 <= address <= (9999 if scope in ("engine", "train") else 99)


def _parse_endpoint(value: str, *, base: bool = False) -> tuple[str, int | None]:
    """Parse the CLI endpoint without permitting arbitrary PyTrain flags."""
    if not isinstance(value, str):
        raise ValueError("Expected a server hostname or IPv4 address.")
    host, sep, port_text = value.partition(":")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9.])?", host):
        raise ValueError("Expected a server hostname or IPv4 address.")
    if base:
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            raise ValueError("A direct Base connection requires an IPv4 address.") from None
    if not sep:
        return host, None
    if not re.fullmatch(r"[0-9]{1,5}", port_text) or not 1 <= int(port_text) <= 65535:
        raise ValueError("Invalid endpoint port.")
    return host, int(port_text)


async def _run_daemon(operation: Callable[[], T], timeout: float) -> T:
    """Run a blocking native operation without trapping asyncio's executor shutdown.

    PyTrain registration/version negotiation can block in socket I/O. Cancelling
    this await does not interrupt the native call, so callers must fail closed
    and let the process exit if the operation never returns.
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[T] = loop.create_future()

    def resolve(value: T | None, error: BaseException | None) -> None:
        if future.done():
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(value)  # type: ignore[arg-type]

    def run() -> None:
        try:
            value, error = operation(), None
        except BaseException as exc:
            # Native argument parsing can raise SystemExit. Translate that in
            # the calling backend rather than terminate the MCP application.
            value = None
            error = (
                exc
                if isinstance(exc, Exception)
                else BackendError("Native PyTrain operation aborted.")
            )
        try:
            loop.call_soon_threadsafe(resolve, value, error)
        except RuntimeError:
            # The supervising loop has already closed after cancellation.
            pass

    threading.Thread(target=run, daemon=True, name="PyTrainMcp native operation").start()
    return await asyncio.wait_for(future, timeout)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _number(value: Any, *, unknown_255: bool = False) -> int | None:
    if type(value) is not int or value < 0 or (unknown_255 and value == 255):
        return None
    return value


def _boolean(value: Any) -> bool | None:
    return value if type(value) is bool else None


def _native_dependencies():
    """Load the native singleton accessors without constructing a runtime."""
    try:
        from pytrain.cli.pytrain import PyTrain
        from pytrain.comm.comm_buffer import CommBuffer
        from pytrain.protocol.constants import CommandScope
    except ImportError:
        raise BackendError(
            "Native PyTrain dependencies unavailable; install PyTrain in this environment."
        ) from None
    scopes = {scope: getattr(CommandScope, name) for scope, name in _SCOPES.items()}
    return PyTrain, scopes, CommBuffer


class NativeBackend:
    """Own a dedicated PyTrain runtime or borrow the host application's runtime.

    Use attach() for an existing, same-process client or server. Attachment
    never creates a native runtime, changes its configuration or shuts it down.
    A backend is single-use and belongs to one asyncio event loop.
    """

    def __init__(
        self,
        *,
        write: bool = False,
        server: str | None = None,
        discover: bool = False,
        base: str | None = None,
        ser2: bool = False,
        echo: bool = False,
        debug: bool = False,
        startup_timeout: float = 30.0,
        shutdown_timeout: float = 5.0,
        read_timeout: float = 5.0,
        runtime_factory: Callable[..., Any] | None = None,
        runtime: Any = None,
        scope_map: Mapping[Scope, Any] | None = None,
        command_echo_monitor: Any = None,
    ) -> None:
        if sum((server is not None, discover, base is not None, runtime is not None)) != 1:
            raise ValueError("Select exactly one of server, discover, base or existing runtime.")
        if runtime is not None and (runtime_factory is not None or scope_map is not None):
            raise ValueError("An existing runtime cannot be combined with a factory or scope map.")
        if runtime is not None and (ser2 or echo or debug):
            raise ValueError("An attached runtime cannot be reconfigured with startup options.")
        if ser2 and base is None:
            raise ValueError("SER2 requires Base server mode.")
        for value in (startup_timeout, shutdown_timeout, read_timeout):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Timeouts must be finite and positive.")
        if (runtime_factory is None) != (scope_map is None):
            raise ValueError("A test runtime factory and scope map must be supplied together.")
        args = ["-api", "-headless", "-no_wait", "-no_cache_sync"]
        if server is not None:
            host, port = _parse_endpoint(server)
            args.extend(("-server", host))
            if port is not None:
                args.extend(("-server_port", str(port)))
        elif base is not None:
            args.append("-base")
            # The empty string is the explicit Base discovery mode. Omitting
            # the option entirely (None) still means no direct Base connection.
            if base != "":
                host, port = _parse_endpoint(base, base=True)
                args.append(host if port is None else f"{host}:{port}")
        elif discover:
            args.append("-client")
        for option, enabled in (("-ser2", ser2), ("-echo", echo), ("-debug", debug)):
            if enabled:
                args.append(option)
        self._command_echo_monitor = command_echo_monitor
        self._owns_runtime = runtime is None
        self._write_enabled = write
        self._args = args
        self._startup_timeout = startup_timeout
        self._shutdown_timeout = shutdown_timeout
        self._read_timeout = read_timeout
        self._runtime_factory = runtime_factory
        self._scope_map = dict(scope_map) if scope_map is not None else None
        self._runtime: Any = runtime
        self._attached_current: Callable[..., Any] | None = None
        self._attached_buffer: Callable[[], Any] | None = None
        self._runtime_lock = threading.Lock()
        self._read_lock = asyncio.Lock()
        self._abort = threading.Event()
        self._started = False
        self._ready = False

    @classmethod
    def attach(
        cls,
        runtime: Any,
        *,
        write: bool = False,
        startup_timeout: float = 30.0,
        read_timeout: float = 5.0,
        command_echo_monitor: Any = None,
    ) -> NativeBackend:
        """Borrow the explicitly supplied, already constructed PyTrain runtime.

        Call start()/aclose() (or use an async with block). The host remains
        responsible for startup, configuration and shutdown of PyTrain itself.
        """
        if runtime is None:
            raise ValueError("An existing PyTrain runtime is required.")
        return cls(
            runtime=runtime,
            write=write,
            startup_timeout=startup_timeout,
            read_timeout=read_timeout,
            command_echo_monitor=command_echo_monitor,
        )

    async def __aenter__(self) -> NativeBackend:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        await self.aclose()

    def _check_attachment(self, runtime: Any) -> None:
        # PyTrain.current() can still point at a runtime after normal shutdown.
        # Upstream 2.17.12 has no public shutdown-in-progress property; use
        # its lifecycle flag as well as the public singleton/buffer accessors.
        try:
            valid = (
                self._attached_current is not None
                and self._attached_current(False) is runtime
                and not getattr(runtime, "_shutdown_started", True)
                and not runtime.admin_exit_requested
                and runtime.store is not None
                and self._attached_buffer is not None
                and self._attached_buffer() is runtime.tmcc_buffer
                and runtime.tmcc_buffer is not None
            )
        except Exception:
            valid = False
        if not valid:
            raise BackendError("Attached PyTrain runtime is unavailable or shutting down.")

    def _boot(self) -> None:
        if self._owns_runtime:
            self._boot_owned()
        else:
            with self._runtime_lock:
                runtime = self._runtime
            if runtime is None or self._abort.is_set():
                return
            factory, self._scope_map, buffer = _native_dependencies()
            self._attached_current = factory.current
            self._attached_buffer = buffer.get
            self._check_attachment(runtime)
            self._wait_for_sync(runtime)

    def _boot_owned(self) -> None:
        # Disable any automatic client package update before importing PyTrain.
        # This backend owns a dedicated process; don't restore it while the
        # native client remains active.
        os.environ["PYTRAIN_DISABLE_SELF_UPDATE"] = "1"
        factory = self._runtime_factory
        if factory is None:
            factory, self._scope_map, _ = _native_dependencies()
            if factory.current(False) is not None:
                raise BackendError(
                    "A PyTrain runtime already exists; use NativeBackend.attach() "
                    "or a dedicated process."
                )
        # Despite the upstream keyword name, this delegates process administration
        # to our owner and suppresses deferred host update/restart/reboot actions.
        # PyTrain still handles its normal API shutdown/exit notification.
        runtime = factory(list(self._args), gui_owns_admin_lifecycle=True)
        # The async startup deadline may have expired while the native
        # constructor was blocked. Clean up any late runtime rather than
        # publish it to readers. Never start another runtime in this process.
        with self._runtime_lock:
            abandoned = self._abort.is_set()
            if not abandoned:
                self._runtime = runtime
        if abandoned:
            if not runtime.admin_exit_requested:
                runtime.shutdown()
            return
        if runtime.is_client != ("-base" not in self._args):
            raise BackendError("PyTrain started in an unexpected operating mode.")
        self._wait_for_sync(runtime)

    def _wait_for_sync(self, runtime: Any) -> None:
        while not self._abort.is_set():
            if not self._owns_runtime:
                self._check_attachment(runtime)
            if runtime.admin_exit_requested:
                raise BackendError("PyTrain requested an administrative exit during startup.")
            if runtime.is_synchronized():
                return
            self._abort.wait(0.05)

    async def start(self) -> None:
        if self._started or self._abort.is_set():
            raise BackendError("Native PyTrain cannot be restarted in the same backend.")
        self._started = True
        try:
            await _run_daemon(self._boot, self._startup_timeout)
            if self._abort.is_set():
                raise BackendError("Native PyTrain startup was cancelled.")
            self._ready = True
        except asyncio.CancelledError:
            self._abort.set()
            if not self._owns_runtime:
                await self.aclose()
            raise
        except Exception as exc:
            self._abort.set()
            # Close a runtime that completed construction before sync timed out.
            try:
                await self.aclose()
            except BackendError:
                pass
            if isinstance(exc, TimeoutError):
                message = (
                    "Timed out starting or synchronizing PyTrain. Exit and check the connection."
                    if self._owns_runtime
                    else "Timed out waiting for the attached PyTrain runtime to synchronize."
                )
                raise BackendError(message) from None
            if isinstance(exc, BackendError):
                raise
            raise BackendError("Could not start native PyTrain.") from None

    async def aclose(self) -> None:
        self._ready = False
        self._abort.set()
        with self._runtime_lock:
            runtime = self._runtime
            self._runtime = None
        # An upstream administrative exit has already claimed and initiated
        # the normal API shutdown path; do not race that teardown.
        if self._owns_runtime and runtime is not None and not runtime.admin_exit_requested:
            try:
                await _run_daemon(runtime.shutdown, self._shutdown_timeout)
            except Exception:
                raise BackendError("PyTrain shutdown did not complete.") from None

    def _guard(self, runtime: Any) -> None:
        # A resync in progress is not an empty roster. Current upstream sync
        # state does not, by itself, guarantee transport liveness/freshness.
        if not self._owns_runtime:
            self._check_attachment(runtime)
        if not self._ready or not runtime.is_synchronized() or runtime.admin_exit_requested:
            raise BackendError("PyTrain state is unavailable or not synchronized.")
        if not self._owns_runtime:
            self._check_attachment(runtime)
            if not self._ready:
                raise BackendError("Attached PyTrain backend has been closed.")

    async def _read(self, operation: Callable[[Any], T]) -> T:
        async with self._read_lock:
            with self._runtime_lock:
                runtime = self._runtime
            if not self._ready or runtime is None:
                raise BackendError("Native PyTrain is not synchronized.")

            def read() -> T:
                self._guard(runtime)
                value = operation(runtime)
                self._guard(runtime)
                return value

            try:
                return await _run_daemon(read, self._read_timeout)
            except asyncio.CancelledError:
                # Cancelling the await cannot stop a worker holding a native
                # lock. Fail closed rather than allow repeated orphan reads.
                self._ready = False
                raise
            except TimeoutError:
                # Don't leave unlimited orphan reads queuing against a blocked
                # native lock. Invalidate this backend after a blocked read.
                self._ready = False
                raise BackendError("Native PyTrain state read timed out.") from None
            except BackendError:
                raise
            except Exception:
                raise BackendError("Could not read native PyTrain state.") from None

    async def set_command_echo(self, enabled: bool) -> bool:
        """Change only this owned runtime's diagnostic TMCC/PDI subscriptions."""
        if type(enabled) is not bool:
            raise BackendError("Command echo requires true or false.")
        if not self._owns_runtime:
            raise BackendError("Attached runtime command echo belongs to the host application.")

        def change(runtime: Any) -> bool:
            # Use the public upstream property: assigning _echo alone would
            # bypass the TMCC/PDI listener subscription changes.
            runtime.echo = enabled
            if runtime.echo is not enabled:
                raise BackendError("PyTrain did not apply the command echo setting.")
            return runtime.echo

        return await self._read(change)

    def _scope(self, scope: Scope) -> Any:
        if self._scope_map is None or scope not in self._scope_map:
            raise BackendError("Unsupported component scope.")
        return self._scope_map[scope]

    async def list_components(self, scope: Scope) -> list[dict[str, Any]]:
        def collect(runtime: Any) -> list[dict[str, Any]]:
            native_scope = self._scope(scope)
            # Upstream get_all walks a live mutable dictionary. Retry a
            # concurrent roster edit a small, bounded number of times.
            for attempt in range(3):
                try:
                    states = runtime.store.get_all(native_scope)
                    break
                except RuntimeError:
                    if attempt == 2:
                        raise
            by_id: dict[int, dict[str, Any]] = {}
            for state in states:
                snapshot = self._snapshot(scope, state)
                if snapshot is not None:
                    address = snapshot["tmcc_id"]
                    # A concurrent deletion/replacement can invalidate an
                    # object after get_all returned its live reference.
                    if runtime.store.query(native_scope, address) is state:
                        self._resolve_consist(runtime, snapshot)
                        by_id[address] = snapshot
            return [by_id[key] for key in sorted(by_id)]

        return await self._read(collect)

    async def get_component(self, scope: Scope, tmcc_id: int) -> dict[str, Any]:
        if not _validate_id(scope, tmcc_id):
            raise BackendError("Invalid component ID.")

        def get(runtime: Any) -> dict[str, Any]:
            native_scope = self._scope(scope)
            state = runtime.store.query(native_scope, tmcc_id)
            snapshot = self._snapshot(scope, state)
            # Store aliases (road numbers) must not masquerade as exact IDs.
            if (
                snapshot is None
                or snapshot["tmcc_id"] != tmcc_id
                or runtime.store.query(native_scope, tmcc_id) is not state
            ):
                raise BackendError(f"No {scope} with that TMCC ID was found.")
            self._resolve_consist(runtime, snapshot)
            return snapshot

        return await self._read(get)

    async def preview_engine_speed(self, scope: Scope, tmcc_id: int, speed: int | str) -> dict:
        """Read current/pending speed and resolve requested steps without sending."""
        if scope not in ("engine", "train") or not _validate_id(scope, tmcc_id):
            raise BackendError("Invalid speed-preview target.")

        def preview(runtime):
            from .controls import resolve_speed_steps

            native_scope = self._scope(scope)
            state = runtime.store.query(native_scope, tmcc_id)
            snapshot = self._snapshot(scope, state)
            if (
                snapshot is None
                or snapshot["tmcc_id"] != tmcc_id
                or runtime.store.query(native_scope, tmcc_id) is not state
            ):
                raise BackendError("Speed preview target is unavailable.")
            return {
                "scope": scope,
                "tmcc_id": tmcc_id,
                "requested_speed": resolve_speed_steps(snapshot, speed),
                "current_speed": snapshot.get("speed"),
                "target_speed": snapshot.get("target_speed"),
            }

        return await self._read(preview)

    async def execute(
        self,
        scope: Scope,
        tmcc_id: int,
        action: str,
        data: int = 0,
        mode: str = "ramped",
        timing: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self._write_enabled:
            from .catalog import list_capabilities

            query_actions = {
                entry["command"]
                for entry in list_capabilities()["commands"]
                if entry.get("read_only")
            }
            if action not in query_actions:
                raise BackendError("Layout control is disabled.")
        if not _validate_id(scope, tmcc_id):
            raise BackendError("Invalid component ID.")

        from .timing import validate_timing

        send_options = validate_timing(action, timing)

        def submit(runtime: Any) -> dict[str, Any]:
            echo = None
            from .controls import build_request

            native_scope = self._scope(scope)
            state = runtime.store.query(native_scope, tmcc_id)
            snapshot = self._snapshot(scope, state)
            if snapshot is None or snapshot["tmcc_id"] != tmcc_id:
                raise BackendError("No component with that exact TMCC ID was found.")
            self._guard(runtime)
            if action in ("reset", "native_stop", "emergency_stop"):
                from .safety_commands import build_native_stop, build_reset

                request = (build_reset if action == "reset" else build_native_stop)(
                    scope, tmcc_id, snapshot
                )
                if action == "emergency_stop":
                    native_scope = request.scope
                    from pytrain.protocol.command_req import CommandReq
                    from pytrain.protocol.multibyte.multibyte_constants import (
                        TMCC2RailSoundsDialogControl,
                    )
                    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
                    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

                    enum = (
                        TMCC2EngineCommandEnum
                        if snapshot["control"] == "legacy"
                        else TMCC1EngineCommandEnum
                    )
                    request = CommandReq.build(
                        enum.ABSOLUTE_SPEED, tmcc_id, data=0, scope=native_scope
                    )
                    dialog = None
                    if (
                        snapshot["control"] == "legacy"
                        and snapshot.get("engine_type") != "transformer"
                    ):
                        dialog = CommandReq.build(
                            TMCC2RailSoundsDialogControl.EMERGENCY_CONTEXT_DEPENDENT,
                            tmcc_id,
                            scope=native_scope,
                        )
                    self._guard(runtime)
                    if dialog is not None:
                        dialog.send()
                    self._guard(runtime)
                    state.cancel_ramps(
                        0, reason="MCP emergency stop", hard_stop=True, yield_speed=0
                    )
                    self._guard(runtime)
                    request.send()
                    if dialog is not None:
                        self._guard(runtime)
                        dialog.send(delay=0.2)
                else:
                    self._guard(runtime)
                    state.cancel_ramps(0, reason="MCP " + action, hard_stop=True, yield_speed=0)
                    self._guard(runtime)
                    request.send()
            else:
                if action == "refueling_sound":
                    if snapshot.get("speed") != 0:
                        raise BackendError(
                            "Refuelling sound requires a known stopped engine/train."
                        )
                    request = build_request(
                        scope, tmcc_id, "engine_sound_refuelling", data, snapshot, mode=mode
                    )
                else:
                    request = build_request(scope, tmcc_id, action, data, snapshot, mode=mode)
                watch = None
                echo = None
                if self._command_echo_monitor is not None and action.startswith(
                    ("startup_", "shutdown_")
                ):
                    echo = {
                        "receipt_id": None,
                        "status": "unavailable",
                        "scope": scope,
                        "tmcc_id": tmcc_id,
                        "operation": action.split("_", 1)[0],
                    }
                    try:
                        watch = self._command_echo_monitor.arm(
                            request, scope=scope, tmcc_id=tmcc_id, action=action
                        )
                    except Exception:
                        pass
                try:
                    self._guard(runtime)
                    if watch is not None:
                        try:
                            watch.begin()
                        except Exception:
                            try:
                                watch.cancel()
                            except Exception:
                                pass
                            watch = None
                    request.send(**send_options)
                except BaseException:
                    if watch is not None:
                        try:
                            watch.cancel()
                        except Exception:
                            pass
                    raise
                if watch is not None:
                    try:
                        echo = watch.snapshot()
                    except Exception:
                        try:
                            watch.cancel()
                        except Exception:
                            pass
            return {
                "scope": scope,
                "tmcc_id": tmcc_id,
                "action": action,
                "data": getattr(request, "mcp_target_speed", request.data),
                **(
                    {"mode": "immediate" if action == "stop" or mode != "ramped" else "ramped"}
                    if action in ("speed", "speed_dialogue", "stop")
                    or action.startswith("railroad_")
                    else {}
                ),
                "status": "submitted",
                **({"command_echo": echo} if echo is not None else {}),
                "timing": send_options,
                "note": "Queued through PyTrain; physical execution is not confirmed.",
            }

        # Serialize with reads and submit exactly once. Never retry an uncertain command.
        return await self._read(submit)

    def _resolve_consist(self, runtime: Any, snapshot: dict[str, Any]) -> None:
        if snapshot.get("scope") != "train":
            return
        for member in snapshot.get("consist_members") or ():
            address = member["tmcc_id"]
            if not _validate_id("engine", address):
                member["resolution"] = "missing_address"
                continue
            # Consist accessory/TrainLink bits describe ENGINE-addressed members.
            scope = "engine"
            native_scope = self._scope(scope)
            state = runtime.store.query(native_scope, address)
            identity = self._snapshot(scope, state)
            if (
                identity is None
                or identity["tmcc_id"] != address
                or runtime.store.query(native_scope, address) is not state
            ):
                member["resolution"] = "missing_or_changed_state"
                continue
            if member["record_no"] is not None and member["record_no"] != identity.get("record_no"):
                member["resolution"] = "record_mismatch"
                continue
            member["identity"] = {
                key: identity.get(key)
                for key in (
                    "scope",
                    "tmcc_id",
                    "record_no",
                    "road_name",
                    "road_number",
                    "is_known",
                    "bt_id",
                    "bt_id_status",
                    "control",
                    "engine_type",
                )
            }
            member["resolution"] = (
                "resolved" if identity.get("is_known") is True else "unknown_state"
            )

    async def halt(self) -> dict[str, Any]:
        if not self._write_enabled:
            raise BackendError("Layout control is disabled.")

        def submit(runtime):
            from pytrain.comm.comm_buffer import CommBuffer
            from pytrain.protocol.sequence.speed_ramp import RampRegistry

            from .safety_commands import build_halt

            request = build_halt()
            self._guard(runtime)
            RampRegistry.build().abort_all(reason="MCP HALT", target_speed=0, hard_stop=True)
            self._guard(runtime)
            CommBuffer.cancel_delayed_requests(99)
            self._guard(runtime)
            request.send()
            return {
                "operation": "halt",
                "command": "HALT",
                "status": "submitted",
                "note": "Global HALT queued through PyTrain; physical execution is unconfirmed.",
            }

        return await self._read(submit)

    async def broadcast(
        self, operation: str, protocols: list[str], sequence: str | None = None
    ) -> dict[str, Any]:
        if sequence is None:
            sequence = "immediate" if operation == "shutdown" else "auto"
        if not self._write_enabled:
            raise BackendError("Layout control is disabled.")
        from .safety_commands import validate_broadcast

        selected = validate_broadcast(operation, protocols, sequence)

        def submit(runtime):
            from pytrain.comm.comm_buffer import CommBuffer
            from pytrain.protocol.constants import CommandScope
            from pytrain.protocol.sequence.speed_ramp import RampRegistry

            from .safety_commands import build_broadcast

            requests = build_broadcast(operation, selected, sequence)
            self._guard(runtime)
            # Preempt known local/remote owners through the native state API.
            for scope in ("engine", "train"):
                for state in runtime.store.get_all(self._scope(scope)):
                    snapshot = self._snapshot(scope, state)
                    if snapshot is None:
                        continue
                    protocol = (
                        "tmcc" if snapshot.get("control") == "cab-1" else snapshot.get("control")
                    )
                    if len(selected) == 2 or protocol in selected:
                        self._guard(runtime)
                        state.cancel_ramps(
                            0, reason="MCP broadcast " + operation, hard_stop=True, yield_speed=0
                        )
            if len(selected) == 2:
                self._guard(runtime)
                RampRegistry.build().abort_all(
                    reason="MCP broadcast " + operation, target_speed=0, hard_stop=True
                )
                self._guard(runtime)
                CommBuffer.cancel_delayed_requests(99, scope=CommandScope.ENGINE)
            for request in requests:
                self._guard(runtime)
                request.send()
            return {
                "operation": operation,
                "scope": "engine",
                "tmcc_id": 99,
                "protocols": selected,
                "commands": [r.command.name for r in requests],
                "status": "submitted",
                "note": "Engine-address broadcast submitted; physical outcomes unconfirmed.",
            }

        return await self._read(submit)

    def _snapshot(self, scope: Scope, state: Any) -> dict[str, Any] | None:
        if state is None:
            return None
        # The per-component condition is reentrant; as_dict() may call
        # other read properties using it. No global store lock is held.
        with state.synchronizer:
            address = state.address
            if (
                state.is_deleted
                or state.scope != self._scope(scope)
                or not _validate_id(scope, address)
            ):
                return None
            known = _boolean(state.is_known)
            # Native BlockState.as_dict() requires known direction; a linked
            # but uninitialized block is a valid identifier with unknown state.
            raw: dict[str, Any] = {} if scope == "block" and not known else state.as_dict()
            result: dict[str, Any] = {
                "tmcc_id": address,
                "scope": scope,
                "road_name": _text(state.road_name),
                "road_number": _text(state.road_number),
                "is_known": known,
            }
            if scope in ("engine", "train"):
                from .identity import bluetooth_fields

                bt_fields = {
                    key: getattr(state, key) for key in ("bt_int", "bt_id") if hasattr(state, key)
                }
                result.update(bluetooth_fields(**bt_fields, known=known))
                for key in _MOTIVE_NUMBERS:
                    result[key] = (
                        _number(raw.get(key), unknown_255=True)
                        if known or key in {"max_speed", "speed_limit", "year"}
                        else None
                    )
                for key in _MOTIVE_LABELS:
                    result[key] = (
                        _text(raw.get(key))
                        if known or key in {"control", "sound_type", "engine_type", "engine_class"}
                        else None
                    )
                record_no = _number(state.record_no)
                result["record_no"] = (
                    record_no if record_no is not None and record_no < 65535 else None
                )
                if not state.is_rpm:
                    result["rpm"] = None
                if scope == "train":
                    from .consist import describe_members

                    result.update(describe_members(state, known))
                    result["flags"] = _number(raw.get("flags")) if known else None
                    members = raw.get("components")
                    result["components"] = (
                        {
                            str(key): value
                            for key, value in members.items()
                            if _validate_id("engine", key) and isinstance(value, str)
                        }
                        if known and isinstance(members, dict)
                        else None
                    )
            elif scope == "switch":
                result["state"] = _text(raw.get("state")) if known else None
            elif scope == "route":
                result["active"] = (
                    _boolean(raw.get("active")) if known and not state.is_unknown else None
                )
                switches = raw.get("switches")
                routes = raw.get("routes")
                result["switches"] = (
                    [
                        {"switch": item["switch"], "position": item["position"]}
                        for item in switches
                        if isinstance(item, dict)
                        and _validate_id("switch", item.get("switch"))
                        and item.get("position") in ("thru", "out")
                    ]
                    if known and isinstance(switches, list)
                    else None
                )
                result["routes"] = (
                    [
                        {"route": item["route"]}
                        for item in routes
                        if isinstance(item, dict) and _validate_id("route", item.get("route"))
                    ]
                    if known and isinstance(routes, list)
                    else None
                )
            elif scope == "accessory":
                for key in ("type", "lcs", "aux", "aux1", "aux2"):
                    result[key] = _text(raw.get(key))
                result["state"] = _text(raw.get("state")) if state.aux_state is not None else None
            elif scope == "block":
                result["block_id"] = address
                result["name"] = _text(raw.get("name")) or result["road_name"]
                result["direction"] = _text(raw.get("direction"))
                result["is_occupied"] = _boolean(raw.get("is_occupied")) if known else None
                for key in ("sensor_track", "switch", "previous_block_id", "next_block_id"):
                    result[key] = _number(raw.get(key))
                occupied_by = raw.get("occupied_by")
                result["occupied_by"] = (
                    {"scope": occupied_by["scope"], "tmcc_id": occupied_by["tmcc_id"]}
                    if isinstance(occupied_by, dict)
                    and occupied_by.get("scope") in ("engine", "train")
                    and _validate_id(occupied_by["scope"], occupied_by.get("tmcc_id"))
                    else None
                )
            return result
