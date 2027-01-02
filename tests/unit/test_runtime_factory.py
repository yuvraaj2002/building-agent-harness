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


def test_runtime_factory_passes_effective_compaction_ratios_to_context_manager(monkeypatch):
    from harness.memory import context_config
    from harness.settings.session import SessionSettings
    from harness.settings.workspace import WorkspaceSettings

    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        'create_model',
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    session = Session(id='ratios', provider='deepseek', model='test')

    # 1. Defaults from context_config when no settings are provided.
    built_default, res_default, _ = runtime_factory.build_runtime_for_session(session)
    try:
        assert built_default.context_manager.ratio == context_config.COMPACTION_THRESHOLD_RATIO
        assert built_default.context_manager.tail_ratio == context_config.TAIL_PRESERVATION_RATIO
    finally:
        res_default.close()

    # 2. WorkspaceSettings ratios used when SessionSettings does not override them.
    ws_settings = WorkspaceSettings(compaction_threshold_ratio=0.72, tail_preservation_ratio=0.12)
    built_ws, res_ws, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(),
        workspace_settings=ws_settings,
    )
    try:
        assert built_ws.context_manager.ratio == 0.72
        assert built_ws.context_manager.tail_ratio == 0.12
    finally:
        res_ws.close()

    # 3. SessionSettings overrides take precedence per-field over WorkspaceSettings.
    built_override, res_override, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(compaction_threshold_ratio=0.6),
        workspace_settings=ws_settings,
    )
    try:
        assert built_override.context_manager.ratio == 0.6
        assert built_override.context_manager.tail_ratio == 0.12
    finally:
        res_override.close()


def test_runtime_factory_passes_effective_max_tool_output_chars_to_context_and_runtime(monkeypatch):
    from harness.memory import context_config
    from harness.settings.session import SessionSettings
    from harness.settings.workspace import WorkspaceSettings

    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        'create_model',
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    session = Session(id='tool-cap', provider='deepseek', model='test')

    # 1. Defaults from context_config when no settings are provided.
    built_default, res_default, _ = runtime_factory.build_runtime_for_session(session)
    try:
        assert built_default.context_manager.max_tool_output_chars == context_config.MAX_TOOL_OUTPUT_CHARS
        assert built_default.max_tool_output_chars == context_config.MAX_TOOL_OUTPUT_CHARS
    finally:
        res_default.close()

    # 2. WorkspaceSettings value used when SessionSettings does not override it.
    ws_settings = WorkspaceSettings(max_tool_output_chars=2048)
    built_ws, res_ws, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(),
        workspace_settings=ws_settings,
    )
    try:
        assert built_ws.context_manager.max_tool_output_chars == 2048
        assert built_ws.max_tool_output_chars == 2048
    finally:
        res_ws.close()

    # 3. SessionSettings override takes precedence over WorkspaceSettings.
    built_override, res_override, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(max_tool_output_chars=512),
        workspace_settings=ws_settings,
    )
    try:
        assert built_override.context_manager.max_tool_output_chars == 512
        assert built_override.max_tool_output_chars == 512
    finally:
        res_override.close()


def test_runtime_factory_passes_effective_hot_tail_messages_to_runtime(monkeypatch):
    from harness.memory import context_config
    from harness.settings.session import SessionSettings
    from harness.settings.workspace import WorkspaceSettings

    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        'create_model',
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    session = Session(id='hot-tail', provider='deepseek', model='test')

    # 1. Default from context_config when no settings are provided.
    built_default, res_default, _ = runtime_factory.build_runtime_for_session(session)
    try:
        assert built_default.hot_tail_messages == context_config.HOT_TAIL_MESSAGES
    finally:
        res_default.close()

    # 2. WorkspaceSettings value used when SessionSettings does not override it.
    ws_settings = WorkspaceSettings(hot_tail_messages=12)
    built_ws, res_ws, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(),
        workspace_settings=ws_settings,
    )
    try:
        assert built_ws.hot_tail_messages == 12
    finally:
        res_ws.close()

    # 3. SessionSettings override (including 0 boundary) takes precedence over WorkspaceSettings.
    built_override, res_override, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(hot_tail_messages=0),
        workspace_settings=ws_settings,
    )
    try:
        assert built_override.hot_tail_messages == 0
    finally:
        res_override.close()


