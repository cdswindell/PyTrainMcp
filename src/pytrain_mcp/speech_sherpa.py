"""Experimental CPU-only Sherpa-ONNX benchmark recognizer, not a control service."""

from __future__ import annotations

import hashlib
import io
import sys
import tempfile
import time
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

from .speech_models import ModelCacheError, ModelSpec, invalid_files

RATE = 16000
MAX_SECONDS = 20
SHERPA_VERSION = "1.12.39"
PREFIX = "epoch-99-avg-1-chunk-16-left-64"
ENCODER = f"encoder-{PREFIX}.int8.onnx"
DECODER = f"decoder-{PREFIX}.int8.onnx"
JOINER = f"joiner-{PREFIX}.int8.onnx"
MODEL = ModelSpec(
    "csukuangfj/sherpa-onnx-streaming-zipformer-en-2023-06-26",
    "672fbf1b30579d6585301139bb363f42a0ad4a24",
    (
        (ENCODER, "0d072fd4ef956294ba9db9e9a71a541ac70659095ec4934c8453d8b2fe740187"),
        (DECODER, "98da299f471e38bb4e1a8df579b8cc9122d6039576a77e357b3c60f17dd83b02"),
        (JOINER, "d944208d660d67c8d72cd2acaeac971fa5ceb8c80e76c1968148846fedd6e297"),
        ("tokens.txt", "49e3c2646595fd907228b3c6787069658f67b17377c60aeb8619c4551b2316fb"),
        ("bpe.model", "c53433de083c4a6ad12d034550ef22de68cec62c4f58932a7b6b8b2f1e743fa5"),
    ),
    weights_file=ENCODER,
)


def pcm_samples(audio: bytes) -> array:
    """Read one bounded, uncompressed mono 16 kHz PCM16 WAV."""
    if not isinstance(audio, bytes) or not 44 < len(audio) <= RATE * MAX_SECONDS * 2 + 4096:
        raise ValueError("Invalid or oversized WAV.")
    try:
        with wave.open(io.BytesIO(audio), "rb") as stream:
            count = stream.getnframes()
            if (
                stream.getnchannels() != 1
                or stream.getsampwidth() != 2
                or stream.getframerate() != RATE
                or stream.getcomptype() != "NONE"
                or not 1 <= count <= RATE * MAX_SECONDS
            ):
                raise ValueError("Expected mono 16 kHz PCM16 WAV of at most 20 seconds.")
            raw = stream.readframes(count)
            if len(raw) != count * 2:
                raise ValueError("Truncated WAV.")
    except (wave.Error, EOFError):
        raise ValueError("Invalid WAV.") from None
    samples = array("h", raw)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


@dataclass(frozen=True)
class Recognition:
    text: str
    seconds: float
    audio_seconds: float
    release_seconds: float | None
    max_frame_lag_seconds: float | None


