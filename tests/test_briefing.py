"""The briefing: right dates and counts, honest about what it couldn't check, and nothing sent to a model."""
import threading
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from luwak import briefing
from luwak.app import create_app
from luwak.brain import Brain
from luwak.config import PUBLIC, Settings, from_env
from luwak.house import HouseError
from conftest import KEY, fake_embed

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 24, 8, 0, tzinfo=IST)
SPEAK = "speak-key-that-is-long-enough"
TASKS = [
    {"title": "late", "due_date": "2026-12-20T10:00:00Z", "done": False},
    {"title": "just after midnight here", "due_date": "2026-12-23T18:35:00Z", "done": False},     # 00:05 on the 24th in India
    {"title": "all day", "due_date": "2026-12-23T18:30:00Z", "done": False},
    {"title": "tomorrow here", "due_date": "2026-12-24T18:30:00Z", "done": False},
    {"title": "no date", "due_date": "0001-01-01T00:00:00Z", "done": False},
    {"title": "finished", "due_date": "2026-12-20T10:00:00Z", "done": True},
]


def vikunja(request):
    assert request.method == "GET"
    page = int(request.url.params["page"])
    return httpx.Response(200, json={"items": TASKS[(page - 1) * 3:page * 3], "total_pages": 2})


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class FakeHouse:
    def overview(self):
        return "Sunny, 24 degrees", ["Corridor (Bulb C)"]


S = Settings(tz="Asia/Kolkata", vikunja_url="https://v.test", vikunja_token="t", ntfy_url="https://n.test", ntfy_token="n")


def test_dates_are_the_owners_dates_and_every_page_is_read():
    b = briefing.build(S, FakeHouse(), [], NOW, client(vikunja))
    assert b.overdue == ["late (since 20 Dec)"]
    assert b.today == ["all day", "00:05 just after midnight here"]
    assert "Sunny, 24 degrees" in b.text() and "Corridor (Bulb C)" in b.text()


def test_spoken_gives_counts_only():
    said = briefing.build(S, FakeHouse(), [], NOW, client(vikunja)).spoken()
    assert said == ("It's Thursday. Sunny, 24 degrees. 2 tasks are due today, and 1 is overdue. 1 light does not respond.")


def test_a_failure_is_never_shown_as_nothing_due():
    class Down:
        def overview(self):
            raise HouseError("Home Assistant can't be reached")
    b = briefing.build(S, Down(), [], NOW, client(lambda r: httpx.Response(500)))
    for said in (b.text(), b.spoken()):
        assert "couldn't check your tasks or the house" in said and "No tasks" not in said


def test_quiet_projects(tmp_path):
    for name, status, last in (("old", "active", "2026-12-01"), ("new", "active", "2026-12-20"), ("parked", "parked", "2026-01-01")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "PROJECT.md").write_text(f"---\nproject: {name}\nstatus: {status}\nlast_activity: {last}\n---\n# x\n")
    (tmp_path / "none").mkdir()
    assert briefing.quiet_projects(sorted(tmp_path.iterdir()), date(2026, 12, 24)) == ["old, since 1 Dec"]


def test_push_goes_to_the_topic_with_the_token():
    seen = []
    ok = briefing.push(S, briefing.Briefing(NOW.date()), client(lambda r: seen.append(r) or httpx.Response(200)))
    assert ok and str(seen[0].url) == "https://n.test/luwak-briefing" and seen[0].headers["authorization"] == "Bearer n"
    assert not briefing.push(S, briefing.Briefing(NOW.date()), client(lambda r: httpx.Response(403)))


def test_an_unsent_briefing_is_tried_again_and_a_sent_one_is_not(settings, monkeypatch):
    settings.ntfy_url, settings.ntfy_token, settings.index_at = "https://n.test", "n", "23:59"
    b = Brain(settings, embed=fake_embed)
    monkeypatch.setattr(b, "now", lambda: NOW)
    monkeypatch.setattr(b, "reindex", lambda: {})
    pushed = []
    monkeypatch.setattr(briefing, "push", lambda s, x: pushed.append(x) or len(pushed) == 2)

    class Ticks:
        left = 60

        def wait(self, _):
            self.left -= 1
            return self.left < 0
    b.run_clock(Ticks())
    assert len(pushed) == 2


def test_the_speaking_key_opens_one_door(settings):
    settings.speak_key = SPEAK
    b = Brain(settings, embed=fake_embed)
    api = TestClient(create_app(b, clock=False))
    speak, full = {"Authorization": f"Bearer {SPEAK}"}, {"Authorization": f"Bearer {KEY}"}
    assert "speech" in api.get("/v1/briefing/spoken", headers=speak).json()
    assert api.get("/v1/briefing/spoken", headers=full).status_code == 401
    assert api.get("/v1/briefing/spoken").status_code == 401
    assert api.get("/v1/status", headers=speak).status_code == 401
    assert api.post("/v1/chat/completions", headers=speak, json={"model": "luwak-public", "messages": []}).status_code == 401
    settings.speak_key = ""
    assert api.get("/v1/briefing/spoken", headers={"Authorization": "Bearer "}).status_code == 401


def test_the_vault_is_never_read_for_the_briefing(settings, notes_dirs, claude_saw):
    pub, priv = notes_dirs
    (priv / "PROJECT.md").write_text("---\nproject: secret-plan\nstatus: active\nlast_activity: 2020-01-01\n---\n")
    b = Brain(settings, embed=fake_embed)
    assert "secret-plan" not in b.reply("briefing", PUBLIC) and claude_saw() == []


@pytest.mark.parametrize("extra", [{"LUWAK_BRIEF_AT": "8am"}, {"LUWAK_SPEAK_KEY": "short"}, {"LUWAK_SPEAK_KEY": KEY}])
def test_bad_settings_stop_the_start(tmp_path, extra):
    (tmp_path / "s.yaml").write_text("sources: []\n")
    env = {"LUWAK_API_KEY": KEY, "LUWAK_OWNERS": "o@example.test", "LUWAK_SOURCES": str(tmp_path / "s.yaml")}
    assert from_env(env)
    with pytest.raises(ValueError):
        from_env(env | extra)


def test_a_slow_service_is_named_and_does_not_hold_up_the_rest():
    let_go = threading.Event()

    class Slow(FakeHouse):
        def overview(self):
            let_go.wait(5)
            return super().overview()
    start = time.monotonic()
    b = briefing.build(S, Slow(), [], NOW, client(vikunja), seconds=0.3)
    let_go.set()
    assert time.monotonic() - start < 2
    assert b.problems == ["the house"] and b.today
    assert "I couldn't check the house." in b.spoken()


def test_a_long_briefing_stays_a_message_and_not_a_file():
    raw = briefing.fit("\n".join(["- ₹ नमस्ते a long task"] * 400))
    assert len(raw) < 4096 and raw.decode().endswith("task\n…") and briefing.fit("short") == b"short"
