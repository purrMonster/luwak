"""Money from tabbyTally, for the briefing and for questions in the chat: one read-only address with its own key.
Sums are tabbyTally's; this only words them.

Nothing here is stored, indexed, logged or sent to a model.
"""
from __future__ import annotations

import re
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


def _balance(got: dict, today: date) -> list[str]:
    balance = got["balance"]
    if balance["now"] is None:
        return []
    now, lowest, on = _whole(balance["now"]), _whole(balance["lowest"]), date.fromisoformat(balance["lowest_on"])
    line = f"Balance {rupees(now)}"
    if lowest < now:
        line += f", {'down to' if lowest >= 0 else 'and it could fall to'} {rupees(lowest)} {_when(on, today)}"
    return [line]


def _spent(got: dict) -> str:
    spent = got["spent"]
    return (f"Spent {rupees(_whole(spent['yesterday']))} yesterday, {rupees(_whole(spent['week']))} since Monday, "
            f"{rupees(_whole(spent['month']))} this month")


def _due(got: dict, today: date) -> list[str]:
    out = []
    for item in got["due"]:
        amount = "" if item["paise"] is None else f" {rupees(_whole(item['paise']))}"
        out.append(f"{clean(item['name'], 40)}:{amount} {_when(date.fromisoformat(item['on']), today)}")
    return out


def _limits(got: dict, close: int) -> list[str]:
    out = []
    for limit in got["limits"]:
        total, used = _whole(limit["paise"]), _whole(limit["spent"])
        if used * 100 >= total * close:
            over = f", {rupees(used - total)} over" if used > total else ""
            out.append(f"{clean(limit['name'], 40)} limit: {rupees(used)} of {rupees(total)} {PERIOD[limit['every']]}{over}")
    return out


def _doubts(got: dict) -> list[str]:
    """Why the sums may be incomplete."""
    out = []
    if n := _whole(got["needs_look"]):
        out.append(f"{n} bank {'email needs' if n == 1 else 'emails need'} a look in tabbyTally")
    if got["mail_fresh"] is None:
        out.append("No bank mailbox is connected, so only what was typed in counts")
    elif not got["mail_fresh"]:
        out.append("Bank emails weren't read lately, so these numbers may be behind")
    return out


def words(got: dict, today: date) -> Money:
    due = _due(got, today)
    more = [f"and {len(due) - MAX_LINES} more due"] if len(due) > MAX_LINES else []
    return Money([*_balance(got, today), _spent(got), *due[:MAX_LINES], *more, *_limits(got, CLOSE), *_doubts(got)], len(due))


# ---- questions in the chat ----
_LEAD = re.compile(r"^(?:(?:please|hey|hi|ok|okay|so|and|also|luwak|can you|could you|do you know|tell me|show me|show|give me) )+")
_PERIODS = {"yesterday": r"yesterday", "week": r"(?:so far )?(?:this|the current) week(?: so far)?|since monday|(?:the )?week so far",
            "month": r"(?:so far )?(?:this|the current) month(?: so far)?|(?:the )?month so far"}
_ACCOUNT = r"(?:(?:bank|account|current|savings|total|credit|card|hdfc|icici|axis) )"
_BILL = r"(?:bills?|payments?|rent|emis?|loan|premium|insurance|subscriptions?|fees?|dues)"
# "How much time did I spend on…" and "what should I spend my evening on" are about something else.
_NOT_MONEY = re.compile(r"\b(?:how (?:much |many )?(?:time|hours|days|minutes|long|effort)|spen[dt](?:ing)? (?:\w+ )?(?:time|hours|days)|should)\b")
_SPEND = re.compile(r"^(?:how much|what|where|did|have)\b.*\b(?:i|we|i've|we've) (?:\w+ ){0,2}?(?:spend|spent|spending)\b|"
                    r"^(?:(?:how much|what)(?:'s| is| are| was| were) )?(?:my |our )(?:total |overall )?(?:spending|expenses|expenditure)\b|"
                    r"^(?:total )?(?:spending|spent|expenses)(?: (?:yesterday|today|so far|(?:this|last) (?:week|month|year)))?$|"
                    r"^how much (?:money )?(?:did|have|do) (?:i|we) (?:earn|earned|save|saved)\b")
