"""Voice tests use synthetic WAV bytes, fake microphone streams and mocked HTTP."""

import asyncio
import os
from array import array
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp import chat, voice
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def wav():
    return voice._wav(array("h", [1000] * 1600).tobytes())


class FakeStream:
    def __init__(self, *, callback, status=False, silent=False, **kwargs):
        self.callback = callback
        self.status = status
        self.silent = silent
        self.closed = False

    def __enter__(self):
        samples = array("h", [0 if self.silent else 1000] * 1600)
        self.callback(samples.tobytes(), 1600, None, self.status)
        return self

    def __exit__(self, *args):
        self.closed = True


def test_capture_closes_stream_and_builds_bounded_wav():
    streams = []

    def factory(**kwargs):
        stream = FakeStream(**kwargs)
        streams.append(stream)
        return stream

    recorder = voice.SoundDeviceRecorder(stream_factory=factory)
    stop = AsyncMock(return_value="")
    captured = asyncio.run(recorder.capture(stop))
    voice._validate_wav(captured)
    assert captured.startswith(b"RIFF")
    assert streams[0].closed
    stop.assert_awaited_once()


@pytest.mark.parametrize("mode", ["overflow", "silence", "timeout", "cancel_text"])
def test_capture_discards_failed_or_incomplete_audio(mode):
    streams = []

    def factory(**kwargs):
        stream = FakeStream(**kwargs, status=mode == "overflow", silent=mode == "silence")
        streams.append(stream)
        return stream

    stop = (
        AsyncMock(side_effect=TimeoutError)
        if mode == "timeout"
        else AsyncMock(return_value="cancel" if mode == "cancel_text" else "")
    )
    with pytest.raises(voice.VoiceError):
        asyncio.run(voice.SoundDeviceRecorder(stream_factory=factory).capture(stop))
    assert streams[0].closed


def test_cancelled_capture_closes_stream_without_transcription():
    stream = None

    def factory(**kwargs):
        nonlocal stream
        stream = FakeStream(**kwargs)
        return stream

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            voice.SoundDeviceRecorder(stream_factory=factory).capture(
                AsyncMock(side_effect=asyncio.CancelledError)
            )
        )
    assert stream.closed


def test_voice_input_is_explicit_prints_transcript_and_reports_timings(capsys):
    recorder = SimpleNamespace(capture=AsyncMock(return_value=wav()))
    transcriber = SimpleNamespace(transcribe=AsyncMock(return_value="Start engine 60"))
    read = AsyncMock(side_effect=["", "typed query"])
    ticks = iter([0, 1, 1, 3])
    report = Mock()
    source = voice.VoiceInput(
        recorder, transcriber, read_line=read, report=report, clock=lambda: next(ticks)
    )
    assert asyncio.run(source.read("prompt")) == "Start engine 60"
    assert asyncio.run(source.read("prompt")) == "typed query"
    recorder.capture.assert_awaited_once()
    transcriber.transcribe.assert_awaited_once_with(wav())
    assert [entry.args for entry in report.call_args_list] == [("capture", 1), ("transcription", 2)]
    assert 'Heard: "Start engine 60"' in capsys.readouterr().out


@pytest.mark.parametrize("failure", ["capture", "transcription", "empty"])
def test_voice_failure_yields_no_command_and_no_automatic_retry(failure, capsys):
    recorder = SimpleNamespace(capture=AsyncMock(return_value=wav()))
    transcriber = SimpleNamespace(transcribe=AsyncMock(return_value="query"))
    if failure == "capture":
        recorder.capture.side_effect = voice.VoiceError("Capture failed")
    elif failure == "transcription":
        transcriber.transcribe.side_effect = voice.VoiceError("Transcription failed")
    else:
        transcriber.transcribe.return_value = ""
    source = voice.VoiceInput(recorder, transcriber, read_line=AsyncMock(return_value=""))
    assert asyncio.run(source.read("prompt")) == ""
    assert recorder.capture.await_count == 1
    assert transcriber.transcribe.await_count == (0 if failure == "capture" else 1)
    assert capsys.readouterr().err


@pytest.mark.parametrize("approved", [True, False])
def test_transcribed_control_uses_existing_live_approval_and_context(approved):
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"tmcc_id": 60}),)), ModelTurn("Queued.")
        )
        approval = AsyncMock(return_value=approved)
        read = AsyncMock(side_effect=["Start engine 60", "q"])
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = chat.CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            assert (
                await chat._console(chat._parse_args(["-write"]), interpreter, read_command=read)
                == 0
            )
        approval.assert_awaited_once()
        assert len(backend.events) == (1 if approved else 0)
        if approved:
            assert "last engine 60" in read.call_args_list[1].args[0]

    asyncio.run(exercise())


