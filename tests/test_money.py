"""Money lines: tabbyTally's own sums, said plainly, and never near a log, a model or the speaker."""
import copy
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from luwak import briefing, money
from luwak.brain import Brain
from luwak.config import PUBLIC, Settings
from conftest import fake_embed

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
S = Settings(tz="Asia/Kolkata", tally_url="https://t.test", tally_key="tally-secret")
GOT = {"as_of": "2026-12-24", "mail_fresh": True,
       "balance": {"now": 12345678, "lowest": 820049, "lowest_on": "2027-01-05"},
       "spent": {"yesterday": 123450, "week": 500000, "month": 4500000},
       "due": [{"name": "Rent", "paise": 2500000, "on": "2026-12-22"}, {"name": "Card *bill*", "paise": 600000, "on": "2026-12-25"},
               {"name": "Renew the lease", "paise": None, "on": "2026-12-30"}],
       "limits": [{"name": "Food", "paise": 1000000, "spent": 810000, "every": "month"}, {"name": "Fun", "paise": 300000, "spent": 100000, "every": "week"},
                  {"name": "Trips", "paise": 5000000, "spent": 5100000, "every": "year"}],
       "needs_look": 1}


def tally(answer=GOT, status=200, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=answer)
    return httpx.Client(transport=httpx.MockTransport(handle))


def but(**changes):
    return copy.deepcopy(GOT) | changes


def test_indian_commas():
    assert [money.rupees(p) for p in (0, 49, 99950, 12345678, 123456789012, -50000, -20)] == [
        "₹0", "₹0", "₹1,000", "₹1,23,457", "₹1,23,45,67,890", "-₹500", "₹0"]


def test_the_lines_and_the_request():
    seen = []
    b = briefing.build(S, None, [], NOW, tally(seen=seen))
    assert b.money.lines == [
        "Balance ₹1,23,457, down to ₹8,200 on 5 Jan",
        "Spent ₹1,235 yesterday, ₹5,000 since Monday, ₹45,000 this month",
        "Rent: ₹25,000 late, it was due 22 Dec", "Card bill: ₹6,000 tomorrow", "Renew the lease: on 30 Dec",
        "Food limit: ₹8,100 of ₹10,000 this month", "Trips limit: ₹51,000 of ₹50,000 this year, ₹1,000 over",
        "1 bank email needs a look in tabbyTally"]
    assert "**Money**\n- Balance" in b.text()
    assert [(r.method, str(r.url), r.headers["authorization"]) for r in seen] == [("GET", "https://t.test/api/briefing", "Bearer tally-secret")]


def test_what_is_not_known_is_said_and_never_shown_as_zero():
    lines = money.words(but(balance={"now": None, "lowest": None, "lowest_on": None}, mail_fresh=None, due=[], limits=[], needs_look=0), NOW.date()).lines
    assert not any("Balance" in x for x in lines) and "No bank mailbox is connected" in lines[-1]
    assert "may be behind" in money.words(but(mail_fresh=False), NOW.date()).lines[-1]


def test_a_balance_that_goes_below_zero_and_one_that_only_grows():
    low = money.words(but(balance={"now": 100000, "lowest": -50000, "lowest_on": "2026-12-24"}), NOW.date()).lines[0]
    assert low == "Balance ₹1,000, and it could fall to -₹500 today"
    assert money.words(but(balance={"now": 100000, "lowest": 100000, "lowest_on": "2026-12-24"}), NOW.date()).lines[0] == "Balance ₹1,000"


def test_a_long_list_is_cut_and_counted():
    got = money.words(but(due=[{"name": f"Bill {i}", "paise": 100, "on": "2026-12-26"} for i in range(9)]), NOW.date())
    assert got.due == 9 and "and 3 more due" in got.lines and not any("Bill 6" in x for x in got.lines)


def test_spoken_has_no_amount_and_no_name():
    said = briefing.build(S, None, [], NOW, tally()).spoken()
    assert "3 payments or dates are coming up in tabbyTally." in said
    assert not any(x in said for x in ("₹", "Rent", "Food", "Balance"))


