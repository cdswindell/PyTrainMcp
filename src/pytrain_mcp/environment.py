"""Prepare explicit dotenv files without starting a native PyTrain backend."""

from pathlib import Path


def merge_environment(path: Path) -> None:
    """Use shared cache support when the optional PyTrain package is installed."""
    try:
        from pytrain_env import merge_shared_environment
    except ModuleNotFoundError as exc:
        if exc.name != "pytrain_env":
            raise
        return
    merge_shared_environment(path)


def load_environment(path: Path) -> None:
    """Merge and load one local dotenv file, preserving process overrides."""
    merge_environment(path)
    if path.is_file():
        from dotenv import load_dotenv

        load_dotenv(path, override=False, interpolate=False)