_BALANCE = re.compile(rf"^(?:what(?:'s| is|s)?|how much(?: is)?|check)?\s*(?:my|the|our)?\s*{_ACCOUNT}{{0,2}}balance\b(?! (?:sheet|bike|board))|"
                      r"^how much (?:money )?(?:do|have) (?:i|we) (?:have|got)(?: left)?(?: in (?:my|the) (?:\w+ )?(?:bank|accounts?))?(?: right)?(?: now)?$|"
                      r"^how much (?:money )?is (?:left )?in my (?:\w+ )?(?:bank|accounts?)\b")
_LIMIT = re.compile(r"^(?:what|how|am|are|did|have|is|my|our|check)\b.*\b(?:my|our|i|we)\b.*\b(?:limits?|budgets?)\b|^(?:my |our |spending )(?:\w+ )?(?:limits?|budgets?)$|"
                    r"^how much (?:money |more )?(?:can|could) (?:i|we) (?:still )?spend\b")
_OWED = re.compile(rf"^(?:(?:what|which)(?:'s| is| are|s)? |(?:do i have |are there |is there )?(?:any |my |the )?)(?:\w+ )?{_BILL}\b.*\b(?:due|coming(?: up)?|late|overdue|to pay|upcoming)\b|"
                   rf"^(?:when|how much) (?:is|are) (?:my |the )?(?:\w+ )?{_BILL}(?: due)?$|^(?:(?:my|any|upcoming|late|overdue) )+(?:bills|payments|dues)$|"
                   r"^what(?:'s| is|s) due(?: (?:this week|soon|next|now|in the next (?:7|seven) days))?$|"
                   r"^(?:what|how much) (?:do|must) (?:i|we) (?:owe|have to pay|need to pay)(?: (?:this week|soon|next|now))?$")
_FRAME = set("how much money did do i we i've we've have has spend spent spending my our the a total overall so far in all what whats what's is was are were "
             "been already until till up to now right of altogether expenses expenditure amount current currently and you it on for".split())
_MONTHS = "january february march april may june july august september october november december".split()


def _plain(text: str) -> str:
    text = re.sub(r"[^\w\s'₹]", " ", text.lower().replace("’", "'"))
    return _LEAD.sub("", re.sub(r"\s+", " ", text).strip()).removesuffix(" please")


def topic(text: str, before: str = "") -> str | None:
    """What a question about money asks for: spent, balance, due or limits. `before` is the message before it, for "and yesterday?"."""
    text = _plain(text)
    if _NOT_MONEY.search(text):
        return None
    for name, pattern in (("limits", _LIMIT), ("spent", _SPEND), ("balance", _BALANCE), ("due", _OWED)):
        if pattern.search(text):
            return name
    if before and re.fullmatch(rf"(?:(?:what|how) about )?(?:{'|'.join(_PERIODS.values())}|today|last (?:week|month|year)|this year)", text):
        return "spent" if topic(before) == "spent" else None
    return None


def _rest(text: str, *more: str) -> list[str]:
    """The words that the question's own form doesn't explain: a shop, a category, another month."""
    return [w for w in text.split() if w not in _FRAME and w not in more]


def _named(items: list[dict], wanted: list[str]) -> list[dict]:
    return [x for x in items if any(len(w) > 2 and re.search(rf"\b{re.escape(w.removesuffix('s'))}", x["name"].lower()) for w in wanted)]


