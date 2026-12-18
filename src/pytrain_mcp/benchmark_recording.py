"""Optional PipeWire capture for the standalone benchmark, never layout control."""

from __future__ import annotations

import asyncio
import shutil
import signal
import tempfile
from array import array
from pathlib import Path

from .voice import SAMPLE_RATE, SoundDeviceRecorder, VoiceError, _wav


class PipeWireRecorder:
    def __init__(self, *, max_seconds=20, device=None, executable=None, allow_silence=False):
        self.allow_silence = allow_silence
        if not 1 <= max_seconds <= 60:
            raise ValueError("Capture duration must be between 1 and 60 seconds.")
        self.max_seconds = max_seconds
        self.device = device
        self.executable = executable or shutil.which("pw-record")
        if self.executable is None:
            raise VoiceError("pw-record is unavailable; use -recorder sounddevice with PortAudio.")

    async def _ready(self, process, path):
        # Wait for captured frames before inviting speech, rather than clipping onset.
        async with asyncio.timeout(min(5, self.max_seconds)):
            while not path.exists() or path.stat().st_size == 0:
                if process.returncode is not None:
                    raise VoiceError("PipeWire could not open the input. Check the selected mic.")
                await asyncio.sleep(0.02)

    async def _stop(self, process):
        if process.returncode is not None:
            return
        try:
            process.send_signal(signal.SIGINT)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), 2)
        except TimeoutError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    async def capture(self, stop):
        with tempfile.TemporaryDirectory(prefix="pytrain-benchmark-audio-") as folder:
            path = Path(folder) / "capture.raw"
            command = [
                self.executable,
                "--raw",
                "--rate",
                str(SAMPLE_RATE),
                "--channels",
                "1",
                "--format",
                "s16",
            ]
            if self.device is not None:
                command.extend(["--target", str(self.device)])
            command.append(str(path))
            launch = asyncio.create_task(
                asyncio.create_subprocess_exec(
                    *command,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            )
            try:
                process = await asyncio.shield(launch)
            except asyncio.CancelledError:
                try:
                    process = await launch
                except OSError:
                    pass
                else:
                    await self._stop(process)
                raise
            except OSError:
                raise VoiceError("Could not start PipeWire recording. Check pw-record.") from None
            try:
                async with asyncio.timeout(self.max_seconds):
                    await self._ready(process, path)
                    # Also abort the terminal read if the microphone process exits.
                    reader = asyncio.create_task(stop())
                    exited = asyncio.create_task(process.wait())
                    try:
                        await asyncio.wait([reader, exited], return_when=asyncio.FIRST_COMPLETED)
                        if exited.done():
                            raise VoiceError(
                                "PipeWire recording ended unexpectedly; audio discarded."
                            )
                        if reader.result().strip():
                            raise VoiceError("Recording cancelled; no audio was saved.")
                    finally:
                        for task in (reader, exited):
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(reader, exited, return_exceptions=True)
            except TimeoutError:
                raise VoiceError("Recording limit reached; audio discarded.") from None
            finally:
                await self._stop(process)
            limit = int(self.max_seconds * SAMPLE_RATE) * 2
            with path.open("rb") as stream:
                pcm = stream.read(limit + 2)
            if not pcm or len(pcm) % 2 or len(pcm) > limit:
                raise VoiceError("PipeWire capture was empty, incomplete or too long.")
            samples = array("h", pcm)
            if not self.allow_silence and max(abs(value) for value in samples) < 64:
                raise VoiceError("No audible input captured; no audio was saved.")
            return _wav(pcm)


def select_recorder(kind="auto", device=None):
    if kind not in ("auto", "pipewire", "sounddevice"):
        raise ValueError("Unknown recording backend.")
    if kind == "pipewire" or (kind == "auto" and shutil.which("pw-record")):
        return PipeWireRecorder(device=device), "pipewire"
    selected = int(device) if isinstance(device, str) and device.isdecimal() else device
    return SoundDeviceRecorder(device=selected), "sounddevice"
