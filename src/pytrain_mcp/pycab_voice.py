"""Thread-owned local voice session borrowing PyCab's runtime and selection monitor."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from threading import Lock, Thread
from time import perf_counter

from mcp import Client

from .ai import AIError
from .application import create_command_session
from .interfaces import CommandServices, ManagedTranscriber, SelectionHost, VoicePublisher
from .local_voice import LocalVoiceConfig, LocalWhisperTranscriber, speech_text
from .pycab_selection import PyCabSelectionBridge
from .server import create_attached_server
from .services import MCPServices

log = logging.getLogger(__name__)


def voice_message(text):
    """Keep transport feedback concise without asserting physical completion."""
    text = re.sub(
        r"\s*Physical (?:execution|startup|shutdown) (?:is not|isn['’]t) confirmed\.?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    return re.sub(
        r"\b(queued|queuing|queueing)\b",
        lambda match: (
            ("Sent" if match[0][0].isupper() else "sent")
            if match[0].casefold() == "queued"
            else "Sending"
        ),
        text,
        flags=re.IGNORECASE,
    ).strip()


def focus_request(text):
    """Recognize a complete pane navigation request without a layout command."""
    match = re.fullmatch(
        r"\s*(?:please )?(?:switch|change|toggle|swap) (?:the )?"
        r"(?:(?:active|focused) )?(?:focus|panes?|panels?)(?: please)?[.!?]*\s*",
        text,
        re.IGNORECASE,
    )
    return "toggle" if match else None


class LocalOnlyProvider:
    def session(self, *_):
        raise AIError(
            "Local voice did not recognize that request. Cloud interpretation is disabled."
        )


async def configured_provider(config, publish):
    """Opt-in text interpretation only; never upload audio or retry a control."""
    if config is None or config.cloud_env_file is None:
        return LocalOnlyProvider(), None
    sdk = None
    try:
        from dotenv import dotenv_values
        from openai import AsyncOpenAI

        from .ai.providers.openai import DEFAULT_MODEL, OpenAIProvider
        from .feature_config import read_voice_feature_config

        credentials = read_voice_feature_config(config.cloud_env_file)
        if not credentials.configured:
            raise AIError("Cloud credentials are not configured.")
        values = dotenv_values(config.cloud_env_file, interpolate=False)
        model = config.cloud_model or values.get("PYTRAIN_MCP_MODEL") or DEFAULT_MODEL
        sdk = AsyncOpenAI(api_key=credentials.api_key, timeout=30, max_retries=0)
        provider = OpenAIProvider(model=model, client=sdk)
        await provider.check_model()
        publish("message", message="Cloud text interpretation is enabled; speech stays local.")
        return provider, sdk
    except Exception:
        if sdk is not None:
            await sdk.close()
        publish(
            "message", message="Cloud interpretation unavailable; local commands remain enabled."
        )
        return LocalOnlyProvider(), None


class LocalVoiceWorker:
    """One worker/server and one in-flight utterance, with stale-selection rejection.

    Public methods return immediately on the GUI thread. Callbacks run on the
    worker and must marshal to Qt. No audio is retained after processing.
    """

    def __init__(
        self,
        config_path,
        runtime,
        monitor: SelectionHost,
        publish: VoicePublisher,
        *,
        transcriber_factory: Callable[[], ManagedTranscriber] | None = None,
        session_factory=None,
        services_factory: Callable[[], AbstractAsyncContextManager[CommandServices]] | None = None,
        command_echo_factory=None,
    ):
        self.config_path, self.runtime, self.monitor = config_path, runtime, monitor
        self.publish = publish
        self.transcriber_factory = transcriber_factory
        if session_factory is not None and services_factory is not None:
            raise ValueError("Supply either a session factory or a services factory, not both.")
        self.session_factory = session_factory
        self.services_factory = services_factory
        self._lock = Lock()
        self._ready = False
        self._busy = False
        self._submitted = False
        self._closed = False
        self._epoch = 0
        self._ticket = None
        self._loop = None
        self._stop = None
        self._session = None
        self._processing = None
        self._approval = None
        self._approval_id = 0
        self._thread = None
        self._unsubscribe = None
        self._echo_display = None
        if command_echo_factory is None:
            from .command_echo import CommandEchoMonitor

            command_echo_factory = CommandEchoMonitor
        self._command_echo = command_echo_factory(on_confirmed=self._command_echo_confirmed)

    @property
    def command_generation(self):
        """Let the UI reject command statuses queued before a new request or cancel."""
        with self._lock:
            return self._epoch

    def _command_echo_confirmed(self, receipt_id):
        if self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._publish_command_confirmation, receipt_id)
            except RuntimeError:
                pass

    def _publish_command_confirmation(self, receipt_id):
        with self._lock:
            display = self._echo_display
            if (
                self._closed
                or display is None
                or display[0] != self._epoch
                or display[1] != receipt_id
            ):
                return
            generation, _, message = display
        self.emit(
            "command_status",
            receipt_id=receipt_id,
            command_generation=generation,
            initial=False,
            message=message + ". Confirmed.",
        )

    def _present_lifecycle_receipt(self, response):
        """Render a successful queue receipt, never a provider's physical-state claim."""
        result = getattr(response, "result", None)
        if getattr(result, "status", None) != "completed":
            return False
        writes = [event for event in result.executions if not event.invocation.read_only]
        if len(writes) != 1:
            return False
        event = writes[0]
        operation = {"shutdown_engine": "Shutdown", "start_engine": "Startup"}.get(
            event.invocation.name
        )
        receipt = event.output
        if (
            operation is None
            or not isinstance(receipt, dict)
            or receipt.get("status") != "submitted"
        ):
            return False
        scope, address = receipt.get("scope"), receipt.get("tmcc_id")
        if scope not in ("engine", "train") or type(address) is not int:
            return False
        message = f"{operation} sent to {scope.title()} {address}"
        echo = receipt.get("command_echo")
        receipt_id = echo.get("receipt_id") if isinstance(echo, dict) else None
        if not isinstance(receipt_id, str) or not receipt_id:
            self.emit("message", message=message + "...")
            return True
        with self._lock:
            if self._closed:
                return True
            generation = self._epoch
            self._echo_display = (generation, receipt_id, message)
        try:
            confirmed = self._command_echo.status(receipt_id) == "confirmed"
        except Exception:
            confirmed = False
            log.warning("Command echo status unavailable; keeping the sent receipt.")
        self.emit(
            "command_status",
            receipt_id=receipt_id,
            command_generation=generation,
            initial=True,
            message=message + (". Confirmed." if confirmed else "..."),
        )
        return True

    def emit(self, kind, **values):
        try:
            self.publish(dict(kind=kind, **values))
        except Exception:
            log.warning("Voice event delivery failed; continuing cleanup.")

    def start(self):
        if self._thread is not None:
            raise RuntimeError("Voice worker already started.")
        self._thread = Thread(target=self._run, name="PyCab local voice", daemon=True)
        self._thread.start()

    def _run(self):
        try:
            asyncio.run(self._serve())
        except Exception as exc:
            self.emit(
                "error",
                message=str(exc)
                if isinstance(exc, AIError)
                else "Local voice failed; check its configuration and native installation.",
            )
        finally:
            with self._lock:
                self._ready = False
                self._busy = False
            if self._unsubscribe is not None:
                try:
                    self._unsubscribe()
                except Exception:
                    log.warning("Voice selection unsubscribe failed; retained for retry.")
                else:
                    self._unsubscribe = None

    @asynccontextmanager
    async def _command_services(self):
        if self.services_factory is not None:
            async with self.services_factory() as services:
                yield services
        else:
            async with Client(
                create_attached_server(
                    self.runtime, write=True, command_echo_monitor=self._command_echo
                )
            ) as client:
                yield MCPServices(client)

    async def _serve(self):
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        config = None if self.transcriber_factory else LocalVoiceConfig.read(self.config_path)
        transcriber = (
            self.transcriber_factory()
            if self.transcriber_factory
            else LocalWhisperTranscriber(config)
        )
        self._transcriber = transcriber
        sdk = None
        bridge = None
        try:
            if self._closed:
                return
            self.emit("state", message="Warming local speech model…", ready=False)
            await transcriber.start()
            if self._closed:
                return
            if self.session_factory is not None:
                self._session = await self.session_factory(self._ask_approval)
                try:
                    await self._ready_loop(transcriber)
                finally:
                    await self._session.close()
            else:
                provider, sdk = await configured_provider(config, self.emit)
                if self._closed:
                    return
                async with self._command_services() as services:
                    bridge = PyCabSelectionBridge(self.monitor, on_external_selection=self.cancel)

                    async def select(context):
                        with self._lock:
                            epoch = self._epoch
                        committed = await bridge.request_selection(context)
                        with self._lock:
                            if self._closed or epoch != self._epoch:
                                raise asyncio.CancelledError
                            self._ticket = (epoch, self.monitor.current)
                        return committed

                    async def select_layout(scope, address):
                        with self._lock:
                            epoch = self._epoch
                        await bridge.request_layout_selection(scope, address)
                        with self._lock:
                            if self._closed or epoch != self._epoch:
                                raise asyncio.CancelledError
                            self._ticket = (epoch, self.monitor.current)

                    self._session = create_command_session(
                        services,
                        provider,
                        write=True,
                        request_selection=select,
                        request_layout_selection=select_layout,
                        request_roster_search=bridge.request_roster_search,
                        request_approval=self._ask_approval,
                        is_current=self._valid,
                        follow_control_target=True,
                        confirm_speed_increases=False,
                    )
                    await bridge.attach(self._session)
                    try:
                        await self._ready_loop(transcriber)
                    finally:
                        for cleanup in (self._session.close, bridge.close):
                            try:
                                await cleanup()
                            except Exception:
                                log.warning("Voice session cleanup failed; continuing teardown.")
                        self._session = None
        finally:
            if sdk is not None:
                try:
                    await sdk.close()
                except Exception:
                    log.warning("Cloud client cleanup failed; local teardown continues.")
            if self._processing is not None:
                # Invalidate first; stopping the server releases any pending inference.
                with self._lock:
                    self._epoch += 1
                processing = self._processing
                try:
                    await transcriber.aclose()
                except Exception:
                    log.warning("Speech server cleanup failed; continuing request cancellation.")
                if processing is not None:
                    processing.cancel()
                    await asyncio.gather(processing, return_exceptions=True)
            else:
                await transcriber.aclose()

    async def _ready_loop(self, transcriber: ManagedTranscriber):
        self._transcriber = transcriber
        with self._lock:
            if self._closed:
                return
            self._ready = True
        self.emit("state", message="Hold to talk", ready=True)
        await self._stop.wait()

    def begin(self):
        with self._lock:
            if not self._ready or self._busy or self._closed:
                return None
            self._epoch += 1
            self._echo_display = None
            self._ticket = (self._epoch, self.monitor.current)
            self._busy = True
            self._submitted = False
            return self._ticket

    def _valid(self, ticket=None):
        with self._lock:
            ticket = self._ticket if ticket is None else ticket
            return (
                not self._closed
                and self._busy
                and ticket is not None
                and ticket == self._ticket
                and ticket[0] == self._epoch
                and ticket[1] == self.monitor.current
            )

    def submit(self, ticket, audio):
        if not self._valid(ticket):
            return
        with self._lock:
            if self._submitted or self._closed or ticket != self._ticket:
                return
            self._submitted = True
        self._loop.call_soon_threadsafe(self._schedule, ticket, audio)

    def _schedule(self, ticket, audio):
        if not self._valid(ticket):
            return
        self._processing = asyncio.create_task(self._process(ticket, audio))

    async def _process(self, ticket, audio):
        timings = {}
        try:
            generation = self._session.state.generation
            self.emit("state", message="Transcribing…", ready=False)
            started = perf_counter()
            text = speech_text(await self._transcriber.transcribe(audio))
            timings["recognition_seconds"] = perf_counter() - started
            if not self._valid(ticket):
                return
            if not text:
                self.emit("message", message="No speech detected.")
                return
            self.emit("transcript", message=text)
            focus = focus_request(text)
            if focus is not None:
                self.emit("focus", pane=focus, message="Changed active pane.")
                return
            self.emit("state", message="Sending command…", ready=False)
            started = perf_counter()
            response = await self._session.submit(
                text, navigation=False, expected_generation=generation
            )
            timings["command_seconds"] = perf_counter() - started
            result = getattr(response, "result", None)
            timings["model_requests"] = getattr(result, "model_requests", 0)
            timings["local_control"] = bool(
                getattr(result, "local_control", False)
                or getattr(response, "kind", None) in {"selection", "roster", "echo"}
            )
            if not self._present_lifecycle_receipt(response):
                self.emit(
                    "message",
                    message=voice_message(response.text or (result.text if result else "")),
                )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.emit(
                "error",
                message=str(exc)
                if isinstance(exc, AIError)
                else "Voice request failed; no automatic retry was made.",
            )
        finally:
            with self._lock:
                self._busy = False
            self._processing = None
            if not self._closed:
                self.emit("state", message="Hold to talk", ready=True, **timings)

    async def _ask_approval(self, invocation):
        if not self._valid():
            return False
        self._approval_id += 1
        request_id = self._approval_id
        self._approval = self._loop.create_future()
        self.emit(
            "approval", request_id=request_id, name=invocation.name, arguments=invocation.arguments
        )
        try:
            return await self._approval and self._valid()
        finally:
            self._approval = None

    def approve(self, request_id, accepted):
        def resolve():
            if (
                request_id == self._approval_id
                and self._approval is not None
                and not self._approval.done()
            ):
                self._approval.set_result(accepted is True and self._valid())

        if self._loop is not None:
            self._loop.call_soon_threadsafe(resolve)

    def cancel(self):
        with self._lock:
            self._epoch += 1
            self._echo_display = None
            if self._processing is None:
                self._busy = False

        def invalidate():
            if self._approval is not None and not self._approval.done():
                self._approval.set_result(False)
            if self._session is not None:
                asyncio.create_task(self._session.cancel())
            if self._processing is None and self._ready and not self._closed:
                self.emit("state", message="Hold to talk", ready=True)

        if self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(invalidate)
            except RuntimeError:
                pass

    def close(self):
        with self._lock:
            self._closed = True
            self._ready = False
        self.cancel()
        try:
            if self._command_echo.close() is False:
                log.warning("Command echo cleanup remains pending; retaining owner for retry.")
        except Exception:
            log.warning("Command echo cleanup failed; retaining owner for retry.")
        cancel_startup = getattr(getattr(self, "_transcriber", None), "cancel_startup", None)
        if cancel_startup is not None:
            try:
                cancel_startup()
            except Exception:
                log.warning("Speech startup interruption failed; cleanup remains pending.")
        if self._loop is not None and self._stop is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:
                pass
        if self._unsubscribe is not None:
            try:
                self._unsubscribe()
            except Exception:
                log.warning("Voice unsubscribe failed; worker retains cleanup ownership.")
            else:
                self._unsubscribe = None
