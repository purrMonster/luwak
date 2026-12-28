"""Broad questions: "What did I accomplish recently?" shares no word with the notes that answer it."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from conftest import fake_embed

from luwak.brain import Brain
from luwak.config import PRIVATE, PUBLIC, Source
from luwak.models import ClaudeCode, Venice
from luwak.notes import Passage, passages
from luwak.search import Store

SRC = Source("s", PUBLIC, path="/x")
Q = "What did I accomplish recently?"


def test_a_passage_knows_its_day():
    day = lambda rel, text: [p.day for p in passages(SRC, rel, text)]
    assert day("runbook.md", "# R\n\nintro\n\n## 2026-12-24 — released\n\na\n\n### Why\n\nb\n\n## 2026-02-30 — no such day\n\nc") == ["", "2026-12-24", "2026-12-24", ""]
    assert day("2026-12-20-idea.md", "x") == ["2026-12-20"]
    assert day("PROJECT.md", "---\ncreated: 2026-01-01\nlast_activity: 2026-12-21\n---\n# P\n\nx") == ["2026-12-21"] * 2


def test_every_entry_starts_before_any_goes_on_and_files_take_turns(tmp_path):
    st = Store(tmp_path / "a.db", PUBLIC)
    long = [Passage("s", PUBLIC, "runbook.md", f"R > 2026-12-{d} — e{d}{part}", f"{d}{part}", f"2026-12-{d}") for d in (24, 23, 22) for part in ("", " > Why")]
    st.replace("s", [*long, Passage("s", PUBLIC, "card.md", "C", "card", "2026-12-10"), Passage("s", PUBLIC, "old.md", "O", "old", "2026-11-01"),
                     Passage("s", PUBLIC, "undated.md", "U", "undated")])
    got = [p.text for p in st.recent("2026-12-01", "2026-12-28")]
    assert got == ["24", "card", "23", "22", "24 > Why", "23 > Why", "22 > Why"]


def test_an_index_from_before_gets_its_days_without_new_vectors(tmp_path):
    asked = []
    embed = lambda t: asked.extend(t) or fake_embed(t)
    st = Store(tmp_path / "a.db", PUBLIC, embed)
    note = Passage("s", PUBLIC, "a.md", "2026-12-24", "one", "2026-12-24")
    st.replace("s", [note])
    st.fill_vectors()
    st.db.executescript("ALTER TABLE p DROP COLUMN day; ALTER TABLE p DROP COLUMN pos;")
    st.db.close()
    st = Store(tmp_path / "a.db", PUBLIC, embed)
    assert st.recent("2026-12-01", "2026-12-28") == []
    st.replace("s", [note])
    st.fill_vectors()
    assert st.recent("2026-12-01", "2026-12-28") == [note] and len(asked) == 1


@pytest.fixture
def ask(settings, notes_dirs):
    pub, priv = notes_dirs
    (pub / "log.md").write_text("# Log\n\n## 2026-12-24 — assistant 0.3.1\n\nMoney questions work in the chat.\n\n" + "".join(
        f"## 2026-12-{d} — day {d}\n\nDid {d}.\n\n" for d in (23, 22, 21, 20)) + "## 2026-10-02 — old\n\nOld thing.\n")
    (priv / "shelf.md").write_text("---\nupdated: 2026-12-26\n---\n# Shelf\n\nThe shelf is up and holds.\n")
    (priv / "ideas.md").write_text("# Ideas\n\nA weekly digest of finished things.\n")

    def go(plan, question=Q):
        sent = []

        def handle(r):
            if r.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "m", "model_spec": {"privacy": "private"}}]})
            sent.append(json.loads(r.content)["messages"])
            planning = sent[-1][0]["content"].startswith("You prepare the search")
            if planning and plan is None:
                return httpx.Response(500)
            return httpx.Response(200, json={"choices": [{"message": {"content": plan if planning else "You put up the shelf [1]."}}]})
        v = Venice("https://venice.test/api/v1", "k", "m", httpx.Client(transport=httpx.MockTransport(handle)))
        settings.web = "off"
        b = Brain(settings, embed=fake_embed, models={PUBLIC: ClaudeCode(settings.claude_bin), PRIVATE: v})
        b.now = lambda: datetime(2026, 12, 28, 17, tzinfo=ZoneInfo("Asia/Kolkata"))
        b.reindex()
        return b.reply(question, PRIVATE), sent[-1][1]["content"], sent
    return go


def test_recently_reads_what_is_dated_in_those_days(ask):
    got, read, sent = ask("NOTES: finished\nSINCE: 2026-12-14")
    assert "holds" in read and "Money questions work" in read and "Old thing" not in read
    assert "· 2026-12-26\n" in read and "vault/shelf.md" in got
    assert "Today is Monday 28 December 2026" in sent[0][1]["content"] and "shelf" not in json.dumps(sent[0])


def test_other_words_find_what_the_question_does_not_say(ask):
    assert "weekly digest" in ask("NOTES: weekly digest of finished things", "Where do my thoughts go?")[1]


def test_a_quiet_time_falls_back_to_the_last_things_before_it(ask):
    assert "holds" in ask("SINCE: 2026-12-27")[1]


@pytest.mark.parametrize("plan", [None, "Sure! Here you go.", "SINCE: last week\nNOTES: none"])
def test_a_bad_plan_still_leaves_the_plain_search(ask, plan):
    got, read, _ = ask(plan, "When does the backup run?")
    assert "restic" in read and "**Sources**" in got
