"""Summary data stored in the session transcript."""

from pydantic import BaseModel, Field

from harness.prompts.context_compaction_prompt import CONTEXT_COMPACTION_MESSAGE_TEMPLATE


class ContextCompaction(BaseModel):
    """Summary of an older transcript prefix for continuing the same session."""

    summarized_through_message_index: int = Field(
        ge=0,
        description="Highest zero-based message index included in the compacted prefix.",
    )
    text: str = Field(min_length=1, description="Prompt-guided session summary.")

    def to_text(self) -> str:
        """Wrap model text with the application-controlled coverage boundary."""
        return CONTEXT_COMPACTION_MESSAGE_TEMPLATE.format(
            last_index=self.summarized_through_message_index,
            sections=self.text,
        ).rstrip()
