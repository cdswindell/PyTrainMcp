#!/usr/bin/env python3
"""Run the source-checkout Vulkan benchmark from the Deck kit."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "PyTrainMcp" / "src"))
from pytrain_mcp.speech_vulkan import main  # noqa: E402

raise SystemExit(main())
