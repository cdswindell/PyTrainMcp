"""Opt-in gate for the optional PyCab voice/MCP feature; no provider imports."""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class VoiceFeatureConfig:
    path: Path
    configured: bool
    reason: str
    api_key: str | None = field(default=None, repr=False, compare=False)


def read_voice_feature_config(path: Path) -> VoiceFeatureConfig:
    """Require a key declared in this explicit file, not just an inherited env var.

    Parsing does not modify process environment or validate credentials online.
    The caller initializes providers/MCP only after configured=True, performs its
    normal provider preflight, and keeps manual PyCab available on failure.
    """
    path = Path(path)
    try:
        from .environment import merge_environment

        merge_environment(path)
        if not path.is_file():
            return VoiceFeatureConfig(path, False, "Voice is disabled: its .env file is missing.")
        from dotenv import dotenv_values

        values = dotenv_values(path, interpolate=False)
        key = values.get("OPENAI_API_KEY")
    except ImportError:
        return VoiceFeatureConfig(path, False, "Voice dependencies are not installed.")
    except (OSError, UnicodeError, ValueError):
        return VoiceFeatureConfig(
            path, False, "Voice is disabled: its .env file could not be read."
        )
    if not isinstance(key, str) or not key.strip():
        return VoiceFeatureConfig(
            path, False, "Voice is disabled: OPENAI_API_KEY is missing or empty in .env."
        )
    if key.strip().startswith(("$", "${")):
        return VoiceFeatureConfig(
            path, False, "Voice is disabled: .env must contain the API key value."
        )
    return VoiceFeatureConfig(path, True, "Voice credentials are configured.", key.strip())
