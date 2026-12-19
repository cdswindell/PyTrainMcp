"""Versions of the imported MCP code and optional PyTrain runtime, without startup."""

from __future__ import annotations

import argparse
from functools import cache
from importlib import import_module
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version
from pathlib import Path


def get_version() -> str:
    """Prefer live checkout metadata, then the version embedded in the imported build."""
    root = Path(__file__).resolve().parents[2]
    if (root / ".git").exists() and (root / "pyproject.toml").is_file():
        try:
            return _checkout_version(root)
        except ImportError:
            pass  # An exported/minimal checkout may lack the optional build tool.
    try:
        from ._version import version

        return version
    except ImportError:
        try:
            return distribution_version("pytrain-mcp")
        except PackageNotFoundError:
            return "development"


@cache
def _checkout_version(root: Path) -> str:
    from setuptools_scm import get_version as git_version

    return git_version(root=str(root), version_scheme="only-version", fallback_version="0.0.0")


def get_display_version() -> str:
    release, separator, _ = get_version().partition("+")
    return release + separator


def get_pytrain_version() -> str:
    """Ask the imported PyTrain code, rather than guessing its distribution variant."""
    try:
        pytrain = import_module("pytrain")
    except ModuleNotFoundError as exc:
        return "not installed" if exc.name == "pytrain" else "unavailable"
    except ImportError:
        return "unavailable"
    try:
        value = pytrain.get_version()
        return value if isinstance(value, str) and value else "unavailable"
    except Exception:
        return "unavailable"


class _PrintVersions(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        print(f"{parser.prog} {get_display_version()} (PyTrain {get_pytrain_version()})")
        parser.exit()


def add_version_argument(parser: argparse.ArgumentParser) -> None:
    """Resolve versions only on explicit request, before credentials or runtime setup."""
    parser.add_argument(
        "-v",
        "-version",
        "--version",
        action=_PrintVersions,
        nargs=0,
        help="Show MCP and installed PyTrain versions and exit.",
    )
