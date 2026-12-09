import json

import httpx
import pytest

from harness.enums import RoleEnum
from harness.memory import context_config
from harness.memory.context import ContextCountingUnavailable, ContextWindow
from harness.providers import OllamaModel
from harness.tools import build_default_registry
from harness.types import Message

MODEL = "LiquidAI/lfm2.5-1.2b-instruct:latest"


def test_provider_renders_full_request_without_truncation_and_uses_active_capacity(monkeypatch, tmp_path):
    requests = []
    def handler(request):
        requests.append(request)
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": context_config.LIQUID_DIGEST, "context_length": 32768}]})
        body = json.loads(request.content)
        assert body["_debug_render_only"] is True
        assert body["truncate"] is False and body["shift"] is False
        assert body["options"] == {"num_ctx": 32768, "num_predict": 4096}
        assert body["messages"][-1]["content"] == "hello"
        assert body["tools"]
        return httpx.Response(200, json={"_debug_info": {"rendered_template": "rendered roles + tools + content"}})
    def count(model, digest, rendered):
        assert (model, digest, rendered) == (MODEL, context_config.LIQUID_DIGEST, "rendered roles + tools + content")
        return 27853
    monkeypatch.setattr(ContextWindow, "count_rendered_prompt", staticmethod(count))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = OllamaModel(build_default_registry(workspace=tmp_path), model=MODEL, client=client)
        snapshot = model.preflight([Message(role=RoleEnum.USER, content="hello")])
    assert snapshot.compaction_required
    assert snapshot.context_window == 32768
    assert [r.url.path for r in requests] == ["/api/chat", "/api/ps"]


def test_no_render_debug_support_fails_closed():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"message": {"content": "answer"}}))) as client:
        model = OllamaModel(build_default_registry(), model=MODEL, client=client)
        with pytest.raises(ContextCountingUnavailable, match="rendered prompt"):
            model.preflight([Message(role=RoleEnum.USER, content="hello")])


def test_unverified_model_or_changed_digest_has_no_approximate_fallback():
    with pytest.raises(ContextCountingUnavailable, match="needs tokenizer validation"):
        ContextWindow.count_rendered_prompt(MODEL, "changed-digest", "hello")
    with pytest.raises(ContextCountingUnavailable, match="needs tokenizer validation"):
        ContextWindow.count_rendered_prompt("some-other-model", context_config.LIQUID_DIGEST, "hello")
