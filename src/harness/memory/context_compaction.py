"""Prompt and structured output models for session-only context compaction."""
from typing import Literal

from pydantic import BaseModel, Field


class SourcedSessionItem(BaseModel):
    """A compact continuity item tied to evidence in the source transcript."""

    content: str = Field(
        min_length=1,
        description="A concise statement needed to continue the current session.",
    )
    source_message_indices: list[int] = Field(
        min_length=1,
        description="Zero-based message indices supporting this item.",
    )
    certainty: Literal["explicit", "inferred"] = Field(
        description="Whether the source states this directly or it is a necessary inference.",
    )


class SessionDecision(SourcedSessionItem):
    status: Literal["settled", "provisional"] = Field(
        description="Whether the decision is final or still open to revision.",
    )


class ContextCompaction(BaseModel):
    """Structured summary of an older transcript prefix for this session only."""

    summarized_through_message_index: int = Field(
        ge=0,
        description="Highest zero-based message index included in the compacted prefix.",
    )
    current_objective: SourcedSessionItem | None = Field(
        default=None,
        description="The active task or outcome the conversation is pursuing.",
    )
    success_criteria: list[SourcedSessionItem] = Field(default_factory=list)
    constraints: list[SourcedSessionItem] = Field(default_factory=list)
    decisions: list[SessionDecision] = Field(default_factory=list)
    relevant_facts: list[SourcedSessionItem] = Field(
        default_factory=list,
        description="Only facts needed to continue the current session, not durable user memory.",
    )
    unresolved_questions: list[SourcedSessionItem] = Field(default_factory=list)
    pending_actions: list[SourcedSessionItem] = Field(default_factory=list)
    workspace_or_tool_state: list[SourcedSessionItem] = Field(
        default_factory=list,
        description="Relevant current state that cannot be cheaply recovered from tools or files.",
    )


CONTEXT_COMPACTION_SYSTEM_PROMPT = """You compact an older prefix of a conversation so the same session can continue.
Return only data that helps the next assistant turn continue the current session.
This is session continuity, not a user profile, long-term memory, or a general
conversation summary.

Extract the active objective, success criteria, constraints, decisions and their
status, relevant facts, unresolved questions, pending actions, and workspace or
tool state that cannot be cheaply recovered. Omit greetings, repetition,
resolved details, and background that does not affect the current task. Keep
items concise and preserve important names, values, paths, and distinctions.

Use only the supplied messages. Do not invent facts, resolve open questions, or
turn an inference into an explicit fact. Include the zero-based source message
indices for every item and mark it explicit or inferred. If an item has no
support in the source, omit it. If the transcript contains no item for a field,
return an empty list or null as required by the schema.

Do not summarize system/developer instructions, tool protocols, or exact code,
logs, tool arguments, and tool results as though a paraphrase could replace
them. The calling application must preserve any required recent message tail
and exact evidence separately. Do not create knowledge intended for a future
session."""


CONTEXT_COMPACTION_USER_PROMPT = """Compact the supplied transcript prefix into the requested schema.

The input contains messages with zero-based indices. Set
`summarized_through_message_index` to the highest index included in the prefix.
Do not assume later messages are included.

Transcript prefix:
{messages}"""
