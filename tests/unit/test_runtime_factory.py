"""Run setup constructs services eagerly and owns their complete lifetime."""
from types import SimpleNamespace

import pytest

from harness.api import runtime_factory
from harness.providers.model_metadata import ModelMetadata
from harness.tools import ToolRegistry
from harness.types import Session


@pytest.mark.parametrize('fail_at', [None, 'summarizer', 'runtime'])
def test_setup_owns_eager_dependencies_and_rolls_back(monkeypatch, fail_at):
    created = []
    closed = []

    def create(*args, **kwargs):
        if len(created) == 1 and fail_at == 'summarizer':
            raise RuntimeError('setup failed')
        name = 'main' if not created else 'summary'
        adapter = SimpleNamespace(metadata=ModelMetadata(), close=lambda: closed.append(name))
        created.append(adapter)
        return adapter

    monkeypatch.setattr(runtime_factory.provider_registry, 'create_model', create)
    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    real_runtime = runtime_factory.AgentRuntime

    def runtime(**kwargs):
        assert len(created) == 2
        assert kwargs['context_manager'].metadata is created[0].metadata
        assert kwargs['context_manager'].summarizer is created[1]
        assert callable(kwargs['context_manager'].preview)
        if fail_at == 'runtime':
            raise RuntimeError('setup failed')
        return real_runtime(**kwargs)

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
    assert closed == (['main'] if fail_at == 'summarizer' else ['summary', 'main'])
