"""Context policy and model-specific counting; no summaries or approximate fallback."""
from __future__ import annotations

from functools import lru_cache
from collections.abc import Callable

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
    def count_liquid_prompt(cls, rendered: str) -> int:
        """Count rendered input for the Liquid GGUF verified by preflight."""
        return len(cls._liquid_tokenizer().encode(rendered, add_special_tokens=True).ids)

    @classmethod
    def should_compact(
        cls,
        *,
        model: str,
        digest: str,
        rendered: str,
        context_window: int,
        on_context: Callable[[ContextSnapshot], None] | None = None,
    ) -> bool:
        """Count the rendered Ollama prompt and check the effective input budget."""
        if model.removesuffix(":latest").casefold() != context_config.LIQUID_MODEL or digest != context_config.LIQUID_DIGEST:
            raise ContextCountingUnavailable(
                "Preflight tokenizer compatibility is only verified for the installed Liquid "
                "LFM2.5-1.2B-Instruct GGUF. This model/digest needs tokenizer validation before use."
            )
        # The GGUF tokenizer adds BOS; the debug-rendered prompt does not contain it.
        input_tokens = cls.count_liquid_prompt(rendered)
        window = min(context_config.CONTEXT_WINDOW, context_window)
        threshold = window * context_config.COMPACTION_PERCENT // 100 + 1
        required = input_tokens >= threshold
        if on_context is not None:
            on_context(ContextSnapshot(
                model=model,
                context_window=window,
                input_tokens=input_tokens,
                threshold_tokens=threshold,
                compaction_required=required,
                reason="occupancy_threshold" if required else None,
            ))
        return required
