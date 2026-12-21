"""Prompt counting for pinned whisper.cpp's byte-wise longest-token tokenizer.

Read only the GGML header and vocabulary, never the tensor weights. The byte
regex and greedy matching mirror whisper.cpp 96ec4d9's tokenize() implementation.
"""

import re
import struct

_WORDS = re.compile(
    rb"'s|'t|'re|'ve|'m|'ll|'d| ?[a-zA-Z]+| ?[0-9]+| ?[^\sa-zA-Z0-9]+|\s+(?!\S)|\s+"
)


class WhisperPromptTokenizer:
    def __init__(self, model):
        with open(model, "rb") as stream:

            def read(size):
                data = stream.read(size)
                if len(data) != size:
                    raise ValueError("Truncated GGML prompt vocabulary.")
                return data

            header = struct.unpack("<12i", read(48))
            if header[0] != 0x67676D6C or header[6] != 448:
                raise ValueError("Unsupported GGML prompt context.")
            self.budget = header[6] // 2 - 1
            mel, fft = struct.unpack("<2i", read(8))
            if not (0 < mel <= 160 and 0 < fft <= 1024):
                raise ValueError("Invalid GGML filter dimensions.")
            read(mel * fft * 4)
            count = struct.unpack("<i", read(4))[0]
            if not 256 <= count <= 100000:
                raise ValueError("Invalid GGML vocabulary size.")
            self.tokens = set()
            total = 0
            for _ in range(count):
                size = struct.unpack("<I", read(4))[0]
                total += size
                if size > 4096 or total > 8 * 1024 * 1024:
                    raise ValueError("Oversized GGML vocabulary.")
                token = read(size)
                if token:
                    self.tokens.add(token)
            self.max_bytes = max(map(len, self.tokens))

    def count(self, text):
        count = 0
        for match in _WORDS.finditer(text.encode("utf-8")):
            word = match.group()
            start = 0
            while start < len(word):
                for end in range(min(len(word), start + self.max_bytes), start, -1):
                    if word[start:end] in self.tokens:
                        count += 1
                        start = end
                        break
                else:
                    raise ValueError("Prompt contains bytes absent from the model vocabulary.")
        return count