class SherpaRecognizer:
    """Own one warm recognizer and create a fresh stream for every saved WAV."""

    def __init__(
        self,
        model_dir: Path,
        *,
        threads: int = 2,
        chunk_ms: int = 40,
        tail_ms: int = 300,
        decoding_method: str = "greedy_search",
        hotwords_file: Path | None = None,
        hotwords_score: float = 1.5,
    ):
        if type(threads) is not int or not 1 <= threads <= 8:
            raise ValueError("Threads must be 1–8.")
        if type(chunk_ms) is not int or not 10 <= chunk_ms <= 200:
            raise ValueError("Chunk size must be 10–200 ms.")
        if type(tail_ms) is not int or not 0 <= tail_ms <= 1000:
            raise ValueError("Tail padding must be 0–1000 ms.")
        if decoding_method not in ("greedy_search", "modified_beam_search"):
            raise ValueError("Unsupported decoding method.")
        if not 0 < hotwords_score <= 5:
            raise ValueError("Hotword score must be greater than 0 and at most 5.")
        self.chunk_ms = chunk_ms
        self.tail_ms = tail_ms
        self.hotwords_sha256 = None
        raw = None
        if hotwords_file is not None:
            if decoding_method != "modified_beam_search":
                raise ValueError("Hotwords require modified beam search.")
            with hotwords_file.open("rb") as stream:
                raw = stream.read(8193)
            if not 0 < len(raw) <= 8192 or not raw.decode("utf-8").strip() or b"\0" in raw:
                raise ValueError("Expected a nonempty UTF-8 hotwords file of at most 8192 bytes.")
            self.hotwords_sha256 = hashlib.sha256(raw).hexdigest()

        # Verify before importing/initializing native code; never download here.
        if invalid_files(MODEL, model_dir):
            raise ModelCacheError("Sherpa model missing or corrupt; run explicit preparation.")
        from importlib.metadata import version

        if version("sherpa-onnx") != SHERPA_VERSION:
            raise ModelCacheError(f"Expected sherpa-onnx=={SHERPA_VERSION}.")
        import sherpa_onnx

        def create(hotwords_path="", bpe_vocab=""):
            return sherpa_onnx.OnlineRecognizer.from_transducer(
                tokens=str(model_dir / "tokens.txt"),
                encoder=str(model_dir / ENCODER),
                decoder=str(model_dir / DECODER),
                joiner=str(model_dir / JOINER),
                num_threads=threads,
                sample_rate=RATE,
                feature_dim=80,
                provider="cpu",
                enable_endpoint_detection=False,
                decoding_method=decoding_method,
                max_active_paths=4,
                hotwords_file=hotwords_path,
                hotwords_score=hotwords_score,
                modeling_unit="bpe",
                bpe_vocab=bpe_vocab,
            )

        if raw is None:
            self.recognizer = create()
        else:
            # Sherpa's C++ tokenizer expects text pieces and scores, NOT the
            # binary SentencePiece model. Freeze both inputs for construction.
            import sentencepiece

            processor = sentencepiece.SentencePieceProcessor(
                model_file=str(model_dir / "bpe.model")
            )
            with tempfile.TemporaryDirectory(prefix="pytrain-sherpa-") as folder:
                vocab_path = Path(folder) / "bpe.vocab"
                vocab_path.write_text(
                    "".join(
                        f"{processor.id_to_piece(i)} {processor.get_score(i)}\n"
                        for i in range(processor.get_piece_size())
                    ),
                    encoding="utf-8",
                )
                words_path = Path(folder) / "hotwords.txt"
                words_path.write_bytes(raw)
                self.recognizer = create(str(words_path), str(vocab_path))

    def recognize(
        self, audio: bytes, *, paced: bool = False, clock=time.perf_counter, sleep=time.sleep
    ) -> Recognition:
        samples = pcm_samples(audio)
        recognizer = self.recognizer
        stream = recognizer.create_stream()
        frames = RATE * self.chunk_ms // 1000
        started = clock()
        max_lag = 0.0

        def drain():
            while recognizer.is_ready(stream):
                recognizer.decode_stream(stream)

        for offset in range(0, len(samples), frames):
            chunk = samples[offset : offset + frames]
            if paced:
                # A frame is available only after its last sample has been captured.
                due = started + (offset + len(chunk)) / RATE
                remaining = due - clock()
                if remaining > 0:
                    sleep(remaining)
                max_lag = max(max_lag, clock() - due)
            stream.accept_waveform(RATE, [sample / 32768.0 for sample in chunk])
            drain()

        # Pad after release, as in upstream streaming examples; no real-time sleep.
        if self.tail_ms:
            stream.accept_waveform(RATE, [0.0] * (RATE * self.tail_ms // 1000))
        stream.input_finished()
        drain()
        text = recognizer.get_result(stream)
        elapsed = clock() - started
        duration = len(samples) / RATE
        return Recognition(
            text=text,
            seconds=elapsed,
            audio_seconds=duration,
            release_seconds=max(0.0, elapsed - duration) if paced else None,
            max_frame_lag_seconds=max_lag if paced else None,
        )
