"""The failure log: complete enough to fix things from, and careful with private words."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import CANARY, fake_embed

from luwak import briefing
from luwak.brain import FAILURES, FORGET, NOT_FOUND, WRONG, Brain
from luwak.config import PRIVATE, PUBLIC
from luwak.failures import KEEP, Failures
from test_house import FakeHA, ha, house  # noqa: F401


@pytest.fixture
def b(settings, house):  # noqa: F811
    b = Brain(settings, embed=fake_embed, house=house)
    b.reindex()
    b.failures.drop()
    return b


def test_failures_are_listed_and_successes_are_not(b):
    b.reply("turn on the bedroom light", PUBLIC)
    b.reply("When does the backup run?", PUBLIC)
    assert b.reply("failures", PUBLIC) == "No failures are written down."
    b.reply("turn on the kitchen lights", PRIVATE)
    b.reply("run the command", PUBLIC)
    b.reply("run the command", PUBLIC)
    b.ask = lambda text, tier: NOT_FOUND
    b.reply("zebra quagga", PUBLIC)
    got = b.reply("Show me the failures.", PUBLIC)
    assert "4 failures" in got and "turn on the kitchen lights\n  luwak: I didn't understand \"kitchen\"" in got
    assert "2 times): run the command" in got and "zebra quagga" in got
    assert b.reply("forget the failures", PUBLIC) == "I deleted 4 failures from the list."


def test_private_words_show_only_in_full_and_only_in_a_private_chat(b, claude_saw):
    b.reply(f"run the {CANARY}", PRIVATE)
    b.ask = lambda text, tier: NOT_FOUND
    b.reply(f"zebra {CANARY}", PRIVATE)
    b.reply("wrong", PRIVATE, [(f"what is {CANARY}", f"It is {CANARY}")])
    for tier, ask in ((PUBLIC, "failures"), (PRIVATE, "failures"), (PUBLIC, "failures in full")):
        assert CANARY not in b.reply(ask, tier)
    assert "(private message)" in b.reply("failures", PRIVATE)
    full = b.reply("failures in full", PRIVATE)
    assert full.count(CANARY) >= 3 and "before you paste it" in full
    assert claude_saw() == [] and (b.failures.file.stat().st_mode & 0o777) == 0o600


def test_switching_the_private_half_off_forgets_its_failures(b, settings):
    b.reply(f"run the {CANARY}", PRIVATE)
    b.reply("run the command", PUBLIC)
    settings.venice_key = ""
    again = Brain(settings, embed=fake_embed)
    assert CANARY not in again.failures.file.read_text() and "run the command" in again.reply("failures", PUBLIC)


def test_a_wrong_answer_can_be_marked_but_a_briefing_is_never_copied(b):
    b.reply("that's wrong", PUBLIC, [("When does the backup run?", "On Mars [1].")])
    b.reply("Wrong!", PUBLIC, [("brief me", "Boss: secret contract")])
    got = b.reply("failures", PUBLIC)
    assert "On Mars" in got and "(a briefing)" in got and "contract" not in b.failures.file.read_text()


def test_a_crash_is_said_and_written_down_without_its_message(b, monkeypatch):
    def boom(*a):
        raise RuntimeError(f"near {CANARY}")
    monkeypatch.setattr(b, "ask", boom)
    assert "Something broke" in b.reply("What is up with it?", PUBLIC)
    got = b.reply("failures", PUBLIC)
    assert "RuntimeError at test_failures.py" in got and CANARY not in got


def test_a_failed_part_of_the_briefing_is_named_only(b, monkeypatch):
    monkeypatch.setattr(briefing, "build", lambda *a, **k: briefing.Briefing(b.now().date(), problems=["your email"]))
    b.reply("brief me", PUBLIC)
    assert "couldn't check your email" in b.reply("failures", PUBLIC)


def test_the_file_stays_small_and_survives_a_cut_line(tmp_path):
    f, now = Failures(tmp_path / "f.jsonl"), datetime(2026, 12, 24, tzinfo=timezone.utc)
    f.add(now - timedelta(days=100), "notes", "old", "", False)
    f._write([{"at": now, "kind": "notes", "text": str(i), "answer": "", "secret": False, "version": "x"} for i in range(KEEP + 5)])
    with f.file.open("a") as h:
        h.write('{"at": "2026-')
    f.add(now, "notes", "new", "", False)
    lines = f.file.read_text().splitlines()
    assert len(lines) == KEEP and json.loads(lines[-1])["text"] == "new"
    f.add(now + timedelta(days=100), "notes", "later", "", False)
    assert len(f.file.read_text().splitlines()) == 1


@pytest.mark.parametrize("text", ["what failures did the restic backup have?", "what is wrong with sieve?", "clear the cache", "failures of the vacuum", "wrong port in Traefik"])
def test_questions_about_failures_go_to_the_notes(text):
    assert not FAILURES.match(text) and not FORGET.match(text) and not WRONG.match(text)
