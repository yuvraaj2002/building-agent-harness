import json
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.memory import context_config
from harness.memory.context_management import ContextWindow
from harness.providers import DEFAULT_MODEL, OllamaModel


def test_turn_loads_selected_skill_before_preflight_and_generation(tmp_path, monkeypatch):
    directory = tmp_path / "project" / ".agents" / "skills" / "sample"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        "---\nname: sample\ndescription: A sample skill.\n---\nUse a numbered example.\n", encoding="utf-8",
    )
    monkeypatch.setattr(
        ContextWindow, "_liquid_tokenizer",
        staticmethod(lambda: SimpleNamespace(encode=lambda *args, **kwargs: SimpleNamespace(ids=range(10)))),
    )
    chats = []

    def ollama(request):
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{
                "name": DEFAULT_MODEL, "digest": context_config.LIQUID_DIGEST, "context_length": 32768,
            }]})
        body = json.loads(request.content)
        chats.append(body)
        if body.get("_debug_render_only"):
            return httpx.Response(200, json={"_debug_info": {"rendered_template": "rendered"}})
        return httpx.Response(200, json={
            "message": {"content": "Done."}, "done": True, "prompt_eval_count": 10, "eval_count": 1,
        })

    with httpx.Client(transport=httpx.MockTransport(ollama)) as ollama_client:
        monkeypatch.setattr(
            "harness.api.runtime_factory.OllamaModel",
            lambda registry, **kwargs: OllamaModel(registry, client=ollama_client, **kwargs),
        )
        with TestClient(create_app()) as client:
            sid = client.post("/sessions", json={}).json()["id"]
            store = client.app.state.sessions
            session = store.get(sid)
            session.source_repo = str(tmp_path / "project")
            store.save(session)
            assert client.get("/skills", params={"session_id": sid}).json() == [
                {"name": "sample", "description": "A sample skill."},
            ]
            url = f"/sessions/{sid}/messages"
            missing = client.post(url, json={"content": "Explain caching.", "skill_name": "removed"})
            assert missing.status_code == 404
            assert missing.json()["detail"] == "unknown skill: removed"
            assert client.get(f"/sessions/{sid}").json()["messages"] == []
            assert chats == []

            selected = client.post(url, json={"content": "Explain caching.", "skill_name": "sample"})
            assert '"status": "ok"' in selected.text, selected.text
            preflight, generation = chats
            assert preflight["_debug_render_only"]
            assert preflight["messages"] == generation["messages"]
            system, user = generation["messages"]
            assert system["role"] == "system"
            assert "User-selected skill (sample) for this turn:" in system["content"]
            assert "Use a numbered example." in system["content"]
            assert "A sample skill." not in system["content"]
            assert user["content"] == "Explain caching."
            assert all(tool["function"]["name"] != "load_skill" for tool in generation.get("tools", []))
            persisted = client.get(f"/sessions/{sid}").json()["messages"]
            assert [message["role"] for message in persisted] == ["user", "assistant"]
            assert persisted[0]["content"] == "Explain caching."

            followup = client.post(url, json={"content": "What else?"})
            assert '"status": "ok"' in followup.text
            assert all("Use a numbered example." not in message["content"] for message in chats[-1]["messages"])