def test_failed_transcription_never_reaches_interpreter():
    source = voice.VoiceInput(
        SimpleNamespace(capture=AsyncMock(return_value=wav())),
        SimpleNamespace(transcribe=AsyncMock(side_effect=voice.VoiceError("failed"))),
        read_line=AsyncMock(side_effect=["", "q"]),
    )
    interpreter = Mock(last_control_target=None, execute=AsyncMock())
    assert (
        asyncio.run(chat._console(chat._parse_args([]), interpreter, read_command=source.read)) == 0
    )
    interpreter.execute.assert_not_called()


@pytest.mark.parametrize("audio", [b"", b"invalid", b"x" * (voice.MAX_AUDIO_BYTES + 1)])
def test_invalid_audio_never_uploads(audio):
    create = AsyncMock()
    client = SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))
    provider = voice.OpenAITranscriber(client=client)
    with pytest.raises(voice.VoiceError):
        asyncio.run(provider.transcribe(audio))
    create.assert_not_called()


@pytest.mark.parametrize("text", ["", " " * 3, "x" * 4001, None])
def test_unusable_transcription_stops_before_command(text):
    create = AsyncMock(return_value=SimpleNamespace(text=text))
    client = SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))
    with pytest.raises(voice.VoiceError, match="No usable transcript"):
        asyncio.run(voice.OpenAITranscriber(client=client).transcribe(wav()))
    create.assert_awaited_once()


def test_installed_sdk_transcription_contract_uses_one_wav_upload():
    if os.environ.get("PYTRAIN_MCP_REQUIRE_OPENAI_TESTS") == "1":
        import openai
    else:
        openai = pytest.importorskip("openai")
    import httpx2 as httpx

    requests = []

    def reply(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": voice.DEFAULT_TRANSCRIPTION_MODEL,
                    "object": "model",
                    "created": 0,
                    "owned_by": "openai",
                },
            )
        return httpx.Response(200, json={"text": "Shut down the Amtrak"})

    async def exercise():
        async with openai.AsyncOpenAI(
            api_key="fake-key",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)),
        ) as client:
            provider = voice.OpenAITranscriber(client=client)
            await provider.check_model()
            assert await provider.transcribe(wav()) == "Shut down the Amtrak"
            await provider.aclose()  # Does not close the caller-owned SDK client.
        assert [r.url.path for r in requests] == [
            "/v1/models/gpt-transcribe",
            "/v1/audio/transcriptions",
        ]
        assert voice.DEFAULT_TRANSCRIPTION_MODEL.encode() in requests[1].content
        assert b"utterance.wav" in requests[1].content
        assert b"RIFF" in requests[1].content

    asyncio.run(exercise())


def test_transcription_preflight_failure_never_opens_layout(monkeypatch):
    transcriber = Mock(
        check_model=AsyncMock(side_effect=voice.VoiceError("unavailable")), aclose=AsyncMock()
    )
    monkeypatch.setattr(voice, "OpenAITranscriber", lambda **kwargs: transcriber)
    run = AsyncMock(side_effect=AssertionError("Must not connect layout"))
    monkeypatch.setattr(chat, "_run", run)
    args = chat._parse_args([], configure_parser=voice._voice_options)
    args.transcription_model = voice.DEFAULT_TRANSCRIPTION_MODEL
    with pytest.raises(voice.VoiceError):
        asyncio.run(voice._run(args))
    run.assert_not_called()
    transcriber.aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "options", [["-capture-seconds", "0"], ["--capture-seconds", "61"], ["-capture-seconds", "nan"]]
)
def test_voice_capture_options_are_bounded(options):
    with pytest.raises(SystemExit) as exc:
        chat._parse_args(options, configure_parser=voice._voice_options)
    assert exc.value.code == 2


def test_voice_options_accept_single_and_double_dashes():
    single = chat._parse_args(
        [
            "-demo",
            "-transcription-model",
            "custom",
            "-capture-seconds",
            "10",
            "-input-device",
            "2",
            "-voice-timings",
        ],
        configure_parser=voice._voice_options,
    )
    double = chat._parse_args(
        [
            "--demo",
            "--transcription-model",
            "custom",
            "--capture-seconds",
            "10",
            "--input-device",
            "2",
            "--voice-timings",
        ],
        configure_parser=voice._voice_options,
    )
    assert vars(single) == vars(double)


def test_terminal_reader_handles_pasted_lines_without_buffering_hang(monkeypatch):
    read_fd, write_fd = os.pipe()
    monkeypatch.setattr(
        voice.sys,
        "stdin",
        SimpleNamespace(isatty=lambda: True, fileno=lambda: read_fd, encoding="utf-8"),
    )

    async def exercise():
        os.write(write_fd, b"first\nsecond\n")
        assert await asyncio.wait_for(voice.read_terminal_line(""), 1) == "first"
        assert await asyncio.wait_for(voice.read_terminal_line(""), 1) == "second"

    try:
        asyncio.run(exercise())
    finally:
        os.close(read_fd)
        os.close(write_fd)


