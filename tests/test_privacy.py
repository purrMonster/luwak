"""The rules that don't bend. A failure here means private text could leave: never relax one to get to green."""
import json
import logging

import httpx
import pytest
from conftest import CANARY, KEY, OWNER, fake_embed
from fastapi.testclient import TestClient

from luwak.app import create_app
from luwak.brain import Brain
from luwak.config import PRIVATE, PUBLIC, load_sources
from luwak.models import ClaudeCode, ModelError, Venice
from luwak.notes import Passage
from luwak.search import Store

HEAD = {"Authorization": f"Bearer {KEY}", "X-OpenWebUI-User-Email": OWNER}


def venice(privacy="private", sent=None, fail=False):
    def handle(request):
        if request.url.path.endswith("/models"):
            if fail:
                return httpx.Response(500)
            return httpx.Response(200, json={"data": [{"id": "private-model", "model_spec": {"privacy": privacy}}]})
        if sent is not None:
            sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "It is there [1]."}}]})
    return Venice("https://venice.test/api/v1", "k", "private-model", httpx.Client(transport=httpx.MockTransport(handle)))


def test_the_canary_is_really_in_the_private_index(brain):
    assert any(CANARY in h.passage.text for h in brain.stores[PRIVATE].search("backup password hint"))


def test_private_text_never_reaches_claude(brain, claude_saw):
    for q in ("What is the backup password hint?", CANARY, "backup", "diary backup plans"):
        brain.reply(q, PUBLIC)
    calls = claude_saw()
    assert calls
    for call in calls:
        prompt = call["stdin"].split("\n\nQuestion:")[0]
        assert CANARY not in prompt and "diary.md" not in prompt
        assert CANARY not in json.dumps(call["env"])


def test_claude_gets_no_other_secret(brain, claude_saw, monkeypatch):
    monkeypatch.setenv("LUWAK_VENICE_KEY", "venice-secret")
    monkeypatch.setenv("LUWAK_API_KEY", KEY)
    monkeypatch.setenv("SOMETHING_ELSE", "other-secret")
    brain.reply("When does the backup run?", PUBLIC)
    given = json.dumps(claude_saw())
    assert not any(s in given for s in ("venice-secret", KEY, "other-secret"))


def test_claude_refuses_a_private_passage_even_if_handed_one(fake_claude, claude_saw):
    with pytest.raises(ModelError):
        ClaudeCode(str(fake_claude)).answer("q", [Passage("pub", PUBLIC, "a.md", "h", "fine"),
                                                  Passage("vault", PRIVATE, "b.md", "h", CANARY)])
    assert claude_saw() == []


def test_each_index_refuses_the_other_tier(tmp_path):
    with pytest.raises(ValueError):
        Store(tmp_path / "p.db", PUBLIC).replace("vault", [Passage("vault", PRIVATE, "b.md", "h", "t")])


@pytest.mark.parametrize("model", [dict(privacy="anonymized"), dict(privacy=None), dict(fail=True)])
def test_nothing_is_sent_unless_venice_says_private_and_claude_never_steps_in(settings, claude_saw, model):
    sent = []
    b = Brain(settings, models={PUBLIC: ClaudeCode(settings.claude_bin), PRIVATE: venice(sent=sent, **model)}, embed=fake_embed)
    b.reindex()
    assert "couldn't answer" in b.reply("What is the backup password hint?", PRIVATE)
    assert sent == [] and claude_saw() == []


def test_private_question_goes_to_venice_only(settings, claude_saw):
    sent = []
    b = Brain(settings, models={PUBLIC: ClaudeCode(settings.claude_bin), PRIVATE: venice(sent=sent)}, embed=fake_embed)
    b.reindex()
    assert "diary.md" in b.reply("What is the backup password hint?", PRIVATE)
    assert CANARY in json.dumps(sent) and claude_saw() == []


@pytest.mark.parametrize("text", ["turn off the bedroom light", "Hey luwak, dim the living room lights to 20%",
                                  "is the corridor light on?", "clean the kitchen", "lights off", "send Tingu home",
                                  "briefing", "good morning", "what's due today?"])
def test_house_and_briefing_requests_never_reach_a_model(brain, claude_saw, text):
    assert "connected yet" in brain.reply(text, PUBLIC).lower()
    assert claude_saw() == []


@pytest.mark.parametrize("text", ["why did Tingu stop docking?", "how do I set up the vacuum fix?", "clean up steps for backups?",
                                  "what did I decide about the kitchen speaker?"])
def test_questions_about_the_house_are_still_questions(text):
    from luwak.house import is_house
    assert not is_house(text)


def test_earlier_chat_and_housekeeping_stay_here(brain, claude_saw):
    with TestClient(create_app(brain, clock=False)) as c:
        chat = [{"role": "user", "content": "old"}, {"role": "assistant", "content": CANARY},
                {"role": "user", "content": "When does the backup run?"}]
        assert c.post("/v1/chat/completions", headers=HEAD, json={"model": "luwak-public", "messages": chat}).status_code == 200
        task = [{"role": "user", "content": f"### Task:\nMake a title\n<chat_history>{CANARY}</chat_history>"}]
        c.post("/v1/chat/completions", headers=HEAD, json={"model": "luwak-public", "messages": task})
    assert len(claude_saw()) == 1 and CANARY not in json.dumps(claude_saw())


def test_private_text_is_not_logged(brain, caplog):
    caplog.set_level(logging.DEBUG)
    brain.reindex()
    brain.reply("What is the backup password hint?", PUBLIC)
    assert CANARY not in caplog.text and "password hint" not in caplog.text


@pytest.mark.parametrize("text, words", [
    ("sources:\n - {name: a, path: /x}", "tier"),
    ("sources:\n - {name: a, path: /x, tier: pubic}", "tier"),
    ("sources:\n - {name: a, tier: public, url: 'https://x.test/r', token_env: T}", "token"),
    ("sources:\n - {name: a, tier: public, path: /v/sub}\n - {name: b, tier: private, path: /v}", "overlaps"),
    ("sources:\n - {name: a, tier: public, path: /v}\n - {name: b, tier: private, path: /v/sub}", "overlaps"),
])
def test_an_unclear_source_stops_luwak_from_starting(tmp_path, text, words):
    file = tmp_path / "s.yaml"
    file.write_text(text)
    with pytest.raises(ValueError, match=words):
        load_sources(str(file))
