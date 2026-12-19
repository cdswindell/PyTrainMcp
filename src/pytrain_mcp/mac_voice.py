"""Prepare the explicit Mac voice pilot without opening audio or layout connections."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import sysconfig
from pathlib import Path

from .local_voice import WHISPER_REVISION, LocalVoiceConfig
from .speech_models import GGML_SMALL_EN, ensure_model
from .version import add_version_argument
from .whisper_local import check_binary, read_prompt


def python_library():
    """Locate either a framework or shared-library CPython installation."""
    candidates = [Path(sys.base_prefix) / "Python"]
    directory, library = sysconfig.get_config_var("LIBDIR"), sysconfig.get_config_var("LDLIBRARY")
    if directory and library:
        candidates.append(Path(directory) / library)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise ValueError("This Python installation has no loadable library for the Mac app launcher.")


def prepare(root, cache, env_file=None):
    if sys.platform != "darwin":
        raise ValueError("The Mac voice pilot requires macOS.")
    root, cache = Path(root).expanduser().resolve(), Path(cache).expanduser().resolve()
    native = root / "whisper-metal"
    _, build = check_binary(native)
    if (
        build.get("revision") != WHISPER_REVISION
        or build.get("gpu_backend") != "Metal"
        or build.get("architecture") != platform.machine()
    ):
        raise ValueError("The native Metal build does not match this Mac or pinned revision.")
    read_prompt(root / "railway-vocabulary.txt")
    path = root / "voice.json"
    if path.exists():
        config = LocalVoiceConfig.read(path)
        if config.backend != "metal":
            raise ValueError("The Mac pilot configuration must select the metal backend.")
        model_dir = config.model_dir
        values = json.loads(path.read_text())
    else:
        model_dir = cache / "ggml-small.en"
        values = dict(
            enabled=True,
            backend="metal",
            native_dir=str(native),
            model_dir=str(model_dir),
            vocabulary_file=str(root / "railway-vocabulary.txt"),
            roster_vocabulary=True,
            cloud_env_file=str(root / ".env"),
        )
    if env_file is not None:
        env_file = Path(env_file).expanduser().resolve()
        if not env_file.is_file():
            raise ValueError("The supplied .env file does not exist.")
        values["cloud_env_file"] = str(env_file)
    downloaded = ensure_model(GGML_SMALL_EN, model_dir)
    temporary = root / ".voice-config.tmp"
    temporary.write_text(json.dumps(values, indent=2) + "\n")
    temporary.replace(path)
    print("Verified small.en model downloaded." if downloaded else "Using verified cached model.")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_version_argument(parser)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/pytrain-voice")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args(argv)
    print(prepare(args.root, args.cache, args.env_file))


if __name__ == "__main__":
    main()
