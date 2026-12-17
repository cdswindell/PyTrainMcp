#!/usr/bin/env python3
"""Record and compare speech recognizers directly from this checkout."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from pytrain_mcp.speech_benchmark import main

    raise SystemExit(main())
