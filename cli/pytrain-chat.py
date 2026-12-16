#!/usr/bin/env python3
"""Run the natural-language console directly from a PyTrainMcp checkout."""

import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))

    from pytrain_mcp.chat import main

    raise SystemExit(main(source_launcher=root / "cli" / "pytrain-mcp.py"))
