import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from conftest import CANARY, KEY, OWNER, fake_embed

from luwak import notes
from luwak.brain import NOT_FOUND, Brain
from luwak.config import PRIVATE, PUBLIC, from_env
from luwak.models import ClaudeCode, Model, ModelError


class Says(Model):
    reads = frozenset({PUBLIC})

    def __init__(self, text):
        self.text = text

    def _call(self, prompt):
        return self.text


def asked(settings, text, q="When does the backup run?"):
    b = Brain(settings, models={PUBLIC: Says(text)}, embed=fake_embed)
    b.reindex()
    return b.reply(q, PUBLIC)


def test_an_answer_names_its_file(brain):
    got = brain.reply("When does the backup run?", PUBLIC)
    assert "[1]" in got and "`pub/runbook.md` · Runbook > Backup" in got


@pytest.mark.parametrize("text", ["NOT_IN_NOTES", "It surely runs at noon.", "It runs at noon [99]."])
def test_no_valid_source_means_not_in_your_notes(settings, text):
    got = asked(settings, text)
    assert got.startswith(NOT_FOUND) and "noon" not in got


def test_an_empty_folder_keeps_the_last_good_index(settings, brain, notes_dirs):
    (notes_dirs[0] / "runbook.md").unlink()
    assert "kept the last good copy" in brain.reindex()["pub"]
    assert brain.stores[PUBLIC].counts()["passages"] == 1


def test_daily_limit(settings):
    settings.claude_daily = 1
    b = Brain(settings, embed=fake_embed)
    b.reindex()
    b.reply("When does the backup run?", PUBLIC)
    assert "today's limit" in b.reply("When does the backup run?", PUBLIC)


@pytest.mark.parametrize("out, words", [
    ('{"is_error": true, "result": "Invalid API key. Please run /login"}', "isn't signed in"),
    ('{"is_error": true, "result": "You have hit your limit"}', "usage limit"), ("not json", "failed"), ("", "failed")])
def test_claude_problems_are_said_plainly(tmp_path, out, words):
    prog = tmp_path / "c"
    prog.write_text(f"#!/bin/sh\ncat >/dev/null\ncat <<'X'\n{out}\nX\n")
    prog.chmod(0o755)
    from luwak.notes import Passage
    with pytest.raises(ModelError, match=words):
        ClaudeCode(str(prog)).answer("q", [Passage("s", PUBLIC, "a", "h", "t")])


def test_a_daily_job_runs_once_and_late_after_a_power_cut(brain):
    clock = {}
    brain.now = lambda: clock["t"]
    at = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=ZoneInfo("Asia/Kolkata"))
    clock["t"] = at(24, 7, 59)
    assert not brain.due("job", "08:00", 4)
    clock["t"] = at(24, 9, 30)
    assert brain.due("job", "08:00", 4) and not brain.due("job", "08:00", 4)
    clock["t"] = at(25, 13)
    assert not brain.due("job", "08:00", 4)


def test_settings(tmp_path):
    src = tmp_path / "s.yaml"
    src.write_text("sources: []")
    env = {"LUWAK_SOURCES": str(src), "LUWAK_API_KEY": KEY, "LUWAK_OWNERS": OWNER.upper()}
    assert from_env(env).owners == (OWNER,)
    for bad in ({"LUWAK_API_KEY": "short"}, {"LUWAK_OWNERS": ""}, {"LUWAK_INDEX_AT": "3.30"}):
        with pytest.raises(ValueError):
            from_env(env | bad)


def test_the_clock_stops(brain):
    stop = threading.Event()
    stop.set()
    brain.run_clock(stop)


def test_one_odd_source_stops_neither_the_others_nor_the_clock(brain, monkeypatch, caplog):
    whole = notes.read_source

    def odd(src, folder):
        if src.tier == PRIVATE:
            raise RuntimeError(f"near {CANARY}")
        return whole(src, folder)
    monkeypatch.setattr(notes, "read_source", odd)
    got = brain.reindex()
    assert sorted(v for k, v in got.items() if not k.startswith("meaning")) == ["failed: kept the last good copy", "ok"]
    assert "RuntimeError at" in caplog.text and CANARY not in caplog.text
