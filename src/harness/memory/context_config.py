"""Provider-independent context defaults and configurable budget margins."""

import os

CONTEXT_WINDOW = 32768
MAX_OUTPUT_TOKENS = 4096
MAX_TOOL_OUTPUT_CHARS = 12_000
COMPACTION_THRESHOLD_RATIO = float(os.getenv("HARNESS_COMPACTION_THRESHOLD_RATIO", "0.80"))
EXACT_COUNT_NEAR_THRESHOLD_MIN = float(os.getenv("HARNESS_EXACT_COUNT_BAND_MIN", "0.75"))
EXACT_COUNT_NEAR_THRESHOLD_MAX = float(os.getenv("HARNESS_EXACT_COUNT_BAND_MAX", "0.85"))
TAIL_PRESERVATION_RATIO = float(os.getenv("HARNESS_TAIL_PRESERVATION_RATIO", "0.20"))
# Compatibility for existing callers; the runtime uses the ratio above.
COMPACTION_PERCENT = 80
COMPACTION_PREVIEW_BUDGET_PERCENT = 90
