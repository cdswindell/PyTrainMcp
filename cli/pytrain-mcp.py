#!/usr/bin/env python3
"""Run the MCP stdio server directly from a PyTrainMcp checkout."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

    from pytrain_mcp.__main__ import main

    raise SystemExit(main())
