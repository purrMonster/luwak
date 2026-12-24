import pytest
from conftest import KEY, OWNER
from fastapi.testclient import TestClient

from luwak.app import create_app

AUTH = {"Authorization": f"Bearer {KEY}"}
HEAD = AUTH | {"X-OpenWebUI-User-Email": OWNER}


def body(model="luwak-public", **more):
    return {"model": model, "messages": [{"role": "user", "content": "When does the backup run?"}], **more}


@pytest.fixture
def client(brain):
    with TestClient(create_app(brain, clock=False)) as c:
        yield c


def test_needs_the_key(client):
    assert client.get("/healthz").json()["ok"]
    for path in ("/v1/models", "/v1/status"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/v1/chat/completions", json=body()).status_code == 401


def test_lists_both_models(client):
    assert [m["id"] for m in client.get("/v1/models", headers=AUTH).json()["data"]] == ["luwak-public", "luwak-private"]


@pytest.mark.parametrize("model", ["luwak-public", "luwak-private"])
@pytest.mark.parametrize("who", [{}, {"X-OpenWebUI-User-Email": "someone@example.test"}])
def test_only_the_owner_gets_answers(client, claude_saw, model, who):
    got = client.post("/v1/chat/completions", headers=AUTH | who, json=body(model)).json()
    assert got["choices"][0]["message"]["content"] == "luwak only answers its owner."
    assert claude_saw() == []


def test_answers_plain_and_streamed(client):
    got = client.post("/v1/chat/completions", headers=HEAD, json=body()).json()
    assert "runbook.md" in got["choices"][0]["message"]["content"]
    text = client.post("/v1/chat/completions", headers=HEAD, json=body(stream=True)).text
    assert "runbook.md" in text and text.rstrip().endswith("data: [DONE]")


def test_unknown_model(client):
    assert client.post("/v1/chat/completions", headers=HEAD, json=body("gpt")).status_code == 404


def test_a_chat_with_files_is_told_why_and_reaches_no_model(client, claude_saw):
    wrapped = "### Task:\nRespond to the user query using the provided context, incorporating citations.\n<context>x</context>"
    ask = lambda text: client.post("/v1/chat/completions", headers=HEAD, json={
        "model": "luwak-public", "messages": [{"role": "user", "content": text}]}).json()["choices"][0]["message"]["content"]
    assert "can't read files" in ask(wrapped)
    assert ask("### Task:\nGenerate a concise title summarizing the chat history.") == "{}"
    assert claude_saw() == []


def test_earlier_messages_are_handed_over_newest_first(client, brain, monkeypatch):
    got = []
    monkeypatch.setattr(brain, "reply", lambda text, tier, before=(): got.append((text, before)) or "ok")
    say = lambda role, text: {"role": role, "content": text}
    client.post("/v1/chat/completions", headers=HEAD, json={"model": "luwak-public", "messages": [
        say("user", "one"), say("assistant", "x"), say("user", "two"), say("assistant", "y"), say("user", [{"type": "text", "text": "three"}][0]["text"])]})
    client.post("/v1/chat/completions", headers=HEAD, json={"model": "luwak-public", "messages": []})
    assert got == [("three", [("two", "y"), ("one", "x")]), ("", [])]
