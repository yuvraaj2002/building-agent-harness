"""Request occupancy uses one usage baseline plus new history, never billing totals."""

from harness.enums import RoleEnum
from harness.memory.context_manager import ContextManager, estimate_delta_tokens
from harness.providers.model_metadata import ModelMetadata
from harness.types import Message, TokenUsage
from harness.types.context import ContextSnapshot


def user(text):
    return Message(role=RoleEnum.USER, content=text)


def assistant(text="Done", *, input_tokens=1000, output_tokens=100):
    return Message(
        role=RoleEnum.ASSISTANT, provider="fixture", model="model", content=text,
        usage=TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens),
    )


def budget():
    return ContextManager(ModelMetadata(context_window=10_000, max_output_tokens=1000))


def test_next_request_uses_latest_response_total_plus_delta_only():
    tracker = budget()
    history = [user("First"), assistant(input_tokens=5000, output_tokens=500),
               user("Second"), assistant(input_tokens=1000, output_tokens=100)]
    previous = tracker.record(history, history[-1].usage, model="model")
    # Saved CONTEXT_UPDATED events restore this exact envelope on restart.
    previous = ContextSnapshot.model_validate_json(previous.model_dump_json())
    additions = [user("Continue with the next task")]
    snapshot = tracker.estimate([*history, *additions], model="model", previous=previous)

    assert previous.last_turn_total_tokens == 1100
    assert snapshot.input_tokens == 1100 + estimate_delta_tokens(additions)
    assert snapshot.threshold_tokens == 7200
    assert not snapshot.compaction_required


def test_large_tool_result_is_included_in_delta_without_recounting_old_history():
    tracker = budget()
    history = [user("Inspect the log"), assistant()]
    previous = tracker.record(history, history[-1].usage, model="model")
    additions = [Message(role=RoleEnum.TOOL, name="read_file", content="x" * 35_000)]
    snapshot = tracker.estimate([*history, *additions], model="model", previous=previous)

    assert estimate_delta_tokens(additions) >= 10_000
    assert snapshot.input_tokens == 1100 + estimate_delta_tokens(additions)
    assert snapshot.compaction_required


def test_initial_request_uses_full_local_request_estimate():
    snapshot = budget().estimate([user("First")], model="model", full_estimate=lambda: 7200)
    assert snapshot.input_tokens == 7200
    assert snapshot.compaction_required


def test_threshold_is_configurable_and_output_is_reserved_once():
    metadata = ModelMetadata(context_window=10_000, max_output_tokens=1000)
    tracker = ContextManager(metadata, ratio=.5)
    snapshot = tracker.estimate([user("hello")], model="model", full_estimate=lambda: 4500)
    assert snapshot.threshold_tokens == 4500
    assert snapshot.max_input_tokens == 4499
    assert snapshot.compaction_required


def test_changed_system_context_invalidates_baseline():
    tracker = budget()
    history = [Message(role=RoleEnum.SYSTEM, content="Original instructions"), user("First"), assistant()]
    previous = tracker.record(history, history[-1].usage, model="model")
    changed = [Message(role=RoleEnum.SYSTEM, content="New instructions"), *history[1:], user("Next")]
    snapshot = tracker.estimate(changed, model="model", previous=previous, full_estimate=lambda: 321)
    assert snapshot.input_tokens == 321


def test_changed_provider_or_tool_configuration_invalidates_baseline():
    tracker = budget()
    history = [user("First"), assistant()]
    previous = tracker.record(history, history[-1].usage, model="model", request_signature="provider-a:tools-v1")
    snapshot = tracker.estimate(
        [*history, user("Next")], model="model", previous=previous,
        request_signature="provider-b:tools-v2", full_estimate=lambda: 456,
    )
    assert snapshot.input_tokens == 456


def test_changed_model_invalidates_baseline():
    tracker = budget()
    history = [user("First"), assistant()]
    previous = tracker.record(history, history[-1].usage, model="model")
    snapshot = tracker.estimate([*history, user("Next")], model="other", previous=previous, full_estimate=lambda: 789)
    assert snapshot.input_tokens == 789


def test_compacted_history_invalidates_prior_request_baseline():
    tracker = budget()
    history = [user("Older turn"), assistant(), user("Recent turn"), assistant()]
    previous = tracker.record(history, history[-1].usage, model="model")
    compacted = [Message(role=RoleEnum.SYSTEM, content="Session context summary"), *history[2:], user("Next")]
    snapshot = tracker.estimate(compacted, model="model", previous=previous, full_estimate=lambda: 250)
    assert snapshot.input_tokens == 250


def test_partial_provider_usage_uses_full_local_estimate():
    tracker = budget()
    history = [user("First"), assistant(output_tokens=None)]
    previous = ContextSnapshot(
        model="model", context_window=10_000, input_tokens=1000, threshold_tokens=7200,
        measurement="last_call", count_source="provider_reported_usage",
    )
    snapshot = tracker.estimate([*history, user("Next")], model="model", previous=previous, full_estimate=lambda: 333)
    assert snapshot.input_tokens == 333


def test_serialized_history_fallback_is_local_and_conservative():
    snapshot = budget().estimate([user("x" * 350)], model="model")
    assert snapshot.input_tokens >= 100
    assert snapshot.input_tokens < 200


def test_one_manager_budgets_and_summarizes_without_constructing_services():
    calls = []

    class Summarizer:
        def generate(self, messages, *, model, tools=True):
            calls.append((messages, model))
            return assistant('## Completed work\nFinished the first task.')

    manager = ContextManager(
        ModelMetadata(context_window=10_000, max_output_tokens=1000),
        summarizer=Summarizer(), model='summary-model',
    )
    history = [user('First task'), assistant(), user('Next task')]
    snapshot = manager.estimate(history, model='summary-model', full_estimate=lambda: 7500)
    assert snapshot.compaction_required
    summary = manager.preview(history, snapshot)
    assert summary.summarized_through_message_index == 1
    assert summary.text.startswith('## Completed work')
    assert len(calls) == 1
    assert calls[0][1] == 'summary-model'
    assert 'Next task' not in calls[0][0][0].content