def test_cancelled_terminal_read_removes_reader(monkeypatch):
    read_fd, write_fd = os.pipe()
    monkeypatch.setattr(
        voice.sys,
        "stdin",
        SimpleNamespace(isatty=lambda: True, fileno=lambda: read_fd, encoding="utf-8"),
    )

    async def exercise():
        task = asyncio.create_task(voice.read_terminal_line(""))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert asyncio.get_running_loop().remove_reader(read_fd) is False

    try:
        asyncio.run(exercise())
    finally:
        os.close(read_fd)
        os.close(write_fd)


def test_network_transcription_errors_are_redacted_without_retry():
    create = AsyncMock(side_effect=RuntimeError("secret-key and private provider body"))
    client = SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))
    provider = voice.OpenAITranscriber(client=client)
    with pytest.raises(voice.VoiceError) as caught:
        asyncio.run(provider.transcribe(wav()))
    assert "secret-key" not in str(caught.value)
    assert "private" not in str(caught.value)
    create.assert_awaited_once()


def test_voice_approval_uses_async_terminal_reader_with_same_policy(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    input_mock = Mock(side_effect=AssertionError("Voice must not mix buffered terminal input"))
    monkeypatch.setattr("builtins.input", input_mock)
    reader = AsyncMock(return_value="yes")
    invocation = chat.ToolInvocation(
        "start_engine", {"scope": "engine", "tmcc_id": 88}, False, "call"
    )
    assert asyncio.run(chat._approve_live(invocation, read_line=reader, confirm_all=True)) is True
    reader.assert_awaited_once()
    input_mock.assert_not_called()


def test_voice_help_identifies_program_and_requires_no_audio_or_api(capsys):
    with pytest.raises(SystemExit) as exc:
        voice.main(["-help"])
    assert exc.value.code == 0
    assert "usage: pytrain-voice" in capsys.readouterr().out


def test_voice_startup_uses_shared_demo_console_and_closes_providers(monkeypatch):
    transcriber = Mock(check_model=AsyncMock(), aclose=AsyncMock())
    language = Mock(check_model=AsyncMock(), aclose=AsyncMock())
    source = Mock(read=AsyncMock(return_value="q"))
    monkeypatch.setattr(voice, "OpenAITranscriber", lambda **kwargs: transcriber)
    monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: language)
    monkeypatch.setattr(voice, "VoiceInput", lambda *args, **kwargs: source)
    args = chat._parse_args(["-demo"], configure_parser=voice._voice_options)
    args.model = voice.DEFAULT_MODEL
    args.transcription_model = voice.DEFAULT_TRANSCRIPTION_MODEL
    assert asyncio.run(voice._run(args)) == 0
    transcriber.check_model.assert_awaited_once()
    language.check_model.assert_awaited_once()
    source.read.assert_awaited_once()
    transcriber.aclose.assert_awaited_once()
    language.aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "options,expected",
    [
        (["-demo"], "Demo controls are simulated."),
        ([], "Live controls are disabled (read-only)."),
        (["-confirm-all"], "Live controls are disabled (read-only)."),
        (["-write"], "Speed increases and unknown positive speed changes require confirmation."),
        (["-write", "-confirm-all"], "Every live control requires confirmation."),
    ],
)
def test_voice_banner_matches_actual_confirmation_policy(monkeypatch, capsys, options, expected):
    transcriber = Mock(check_model=AsyncMock(), aclose=AsyncMock())
    monkeypatch.setattr(voice, "OpenAITranscriber", lambda **kwargs: transcriber)
    monkeypatch.setattr(voice, "SoundDeviceRecorder", Mock())
    monkeypatch.setattr(voice, "VoiceInput", Mock())
    monkeypatch.setattr(chat, "_console", AsyncMock(return_value=0))

    async def run(args, *, console, **kwargs):
        return await console(args, object(), set_echo=None)

    monkeypatch.setattr(chat, "_run", run)
    args = chat._parse_args(options, configure_parser=voice._voice_options)
    assert asyncio.run(voice._run(args)) == 0
    assert expected in capsys.readouterr().out


def test_explicit_silence_capture_keeps_valid_audio():
    def factory(**kwargs):
        return FakeStream(**kwargs, silent=True)

    recorder = voice.SoundDeviceRecorder(stream_factory=factory, allow_silence=True)
    voice._validate_wav(asyncio.run(recorder.capture(AsyncMock(return_value=""))))