@pytest.mark.parametrize("answer,status", [
    (GOT, 401), (GOT, 500), ({}, 200), ([], 200), (but(due=None), 200), (but(spent={"yesterday": "12", "week": 0, "month": 0}), 200),
    (but(spent={"yesterday": 0.5, "week": 0, "month": 0}), 200), (but(limits=[{"name": "x", "paise": 100, "spent": 100, "every": "day"}]), 200),
    (but(balance={"now": 5, "lowest": None, "lowest_on": None}), 200)])
def test_a_failure_is_said_and_shows_no_number(answer, status, caplog):
    with caplog.at_level(logging.DEBUG, "luwak"):
        b = briefing.build(S, None, [], NOW, tally(answer, status))
    assert b.money is None and "couldn't check your money" in b.text() and "₹" not in b.text()
    assert "Rent" not in caplog.text and "tally-secret" not in caplog.text


def test_no_settings_means_not_connected():
    assert "your money" in briefing.build(Settings(), None, [], NOW).missing


def test_money_never_reaches_a_model(settings, monkeypatch, claude_saw):
    settings.tally_url, settings.tally_key = "https://t.test", "tally-secret"
    monkeypatch.setattr(briefing, "read_money", lambda s, today, client: money.words(GOT, date(2026, 12, 24)))
    assert "₹1,23,457" in Brain(settings, embed=fake_embed).reply("briefing", PUBLIC) and claude_saw() == []


# ---- questions in the chat ----
@pytest.mark.parametrize("text,about", [
    ("how much did i spend this month?", "spent"), ("How much have I spent so far this month", "spent"), ("what did I spend yesterday?", "spent"),
    ("how much did we spend this week", "spent"), ("what's my spending this month?", "spent"), ("my expenses this week", "spent"),
    ("how much did I spend on food last month?", "spent"), ("where did I spend the most?", "spent"), ("can you tell me how much I spent yesterday", "spent"),
    ("how much did I save this month?", "spent"), ("spending this month", "spent"), ("how much did I spend in the last 3 days?", "spent"),
    ("what's my balance?", "balance"), ("what is my bank balance", "balance"), ("balance", "balance"), ("how much money do I have?", "balance"),
    ("how much is in my account", "balance"), ("how much do I have left?", "balance"),
    ("what's due this week?", "due"), ("which bills are due?", "due"), ("any bills coming up?", "due"), ("when is my rent due?", "due"),
    ("what do I owe?", "due"), ("upcoming payments", "due"), ("do I have any payments due?", "due"),
    ("what are my limits?", "limits"), ("am I over my food budget?", "limits"), ("how much is left of my food limit?", "limits"),
    ("how much can I still spend?", "limits"), ("spending limits", "limits")])
def test_money_questions_are_known(text, about):
    assert money.topic(text) == about


@pytest.mark.parametrize("text", [
    "how much time did I spend on luwak?", "how much RAM does grinder have?", "how much does the UPS cost?", "what is the memory limit of luwak?",
    "how do I restart Traefik?", "what should I spend my evening on?", "when is luwak v0 due?", "what's due today?", "I spent 500 on food",
    "how do I balance the load between nodes?", "what does the budget section of PROJECT.md say?", "which limits does the fleet use?", "turn on the lights",
    "how long did we spend on the restore?", "what is a double-entry ledger?", "how does tabbyTally count spending?", "and yesterday?", "brief me",
    "what is the rate limit of the API?", "how many days did I spend on voice?"])
def test_other_questions_are_left_alone(text):
    assert money.topic(text) is None


def said(text, got=GOT, about=None, today=NOW.date()):
    return money.answer(got, text, about or money.topic(text), today)


def test_spending_for_each_period():
    but_clean = but(needs_look=0)
    assert said("how much did i spend this month?", but_clean) == ("You spent ₹45,000 this month, since 1 Dec.", True)
    assert said("What did I spend yesterday?", but_clean) == ("You spent ₹1,235 yesterday.", True)
    assert said("so far this week how much have I spent", but_clean, "spent") == ("You spent ₹5,000 this week, since Monday.", True)
    assert said("how much did I spend in December?", but_clean) == ("You spent ₹45,000 this month, since 1 Dec.", True)
    assert said("how much have I spent?", but_clean) == ("Spent ₹1,235 yesterday, ₹5,000 since Monday, ₹45,000 this month.", True)
    both, ok = said("how much did I spend yesterday and this month?", but_clean)
    assert ok and "₹1,235 yesterday" in both and "₹45,000 this month" in both