def answer(got: dict, asked: str, about: str, today: date) -> tuple[str, bool]:
    """The answer, and whether tabbyTally's numbers cover what was asked. If they don't, the answer says so first."""
    text = _plain(asked)
    if about == "spent":
        lines, covered = _answer_spent(got, text, today)
    elif about == "balance":
        rest = _rest(text, "check", "left", "bank", "account", "accounts", "balance", "got")
        lines, covered = _balance(got, today), not rest
        if not lines:
            lines = ["tabbyTally doesn't know your balance yet. Type it in there, under Ahead"]
        elif rest:
            lines = ["tabbyTally gives me one balance, as it is now, not one for each account or for another day", *lines]
    elif about == "due":
        wanted = [w for w in _rest(text, "any", "there", "which", "when", "due", "coming", "late", "overdue", "upcoming", "soon", "next", "this", "week", "7",
                                   "seven", "days", "must", "owe", "pay", "need", "bill", "bills", "payment", "payments", "dues", "what")]
        found = _named(got["due"], wanted) if wanted else got["due"]
        lines, covered = _due({"due": found}, today), bool(found or not wanted)
        if not covered:
            lines = ["I found nothing by that name. I only see what is late or due in the next 7 days", *_due(got, today)]
        elif not lines:
            lines = ["tabbyTally has nothing late, and nothing due in the next 7 days"]
        if "due" in text and not re.search(_BILL, text):
            lines.append("These are payments and dates from tabbyTally. For your tasks, say \"briefing\"")
    else:
        wanted = _rest(text, "limit", "limits", "budget", "budgets", "left", "over", "under", "still", "can", "could", "more", "am", "check", "close", "within",
                       "this", "week", "month", "year", "went", "gone")
        found = _named(got["limits"], wanted) if wanted else got["limits"]
        lines, covered = _limits({"limits": found}, 0), bool(found or not wanted)
        if not got["limits"]:
            lines, covered = ["There are no limits in tabbyTally"], True
        elif not covered:
            lines = ["I found no limit by that name. These are all of them", *_limits(got, 0)]
    # An amount that may be too low must say so. What is planned or typed in doesn't depend on the mail.
    lines += _doubts(got) if about != "due" else []
    return "\n".join(f"- {x}" for x in lines) if len(lines) > 1 else lines[0] + ".", covered


def _answer_spent(got: dict, text: str, today: date) -> tuple[list[str], bool]:
    asked = [name for name, pattern in _PERIODS.items() if re.search(rf"\b(?:{pattern})\b", text)]
    left = re.sub(rf"\b(?:{'|'.join(_PERIODS.values())})\b", " ", text)
    month = _MONTHS[today.month - 1]
    if not asked and re.search(rf"\bin {month}$", left):          # "in December", asked in December
        asked, left = ["month"], left.removesuffix(month)
    rest = _rest(left, "about")
    if not rest:
        said = {"yesterday": "yesterday", "week": "this week, since Monday", "month": f"this month, since 1 {today:%b}"}
        return ([f"You spent {rupees(_whole(got['spent'][name]))} {said[name]}" for name in asked] or [_spent(got)]), True
    lines = ["I can't answer that one. tabbyTally gives me the total spent yesterday, this week and this month, and nothing by "
             "category, shop or other dates. Its own page has those", _spent(got)]
    return lines + _limits({"limits": _named(got["limits"], rest)}, 0), False


def fetch(s: Settings, client: httpx.Client | None = None) -> dict:
    r = (client or httpx.Client(timeout=15)).get(f"{s.tally_url}/api/briefing", headers={"Authorization": f"Bearer {s.tally_key}"})
    r.raise_for_status()
    return r.json()


def _guarded(work):
    try:
        return work()
    except httpx.HTTPStatusError as exc:
        raise MoneyError(f"tabbyTally answered {exc.response.status_code}") from None
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, ValueError, TypeError, AttributeError) as exc:
        # The kind of failure only: an answer that can't be read may hold amounts.
        raise MoneyError(type(exc).__name__) from None


def read(s: Settings, today: date, client: httpx.Client | None = None) -> Money:
    return _guarded(lambda: words(fetch(s, client), today))


def ask(s: Settings, asked: str, about: str, today: date, client: httpx.Client | None = None) -> tuple[str, bool]:
    return _guarded(lambda: answer(fetch(s, client), asked, about, today))