def test_runtime_factory_respects_skill_search_mode(tmp_path, monkeypatch):
    from pathlib import Path
    from harness.settings.session import SessionSettings
    from harness.settings.workspace import WorkspaceSettings
    from harness.skills import SkillRegistry

    monkeypatch.setattr(Path, 'home', lambda: tmp_path / 'home')
    SkillRegistry.clear_cache()

    workspace = tmp_path / 'workspace'
    for idx in range(4):
        skill_dir = workspace / '.agents' / 'skills' / f'skill-{idx}'
        skill_dir.mkdir(parents=True)
        (skill_dir / 'SKILL.md').write_text(
            f'---\nname: skill-{idx}\ndescription: Skill {idx} description that is long enough to exceed the catalog budget.\n---\nBody.\n',
            encoding='utf-8',
        )

    monkeypatch.setattr(runtime_factory, '_build_tool_registry', lambda *args, **kwargs: ToolRegistry())
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        'create_model',
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )

    enqueued_batches = []

    class _FakeIndex:
        def enqueue_missing(self, skills):
            enqueued_batches.append([s.name for s in skills])
            return len(enqueued_batches[-1])

    fake_index = _FakeIndex()
    index_calls = []
    monkeypatch.setattr(
        runtime_factory,
        'get_embedding_index',
        lambda data_dir: (index_calls.append(data_dir), fake_index)[1],
    )

    search_kwargs = []
    real_make_search_skills = runtime_factory.make_search_skills

    def _capture_search_skills(*args, **kwargs):
        search_kwargs.append(kwargs)
        return real_make_search_skills(*args, **kwargs)

    monkeypatch.setattr(runtime_factory, 'make_search_skills', _capture_search_skills)

    data_dir = tmp_path / 'data'
    session = Session(id='skill-mode', provider='deepseek', model='test', workspace=str(workspace))

    # 1. WorkspaceSettings skill_search_mode="keyword" skips embedding index lookup.
    ws_keyword = WorkspaceSettings(
        trust_workspace_skills=True,
        max_skill_catalog_chars=200,
        skill_search_mode='keyword',
    )
    _, res_kw, _ = runtime_factory.build_runtime_for_session(
        session,
        workspace_settings=ws_keyword,
        data_dir=data_dir,
    )
    res_kw.close()
    assert index_calls == []
    assert enqueued_batches == []
    assert search_kwargs[-1]['embedding_index'] is None

    # 2. SessionSettings override to "hybrid" enables embedding index lookup and enqueue.
    _, res_hyb, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(skill_search_mode='hybrid'),
        workspace_settings=ws_keyword,
        data_dir=data_dir,
    )
    res_hyb.close()
    assert len(index_calls) == 1
    assert len(enqueued_batches) == 1
    assert search_kwargs[-1]['embedding_index'] is fake_index

    # 3. SessionSettings override to "keyword" disables embedding index even when workspace is "hybrid".
    ws_hybrid = WorkspaceSettings(
        trust_workspace_skills=True,
        max_skill_catalog_chars=200,
        skill_search_mode='hybrid',
    )
    _, res_sess_kw, _ = runtime_factory.build_runtime_for_session(
        session,
        session_settings=SessionSettings(skill_search_mode='keyword'),
        workspace_settings=ws_hybrid,
        data_dir=data_dir,
    )
    res_sess_kw.close()
    assert len(index_calls) == 1
    assert len(enqueued_batches) == 1
    assert search_kwargs[-1]['embedding_index'] is None
