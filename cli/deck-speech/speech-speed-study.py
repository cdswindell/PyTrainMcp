#!/usr/bin/env python3
"""Run from the root of an existing PyTrainSpeechDeck kit."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "PyTrainMcp" / "src"))
    from pytrain_mcp.speech_speed import main

    raise SystemExit(main())
