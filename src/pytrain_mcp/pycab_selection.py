"""Optional bridge to PyCab's public selection monitor, without importing Qt."""

from __future__ import annotations

import asyncio
import logging

from .ai import AIError, CommandContext
from .interfaces import SelectionHost

log = logging.getLogger(__name__)


def _context(snapshot):
    scope = getattr(snapshot.scope, "name", snapshot.scope)
    if isinstance(scope, str) and scope.casefold() in {"engine", "train"}:
        if type(snapshot.tmcc_id) is int and 1 <= snapshot.tmcc_id <= 9999:
            return CommandContext(scope.casefold(), snapshot.tmcc_id)
    return None


class PyCabSelectionBridge:
    """Adapt cab_selection.request_selection/current/subscribe to a worker loop.

    Construct this bridge, pass request_selection to SessionController, then
    await attach(controller) on its asyncio worker. PyCab queues display changes
    to Qt and returns a concurrent Future; never block the Qt thread on it.
    Display changes use the controller hook, including optional control-target follow.
    """

    def __init__(self, monitor: SelectionHost, *, on_external_selection=None):
        self._on_external_selection = on_external_selection
        self.monitor = monitor
        self._controller = None
        self._loop = None
        self._unsubscribe = None
        self._revision = -1
        self._pending = None
        self._expected = None
        self._tasks = set()
        self._closed = False

    async def attach(self, controller):
        if self._closed or self._controller is not None:
            raise RuntimeError("Selection bridge is closed or already attached.")
        self._loop = asyncio.get_running_loop()
        self._controller = controller
        self._unsubscribe = self.monitor.subscribe(self._changed)
        initial = self.monitor.current
        self._revision = initial.revision
        await controller.select(_context(initial), origin="gui")

    def _changed(self, snapshot):
        own_change = self._expected is not None and _context(snapshot) == self._expected
        if not own_change and self._on_external_selection is not None:
            self._on_external_selection()
        loop = self._loop
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._receive, snapshot)
            except RuntimeError:
                pass  # Host loop has closed; no GUI or PyTrain lifecycle ownership.

    def _receive(self, snapshot):
        if self._closed or snapshot.revision <= self._revision:
            return
        self._revision = snapshot.revision
        context = _context(snapshot)
        if self._expected is not None and context == self._expected:
            return  # Our committed GUI notification; the requester adopts it.
        task = self._loop.create_task(self._controller.select(context, origin="gui"))
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task):
        self._tasks.discard(task)
        try:
            task.result()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log.warning("PyCab selection synchronization failed (%s).", type(exc).__name__)

    async def request_selection(self, context):
        if self._closed or self._controller is None:
            raise AIError("PyCab selection bridge is unavailable.")
        if self._pending is not None:
            raise AIError("A PyCab selection request is already pending.")
        try:
            self._expected = context
            self._pending = self.monitor.request_selection(context.scope.upper(), context.tmcc_id)
            committed = await asyncio.wrap_future(self._pending)
            if self._closed or _context(committed) != context:
                raise AIError("PyCab did not commit the requested selection.")
            self._revision = max(self._revision, committed.revision)
            return context
        except asyncio.CancelledError:
            if self._pending is not None:
                self._pending.cancel()
            raise
        except AIError:
            raise
        except Exception:
            raise AIError(
                "PyCab could not change the displayed engine/train. Check its current panel."
            ) from None
        finally:
            self._pending = None
            self._expected = None

    async def close(self):
        """Best effort detach; failed unsubscribe remains available for retry."""
        self._closed = True
        if self._unsubscribe is not None:
            try:
                self._unsubscribe()
            except Exception as exc:
                log.warning("PyCab selection unsubscribe failed (%s).", type(exc).__name__)
            else:
                self._unsubscribe = None
        if self._pending is not None:
            self._pending.cancel()
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
