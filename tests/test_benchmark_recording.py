"""PipeWire recorder tests simulate processes; no microphone or native library is opened."""

import asyncio
import signal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from pytrain_mcp import benchmark_recording as capture
from pytrain_mcp.voice import VoiceError, _validate_wav


class Process:
    def __init__(self, data, command, *, ignore_interrupt=False):
        self.path = Path(command[-1])
        self.path.write_bytes(data)
        self.returncode = None
        self.done = asyncio.Event()
        self.signals = []
        self.ignore_interrupt = ignore_interrupt
        self.killed = False

    def send_signal(self, number):
        self.signals.append(number)
        if not self.ignore_interrupt:
            self.returncode = 0
            self.done.set()

    async def wait(self):
        await self.done.wait()
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9
        self.done.set()


def install_process(monkeypatch, data=b"\xe8\x03" * 1600):
    processes = []
    commands = []

    async def launch(*command, **kwargs):
        process = Process(data, command)
        processes.append(process)
        commands.append((command, kwargs))
        return process

    monkeypatch.setattr(capture.asyncio, "create_subprocess_exec", launch)
    return processes, commands


def test_capture_fixed_pcm_arguments_stops_and_removes_temporary_file(monkeypatch):
    processes, commands = install_process(monkeypatch)
    recorder = capture.PipeWireRecorder(executable="/usr/bin/pw-record", device="my mic")
    audio = asyncio.run(recorder.capture(AsyncMock(return_value="")))
    _validate_wav(audio)
    command, options = commands[0]
    assert command[:-1] == (
        "/usr/bin/pw-record",
        "--raw",
        "--rate",
        "16000",
        "--channels",
        "1",
        "--format",
        "s16",
        "--target",
        "my mic",
    )
    assert options["stdin"] == capture.asyncio.subprocess.DEVNULL
    assert processes[0].signals == [signal.SIGINT]
    assert not processes[0].path.exists()


@pytest.mark.parametrize("mode", ["cancel-text", "eof", "task-cancel", "timeout"])
def test_cancelled_capture_closes_process_and_discards_audio(monkeypatch, mode):
    processes, _ = install_process(monkeypatch)

    async def exercise():
        recorder = capture.PipeWireRecorder(executable="pw-record")
        if mode == "timeout":

            async def ready(*_):
                raise TimeoutError

            monkeypatch.setattr(recorder, "_ready", ready)
        entered = asyncio.Event()

        async def stop():
            entered.set()
            if mode == "cancel-text":
                return "q"
            if mode == "eof":
                raise EOFError
            await asyncio.Event().wait()

        task = asyncio.create_task(recorder.capture(stop))
        if mode == "task-cancel":
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
        expected = (
            asyncio.CancelledError
            if mode == "task-cancel"
            else (EOFError if mode == "eof" else VoiceError)
        )
        with pytest.raises(expected):
            await task
        assert processes[0].returncode is not None
        assert not processes[0].path.exists()

    asyncio.run(exercise())


def test_input_process_failure_interrupts_terminal_wait(monkeypatch):
    processes, _ = install_process(monkeypatch)

    async def exercise():
        async def stop():
            processes[0].returncode = 1
            processes[0].done.set()
            await asyncio.Event().wait()

        recorder = capture.PipeWireRecorder(executable="pw-record")
        with pytest.raises(VoiceError, match="unexpectedly"):
            await asyncio.wait_for(recorder.capture(stop), 2)
        assert not processes[0].path.exists()

    asyncio.run(exercise())


@pytest.mark.parametrize("data", [b"\x00\x00" * 1600, b"\x01", b"\xff\x7f" * 32001])
def test_silence_partial_samples_and_oversize_are_discarded(monkeypatch, data):
    processes, _ = install_process(monkeypatch, data)
    recorder = capture.PipeWireRecorder(executable="pw-record", max_seconds=1)
    with pytest.raises(VoiceError):
        asyncio.run(recorder.capture(AsyncMock(return_value="")))
    assert processes[0].returncode is not None
    assert not processes[0].path.exists()


def test_unresponsive_process_is_killed(monkeypatch, tmp_path):
    async def exercise():
        process = Process(b"", ["pw-record", str(tmp_path / "capture.raw")], ignore_interrupt=True)
        process.path.unlink()
        wait_for = capture.asyncio.wait_for

        async def timed(awaitable, timeout):
            return await wait_for(awaitable, 0.01)

        monkeypatch.setattr(capture.asyncio, "wait_for", timed)
        recorder = capture.PipeWireRecorder(executable="pw-record")
        await recorder._stop(process)
        assert process.killed and process.returncode == -9

    asyncio.run(exercise())


def test_auto_selection_does_not_require_a_portaudio_import(monkeypatch):
    monkeypatch.setattr(capture.shutil, "which", lambda _: "/usr/bin/pw-record")
    recorder, kind = capture.select_recorder()
    assert isinstance(recorder, capture.PipeWireRecorder) and kind == "pipewire"
    monkeypatch.setattr(capture.shutil, "which", lambda _: None)
    recorder, kind = capture.select_recorder(device="2")
    assert recorder.device == 2 and kind == "sounddevice"
    with pytest.raises(VoiceError, match="unavailable"):
        capture.select_recorder("pipewire")


def test_cancel_during_spawn_stops_process_before_returning(monkeypatch):
    async def exercise():
        entered = asyncio.Event()
        release = asyncio.Event()
        processes = []

        async def launch(*command, **kwargs):
            process = Process(b"\xe8\x03" * 1600, command)
            processes.append(process)
            entered.set()
            await release.wait()
            return process

        monkeypatch.setattr(capture.asyncio, "create_subprocess_exec", launch)
        recorder = capture.PipeWireRecorder(executable="pw-record")
        task = asyncio.create_task(recorder.capture(AsyncMock(return_value="")))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        assert processes[0].returncode is not None
        assert not processes[0].path.exists()

    asyncio.run(exercise())


@pytest.mark.parametrize("allow_silence", [False, True])
def test_silence_requires_explicit_benchmark_opt_in(monkeypatch, allow_silence):
    install_process(monkeypatch, data=b"\0\0" * 1600)
    recorder = capture.PipeWireRecorder(executable="pw-record", allow_silence=allow_silence)
    if allow_silence:
        _validate_wav(asyncio.run(recorder.capture(AsyncMock(return_value=""))))
    else:
        with pytest.raises(VoiceError, match="No audible input"):
            asyncio.run(recorder.capture(AsyncMock(return_value="")))
