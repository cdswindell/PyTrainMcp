#!/usr/bin/env python3
"""Capture final validation samples from the source kit."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "PyTrainMcp" / "src"))
from pytrain_mcp.speech_final_validation import main  # noqa: E402

raise SystemExit(main())
