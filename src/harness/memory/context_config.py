"""Shared provider-independent context-window limits."""
CONTEXT_WINDOW = 32768
# Provider generation cap, independent of the compaction threshold.
MAX_OUTPUT_TOKENS = 4096
# Low trigger for exercising compaction previews in the UI.
COMPACTION_PERCENT = 80
COMPACTION_PREVIEW_BUDGET_PERCENT = 90
