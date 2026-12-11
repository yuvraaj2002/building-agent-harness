"""Generate structured summaries for session-only context compaction."""

import json
from collections import deque
from collections.abc import Callable

from pydantic import BaseModel, Field

from harness.enums import RoleEnum
from harness.prompts.context_compaction_prompt import (
    CONTEXT_COMPACTION_MESSAGE_TEMPLATE,
    CONTEXT_COMPACTION_SYSTEM_PROMPT,
    CONTEXT_COMPACTION_USER_PROMPT,
)
from harness.providers.ollama_model import OllamaModel
from harness.types.message import Message


class ContextCompaction(BaseModel):
    """Summary of an older transcript prefix for continuing the same session."""

    summarized_through_message_index: int = Field(
        ge=0,
        description="Highest zero-based message index included in the compacted prefix.",
    )
    current_objective: str | None = Field(
        default=None,
        description="The active task or outcome the conversation is pursuing.",
    )
    success_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(
        default_factory=list,
        description="Settled decisions still in force. Include who made each decision when relevant.",
    )
    relevant_facts: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(
        default_factory=list,
        description="Open questions and provisional choices that still need a decision.",
    )
    pending_actions: list[str] = Field(default_factory=list)
    workspace_or_tool_state: list[str] = Field(
        default_factory=list,
        description="Relevant current state that cannot be cheaply recovered from files or tools.",
    )

    def to_text(self) -> str:
        """Render the structured summary as one block of conversation context."""
        sections = []
        if self.current_objective:
            sections.append(f"Objective\n{self.current_objective}")
        for heading, items in (
            ("Success criteria", self.success_criteria),
            ("Constraints", self.constraints),
            ("Decisions", self.decisions),
            ("Relevant facts", self.relevant_facts),
            ("Unresolved questions", self.unresolved_questions),
            ("Pending actions", self.pending_actions),
            ("Workspace and tool state", self.workspace_or_tool_state),
        ):
            if items:
                bullets = "\n".join(f"- {item}" for item in items)
                sections.append(f"{heading}\n{bullets}")
        return CONTEXT_COMPACTION_MESSAGE_TEMPLATE.format(
            last_index=self.summarized_through_message_index,
            sections="\n\n".join(sections),
        ).rstrip()


class ContextCompactor:
    """Summarize a caller-selected transcript prefix through the shared Ollama engine."""

    def __init__(self, engine: OllamaModel, *, model: str) -> None:
        self.engine = engine
        self.model = model

    def select_prefix(
        self,
        messages: list[Message],
        *,
        input_budget: int,
        count_tokens: Callable[[str], int],
        system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> int:
        """Return the split index, or zero if no complete prefix fits.

        The budget is for input after reserving summary output. The counter
        must match the compaction model's rendered prompt.
        """
        if input_budget < 0:
            raise ValueError("Compaction input budget cannot be negative")

        boundaries: list[int] = []
        pending_tools: deque[str] = deque()
        in_turn = False
        turn_complete = False
        for index, message in enumerate(messages):
            if pending_tools:
                if message.role != RoleEnum.TOOL or message.name != pending_tools[0]:
                    break
                pending_tools.popleft()
            elif message.role == RoleEnum.USER:
                if in_turn:
                    if not turn_complete:
                        break
                    boundaries.append(index)
                in_turn = True
                turn_complete = False
            elif message.role == RoleEnum.ASSISTANT and in_turn:
                pending_tools.extend(call.name for call in message.tool_calls)
                turn_complete = not pending_tools
            elif message.role == RoleEnum.TOOL:
                break
        else:
            # On the first turn, a finished tool batch is a usable checkpoint
            # even if the agent paused before writing its final reply.
            if not boundaries and in_turn and not pending_tools and messages[-1].role == RoleEnum.TOOL:
                boundaries.append(len(messages))

        for cut in reversed(boundaries):
            body = self.engine.request_body(
                self._prompt_messages(messages[:cut]),
                model=self.model,
                system_prompt=system_prompt,
                response_schema=ContextCompaction,
            )
            tokens = count_tokens(self.engine.render_prompt(body))
            if tokens < 0:
                raise ValueError("Rendered prompt token count cannot be negative")
            if tokens <= input_budget:
                return cut
        return 0

    def compact(
        self,
        messages: list[Message],
        *,
        system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> ContextCompaction:
        summary = self.engine.generate(
            self._prompt_messages(messages),
            model=self.model,
            system_prompt=system_prompt,
            response_schema=ContextCompaction,
        )
        # This boundary describes the input supplied by the caller.
        return summary.model_copy(update={"summarized_through_message_index": len(messages) - 1})

    @staticmethod
    def _prompt_messages(messages: list[Message]) -> list[Message]:
        if not messages:
            raise ValueError("Context compaction requires at least one message")

        transcript = [
            {
                "index": index,
                **message.model_dump(
                    mode="json",
                    include={"role", "content", "name", "tool_calls", "skipped_tool_calls", "stop_reason"},
                    exclude_defaults=True,
                ),
            }
            for index, message in enumerate(messages)
        ]
        prompt = CONTEXT_COMPACTION_USER_PROMPT.format(
            last_index=len(messages) - 1,
            messages=json.dumps(transcript, ensure_ascii=False),
        )
        return [Message(role=RoleEnum.USER, content=prompt)]
