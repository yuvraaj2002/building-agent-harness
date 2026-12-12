"""Shared context-window limits and verified tokenizer configuration."""

CONTEXT_WINDOW = 32768
# Provider generation cap, independent of the compaction threshold.
MAX_OUTPUT_TOKENS = 4096
# Low trigger for exercising compaction previews in the UI.
COMPACTION_PERCENT = 80
COMPACTION_PREVIEW_BUDGET_PERCENT = 90

# Pinning down the exact repo and the liquid model tokenizer's version
LIQUID_REPO = "LiquidAI/LFM2.5-1.2B-Instruct"
LIQUID_REVISION = "b9d816ab510f9a28dca37cb182e9da8b0226e13c"
# Local GGUF whose rendered requests were checked against provider prompt counts.
LIQUID_DIGEST = "e0b3029914daaf4236d5040ed72cef10c8d283946d20ac87abf51bdd07660228"
LIQUID_MODEL = "liquidai/lfm2.5-1.2b-instruct"
