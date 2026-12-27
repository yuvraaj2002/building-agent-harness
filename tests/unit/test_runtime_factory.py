"""Run setup constructs services eagerly and owns their complete lifetime."""
from types import SimpleNamespace

import pytest

from harness.api import runtime_factory
from harness.providers.model_metadata import ModelMetadata
from harness.tools import ToolRegistry
from harness.types import Session


@pytest.mark.parametrize('fail_at', [None, 'context', 'runtime'])
def test_setup_owns_eager_dependencies_and_rolls_back(monkeypatch, fail_at):
    created = []
    closed = []

    def create(*args, **kwargs):
        name = 'main' if not created else 'summary'
        adapter = SimpleNamespace(metadata=ModelMetadata(), close=lambda: closed.append(name))
        created.append(adapter)
        return adapter

    monkeypatch.setattr(runtime_factory.provider_registry, 'create_model', create)
    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    real_runtime = runtime_factory.AgentRuntime

    def runtime(**kwargs):
        assert len(created) == 1
        assert kwargs['context_manager'].metadata is created[0].metadata
        assert kwargs['context_manager'].summarizer is created[0]
        assert callable(kwargs['context_manager'].preview)
        if fail_at == 'runtime':
            raise RuntimeError('setup failed')
        return real_runtime(**kwargs)

    real_context = runtime_factory.ContextManager

    def context(*args, **kwargs):
        if fail_at == 'context':
            raise RuntimeError('setup failed')
        return real_context(*args, **kwargs)

    monkeypatch.setattr(runtime_factory, 'ContextManager', context)
    monkeypatch.setattr(runtime_factory, 'AgentRuntime', runtime)
    session = Session(id='setup', provider='deepseek', model='test')
    if fail_at:
        with pytest.raises(RuntimeError, match='setup failed'):
            runtime_factory.build_runtime_for_session(session)
    else:
        built, resources, _ = runtime_factory.build_runtime_for_session(session)
        assert built.adapter is created[0]
        assert closed == []
        # Dependencies already exist even when the run never needs compaction.
        resources.close()
        resources.close()
    assert closed == ['main']


def test_runtime_factory_prefers_saved_session_settings_limits(monkeypatch):
    from harness.providers import model_metadata
    from harness.settings.session import SessionSettings

    monkeypatch.setattr(model_metadata, 'CATALOG_LIMITS', {})
    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    captured_metadata = []

    def create(provider, *, model, registry, metadata=None):
        captured_metadata.append(metadata)
        return SimpleNamespace(
            metadata=metadata or model_metadata.resolve_model_metadata(provider, model),
            close=lambda: None,
        )

    monkeypatch.setattr(runtime_factory.provider_registry, 'create_model', create)
    session = Session(id='saved-limits', provider='openrouter', model='openai/gpt-4o-mini')
    saved = SessionSettings(
        provider='openrouter',
        model='openai/gpt-4o-mini',
        context_window=200_000,
        max_output_tokens=16_000,
    )

    built, resources, _ = runtime_factory.build_runtime_for_session(session, session_settings=saved)
    try:
        assert built.context_manager.metadata.context_window == 200_000
        assert built.context_manager.metadata.max_output_tokens == 16_000
        assert built.context_manager.metadata.context_window_source == 'session'
        assert captured_metadata[-1].context_window == 200_000
    finally:
        resources.close()

    # Without saved limits, falls back to TTL cache / resolve_model_metadata.
    model_metadata.record_catalog_limits('openrouter', 'openai/gpt-4o-mini', '', {
        'context_length': 128_000,
        'top_provider': {'max_completion_tokens': 12_000},
    })
    built_fallback, resources_fallback, _ = runtime_factory.build_runtime_for_session(
        session, session_settings=SessionSettings(provider='openrouter', model='openai/gpt-4o-mini'),
    )
    try:
        assert captured_metadata[-1] is None
        assert built_fallback.context_manager.metadata.context_window == 128_000
        assert built_fallback.context_manager.metadata.max_output_tokens == 12_000
        assert built_fallback.context_manager.metadata.context_window_source == 'catalog'
    finally:
        resources_fallback.close()
