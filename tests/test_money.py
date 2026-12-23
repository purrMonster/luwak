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
