"""Context policy and model-specific counting; no summaries or approximate fallback."""
from __future__ import annotations

import math
from functools import lru_cache

from harness.memory import context_config
from harness.types.context import ContextSnapshot


class ContextCountingUnavailable(RuntimeError):
    pass


class ContextWindow:
    """Context limits, verified token counting, and per-request occupancy policy.

    Session-specific measurements remain in Session.context; this class holds no
    conversation state and can be shared across sessions.
    """

    @staticmethod
    @lru_cache(maxsize=1) # lru_cache decorator here means remember the last result of func and resuse it
    def _liquid_tokenizer():
        from tokenizers import Tokenizer

        try:
            return Tokenizer.from_pretrained(context_config.LIQUID_REPO, revision=context_config.LIQUID_REVISION)
        except Exception as exc:
            raise ContextCountingUnavailable(
                "Cannot load the pinned Liquid tokenizer. Cache it while online before retrying; "
                "no approximate token counter is enabled."
            ) from exc

    @classmethod
    def count_rendered_prompt(cls, model: str, digest: str, rendered: str) -> int:
        """Count the complete model input after Ollama applies its chat template.

        ``rendered`` is the prompt returned by Ollama's render-only preflight:
        supplied system instructions, conversation history (including user and
        assistant messages, tool calls and results), tool definitions, and the
        template's role markers, separators and assistant-generation prefix.
        Its exact contents depend on the request and the model's template.

        Encode it with the pinned Liquid tokenizer, including the BOS token
        absent from the rendered text. This counts the full prepared input,
        not just the latest user message; future generated output is excluded
        and budgeted separately through the output reservation.
        """
        if model.removesuffix(":latest").casefold() != context_config.LIQUID_MODEL or digest != context_config.LIQUID_DIGEST:
            raise ContextCountingUnavailable(
                "Preflight tokenizer compatibility is only verified for the installed Liquid "
                "LFM2.5-1.2B-Instruct GGUF. This model/digest needs tokenizer validation before use."
            )
        # The GGUF tokenizer adds BOS; the debug-rendered prompt does not contain it.
        return len(cls._liquid_tokenizer().encode(rendered, add_special_tokens=True).ids)

    @classmethod
    def evaluate_budget(cls, *, model: str, input_tokens: int, context_window: int,
                        output_tokens: int = 0, measurement: str = "preflight") -> ContextSnapshot:
        window = min(context_config.CONTEXT_WINDOW, context_window)
        threshold = math.ceil(window * context_config.COMPACTION_FRACTION)
        # After a response, its actual output joins history; reserve room for
        # the next response too. Preflight has output_tokens=0.
        budgeted = input_tokens + output_tokens + context_config.RESERVED_OUTPUT
        reason = "occupancy_threshold" if budgeted >= threshold else None
        return ContextSnapshot(
            model=model, context_window=window, input_tokens=input_tokens, output_tokens=output_tokens,
            requested_context_window=context_config.CONTEXT_WINDOW,
            reserved_output=context_config.RESERVED_OUTPUT,
            threshold_tokens=threshold, measurement=measurement,  # type: ignore[arg-type]
            reason=reason, compaction_required=reason is not None,
        )
