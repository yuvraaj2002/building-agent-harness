"""Shared context-window limits and verified tokenizer configuration."""

CONTEXT_WINDOW = 32768
# Maximum generation length, reserved inside the compaction threshold.
RESERVED_OUTPUT = 4096
COMPACTION_FRACTION = 0.85

# Pinning down the exact repo and the liquid model tokenizer's version
LIQUID_REPO = "LiquidAI/LFM2.5-1.2B-Instruct"
LIQUID_REVISION = "b9d816ab510f9a28dca37cb182e9da8b0226e13c"
# Local GGUF whose rendered requests were checked against provider prompt counts.
LIQUID_DIGEST = "e0b3029914daaf4236d5040ed72cef10c8d283946d20ac87abf51bdd07660228"
LIQUID_MODEL = "liquidai/lfm2.5-1.2b-instruct"
