"""Money lines from tabbyTally: one read-only address with its own key. Sums are tabbyTally's; this only words them.

Nothing here is stored, indexed, logged or sent to a model.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import httpx

from .config import Settings
from .mail import clean

CLOSE = 80           # a limit gets a line once this much of it is spent, in percent
MAX_LINES = 6
PERIOD = {"week": "this week", "month": "this month", "year": "this year"}


class MoneyError(Exception):
    pass


@dataclass
class Money:
    lines: list[str]
    due: int                 # still to be paid in the next 7 days, or late


def rupees(paise: int) -> str:
    """Whole rupees with Indian commas: ₹12,34,567."""
    n = (abs(paise) + 50) // 100
    head, tail = str(n)[:-3], str(n)[-3:]
    groups = []
    while head:
        head, last = head[:-2], head[-2:]
        groups.insert(0, last)
    return ("-" if paise < 0 and n else "") + "₹" + ",".join([*groups, tail])


def _whole(value) -> int:
    # A sum that isn't a whole number means that tabbyTally changed. A wrong amount is worse than none.
    if type(value) is not int:
        raise ValueError("not a whole number")
    return value


def _day(d: date) -> str:
    return f"{d.day} {d:%b}"


def _when(d: date, today: date) -> str:
    if d < today:
        return f"late, it was due {_day(d)}"
    return {0: "today", 1: "tomorrow"}.get((d - today).days, f"on {_day(d)}")


def words(got: dict, today: date) -> Money:
    lines = []
    balance = got["balance"]
    if balance["now"] is not None:
        now, lowest, on = _whole(balance["now"]), _whole(balance["lowest"]), date.fromisoformat(balance["lowest_on"])
        line = f"Balance {rupees(now)}"
        if lowest < now:
            line += f", {'down to' if lowest >= 0 else 'and it could fall to'} {rupees(lowest)} {_when(on, today)}"
        lines.append(line)
    spent = got["spent"]
    lines.append(f"Spent {rupees(_whole(spent['yesterday']))} yesterday, {rupees(_whole(spent['week']))} since Monday, "
                 f"{rupees(_whole(spent['month']))} this month")
    due = []
    for item in got["due"]:
        amount = "" if item["paise"] is None else f" {rupees(_whole(item['paise']))}"
        due.append(f"{clean(item['name'], 40)}:{amount} {_when(date.fromisoformat(item['on']), today)}")
    lines += due[:MAX_LINES] + ([f"and {len(due) - MAX_LINES} more due"] if len(due) > MAX_LINES else [])
    for limit in got["limits"]:
        total, used = _whole(limit["paise"]), _whole(limit["spent"])
        if used * 100 >= total * CLOSE:
            over = f", {rupees(used - total)} over" if used > total else ""
            lines.append(f"{clean(limit['name'], 40)} limit: {rupees(used)} of {rupees(total)} {PERIOD[limit['every']]}{over}")
    if n := _whole(got["needs_look"]):
        lines.append(f"{n} bank {'email needs' if n == 1 else 'emails need'} a look in tabbyTally")
    if got["mail_fresh"] is None:
        lines.append("No bank mailbox is connected, so only what was typed in counts")
    elif not got["mail_fresh"]:
        lines.append("Bank emails weren't read lately, so these numbers may be behind")
    return Money(lines, len(due))


def read(s: Settings, today: date, client: httpx.Client | None = None) -> Money:
    try:
        r = (client or httpx.Client(timeout=15)).get(f"{s.tally_url}/api/briefing", headers={"Authorization": f"Bearer {s.tally_key}"})
        r.raise_for_status()
        return words(r.json(), today)
    except httpx.HTTPStatusError as exc:
        raise MoneyError(f"tabbyTally answered {exc.response.status_code}") from None
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, ValueError, TypeError, AttributeError) as exc:
        # The kind of failure only: an answer that can't be read may hold amounts.
        raise MoneyError(type(exc).__name__) from None
