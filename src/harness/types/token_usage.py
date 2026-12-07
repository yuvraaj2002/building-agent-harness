from pydantic import BaseModel, Field, computed_field


class TokenUsage(BaseModel):
    """Provider-reported counts; missing data stays unknown, never estimated."""

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    partial: bool = False

    @computed_field
    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens

    @computed_field
    @property
    def complete(self) -> bool:
        return not self.partial and self.input_tokens is not None and self.output_tokens is not None