def test_doubts_come_with_the_number():
    assert "1 bank email needs a look" in said("how much did i spend this month?")[0]
    assert "may be behind" in said("what's my balance?", but(mail_fresh=False))[0]


@pytest.mark.parametrize("text", [
    "how much did I spend last month?", "how much did I spend today?", "how much did I spend on food this month?", "what did I spend at Amazon?",
    "how much did I spend in November?", "how much did I spend this year?", "how much did I save this month?", "how much did I spend in the last 3 days?",
    "how much do I spend per month?", "where did I spend the most this month?", "how much did I spend since 5 December?", "how much more did I spend this month than last month?"])
def test_what_the_numbers_do_not_hold_is_said_first(text):
    answer, covered = said(text)
    assert not covered and answer.startswith("- I can't answer that one.") and "You spent" not in answer


def test_a_limit_with_that_name_helps():
    assert "Food limit: ₹8,100 of ₹10,000 this month" in said("how much did I spend on food this month?")[0]


def test_balance_due_and_limits():
    clean = but(needs_look=0)
    assert said("what's my balance?", clean) == ("Balance ₹1,23,457, down to ₹8,200 on 5 Jan.", True)
    assert said("what's my HDFC balance?", clean)[0].startswith("- tabbyTally gives me one balance")
    assert "doesn't know your balance" in said("balance", but(balance={"now": None, "lowest": None, "lowest_on": None}))[0]
    assert said("when is my rent due?", clean) == ("Rent: ₹25,000 late, it was due 22 Dec.", True)
    everything, ok = said("what's due this week?", clean)
    assert ok and all(x in everything for x in ("Rent", "Card bill", "Renew the lease", "For your tasks"))
    assert said("is there any insurance due?", clean)[1] is False
    assert "nothing late" in said("which bills are due?", but(due=[]))[0]
    limits, ok = said("what are my limits?", clean)
    assert ok and "Fun limit: ₹1,000 of ₹3,000 this week" in limits and "Trips" in limits
    assert said("am I over my food budget?", clean) == ("Food limit: ₹8,100 of ₹10,000 this month.", True)
    assert said("what is my travel budget?", clean)[1] is False
    assert "no limits" in said("what are my limits?", but(limits=[]))[0]


@pytest.fixture
def chat(settings, monkeypatch):
    settings.tally_url, settings.tally_key = "https://t.test", "tally-secret"
    monkeypatch.setattr(money, "fetch", lambda s, client=None: GOT)
    return Brain(settings, embed=fake_embed)


def test_the_chat_answers_without_a_model_and_follows_up(chat, claude_saw):
    first = chat.reply("how much did i spend this month?", PUBLIC)
    assert "₹45,000 this month" in first
    before = [("how much did i spend this month?", first)]
    assert "₹1,235 yesterday" in chat.reply("and yesterday?", PUBLIC, before)
    assert "can't answer that one" in chat.reply("what about last month?", PUBLIC, before)
    assert claude_saw() == []


def test_no_amount_and_no_question_reaches_the_failure_log_in_the_open(chat):
    answer = chat.reply("how much did I spend on medicine?", PUBLIC)
    chat.reply("that's wrong", PUBLIC, [("how much did I spend on medicine?", answer)])
    report, file = chat.reply("failures", PUBLIC), (chat.s.data / "failures.jsonl").read_text()
    assert "Money questions without an answer" in report and "medicine" not in report
    assert "₹" not in file and "45,000" not in file


def test_a_failure_and_a_missing_key_are_said(chat, monkeypatch, caplog):
    def broken(s, client=None):
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401))).get("https://t.test").raise_for_status()
    monkeypatch.setattr(money, "fetch", broken)
    assert chat.reply("what's my balance?", PUBLIC) == "I couldn't get your numbers from tabbyTally (tabbyTally answered 401)."
    chat.s.tally_key = ""
    assert "isn't connected" in chat.reply("what's my balance?", PUBLIC)
