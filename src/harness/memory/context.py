"""Context policy and model-specific counting; no summaries or approximate fallback."""
from __future__ import annotations

import math
from functools import lru_cache

from harness.types.context import ContextSnapshot

CONTEXT_WINDOW = 32768
RESERVED_OUTPUT = 4096
SAFETY_MARGIN = 2048
COMPACTION_FRACTION = 0.85
LIQUID_REPO = "LiquidAI/LFM2.5-1.2B-Instruct"
LIQUID_REVISION = "b9d816ab510f9a28dca37cb182e9da8b0226e13c"
# Local GGUF whose rendered requests were checked against provider prompt counts.
LIQUID_DIGEST = "e0b3029914daaf4236d5040ed72cef10c8d283946d20ac87abf51bdd07660228"


class ContextCountingUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def liquid_tokenizer():
    from tokenizers import Tokenizer

    try:
        return Tokenizer.from_pretrained(LIQUID_REPO, revision=LIQUID_REVISION)
    except Exception as exc:
        raise ContextCountingUnavailable(
            "Cannot load the pinned Liquid tokenizer. Cache it while online before retrying; "
            "no approximate token counter is enabled."
        ) from exc


def count_rendered_prompt(model: str, digest: str, rendered: str) -> int:
    if model.removesuffix(":latest").casefold() != "liquidai/lfm2.5-1.2b-instruct" or digest != LIQUID_DIGEST:
        raise ContextCountingUnavailable(
            "Preflight tokenizer compatibility is only verified for the installed Liquid "
            "LFM2.5-1.2B-Instruct GGUF. This model/digest needs tokenizer validation before use."
        )
    # The GGUF tokenizer adds BOS; the debug-rendered prompt does not contain it.
    return len(liquid_tokenizer().encode(rendered, add_special_tokens=True).ids)


def context_snapshot(*, model: str, input_tokens: int, context_window: int,
                     output_tokens: int = 0, measurement: str = "preflight") -> ContextSnapshot:
    window = min(CONTEXT_WINDOW, context_window)
    threshold = math.ceil(window * COMPACTION_FRACTION)
    used = input_tokens + output_tokens
    reason = ("occupancy_threshold" if used >= threshold else
              "input_budget_exceeded" if input_tokens + RESERVED_OUTPUT + SAFETY_MARGIN > window else None)
    return ContextSnapshot(
        model=model, context_window=window, input_tokens=input_tokens, output_tokens=output_tokens,
        threshold_tokens=threshold, measurement=measurement,  # type: ignore[arg-type]
        reason=reason, compaction_required=reason is not None,
    )
