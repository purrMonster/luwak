"""What matters today. Plain code and no model: dates and counts must be right, and nothing here goes to an AI."""
from __future__ import annotations

import logging
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml

from .config import Settings
from .house import House, HouseError
from .mail import DAYS, Mail, MailError
from .mail import read as read_mail
from .money import Money, MoneyError
from .money import read as read_money

log = logging.getLogger("luwak")
QUIET_DAYS = 7       # an active project with nothing new for longer than this gets a line
MAX_LIST = 6


@dataclass
class Briefing:
    day: date
    overdue: list[str] | None = None      # None: couldn't ask, or not set up. []: asked, and there are none.
    today: list[str] | None = None
    mail: Mail | None = None
    money: Money | None = None
    weather: str = ""
    dead_lights: list[str] = field(default_factory=list)
    quiet: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)      # asked, and it failed
    missing: list[str] = field(default_factory=list)       # never set up

    def text(self) -> str:
        out = [f"**{self.day:%A} {self.day.day} {self.day:%B}**" + (f" · {self.weather}" if self.weather else "")]
        for label, items in (("Overdue", self.overdue), ("Due today", self.today)):
            if items:
                more = f"\n- and {len(items) - MAX_LIST} more" if len(items) > MAX_LIST else ""
                out.append(f"**{label}**\n" + "\n".join(f"- {t}" for t in items[:MAX_LIST]) + more)
        if self.overdue == [] and self.today == []:
            out.append("No tasks are due.")
        if self.mail:
            unread = f"{self.mail.unread or 'No'} unread in the last {DAYS} days"
            more = f"\n- and {len(self.mail.picks) - MAX_LIST} more" if len(self.mail.picks) > MAX_LIST else ""
            out.append(f"**Email** · {unread}" + "".join(f"\n- {p}" for p in self.mail.picks[:MAX_LIST]) + more)
        if self.money:
            out.append("**Money**\n" + "\n".join(f"- {t}" for t in self.money.lines))
        if self.dead_lights:
            out.append(f"**Lights that don't respond:** {', '.join(self.dead_lights)}")
        if self.quiet:
            out.append("**Active projects gone quiet**\n" + "\n".join(f"- {t}" for t in self.quiet[:3]))
        if self.problems:
            out.append(f"I couldn't check {' or '.join(self.problems)}.")
        if self.missing:
            out.append(f"Not connected yet: {', '.join(self.missing)}.")
        return "\n\n".join(out)

    def spoken(self) -> str:
        """For a speaker in a shared room: counts, never a title, a subject, a name or an amount."""
        def n(k, one, many):
            return f"{k} {one if k == 1 else many}"
        out = [f"It's {self.day:%A}." + (f" {self.weather}." if self.weather else "")]
        if self.overdue is not None and self.today is not None:
            if not self.overdue and not self.today:
                out.append("No tasks are due.")
            else:
                out.append(f"{n(len(self.today), 'task is', 'tasks are')} due today"
                           + (f", and {n(len(self.overdue), 'is', 'are')} overdue." if self.overdue else "."))
        if self.mail:
            out.append(f"{n(len(self.mail.picks), 'email needs', 'emails need')} a look." if self.mail.picks
                       else "No email needs a look.")
        if self.money and self.money.due:
            out.append(f"{n(self.money.due, 'payment or date is', 'payments or dates are')} coming up in tabbyTally.")
        if self.dead_lights:
            out.append(f"{n(len(self.dead_lights), 'light does not', 'lights do not')} respond.")
        if self.problems:
            out.append(f"I couldn't check {' or '.join(self.problems)}.")
        return " ".join(out)


def tasks(s: Settings, now: datetime, client: httpx.Client) -> tuple[list[str], list[str]]:
    items, page = [], 1
    while True:
        r = client.get(f"{s.vikunja_url}/api/v2/tasks", headers={"Authorization": f"Bearer {s.vikunja_token}"},
                       params={"filter": "done = false", "page": page, "per_page": 50})
        r.raise_for_status()
        body = r.json()
        items += body["items"] or []
        if page >= (body.get("total_pages") or 1):
            break
        page += 1
        if page > 40:        # a wrong count is worse than none
            raise ValueError("too many tasks")
    late, today = [], []
    for t in items:
        raw = t.get("due_date") or ""
        if t.get("done") or not raw or raw.startswith("0001-"):      # year 1 is how Vikunja writes "no date"
            continue
        due = datetime.fromisoformat(raw).astimezone(now.tzinfo)
        if due.date() < now.date():
            late.append((due, t["title"]))
        elif due.date() == now.date():
            today.append((due, t["title"]))
    return ([f"{t} (since {d.day} {d:%b})" for d, t in sorted(late)],
            [t if (d.hour, d.minute) in ((0, 0), (23, 59)) else f"{d:%H:%M} {t}" for d, t in sorted(today)])


def _last_commit(root: Path) -> date | None:
    if not (root / ".git").exists():
        return None
    try:
        p = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cs"], capture_output=True, text=True, timeout=10)
        return date.fromisoformat(p.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def quiet_projects(roots: list[Path], today: date) -> list[str]:
    """Projects whose PROJECT.md says active, with neither a dated note nor a commit for a week."""
    out = []
    for root in roots:
        try:
            meta = yaml.safe_load((root / "PROJECT.md").read_text(encoding="utf-8").split("---", 2)[1])
            if meta["status"] != "active":
                continue
            last = max(filter(None, (date.fromisoformat(str(meta["last_activity"])[:10]), _last_commit(root))))
            if (today - last).days > QUIET_DAYS:
                out.append((last, f"{meta['project']}, since {last.day} {last:%b}"))
        except (OSError, IndexError, KeyError, ValueError, TypeError, yaml.YAMLError):
            continue             # no card, or not one in this format
    return [t for _, t in sorted(out)]


def _ask(jobs: dict, seconds: float) -> dict:
    """Ask every service at once, and stop waiting after `seconds`: a dead one must not hold up the rest."""
    pool = ThreadPoolExecutor(max_workers=len(jobs) or 1, thread_name_prefix="briefing")
    try:
        running = {name: pool.submit(job) for name, job in jobs.items()}
        wait(running.values(), timeout=seconds)
        out = {}
        for name, f in running.items():
            if not f.done():
                log.warning("briefing: %s took more than %s seconds", name, seconds)
                out[name] = None
                continue
            try:
                out[name] = f.result()
            except (MailError, MoneyError, HouseError) as exc:
                log.warning("briefing: %s failed (%s)", name, exc)
                out[name] = None
            except Exception as exc:         # whatever went wrong in one service, the others still count
                log.warning("briefing: %s failed (%s)", name, type(exc).__name__)    # the type only: no titles in the log
                out[name] = None
        return out
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def build(s: Settings, house: House | None, roots: list[Path], now: datetime | None = None,
          client: httpx.Client | None = None, seconds: float = 60) -> Briefing:
    now = now or datetime.now(ZoneInfo(s.tz))
    b = Briefing(now.date(), quiet=quiet_projects(roots, now.date()))
    parts = {
        "your tasks": (s.vikunja_url and s.vikunja_token, lambda: tasks(s, now, client or httpx.Client(timeout=15))),
        "your email": (s.mail_host and s.mail_user and s.mail_password, lambda: read_mail(s, now)),
        "your money": (s.tally_url and s.tally_key, lambda: read_money(s, now.date(), client)),
        "the house": (house, lambda: house.overview()),
    }
    b.missing = [name for name, (ready, _) in parts.items() if not ready]
    got = _ask({name: job for name, (ready, job) in parts.items() if ready}, seconds)
    b.problems = [name for name, answer in got.items() if answer is None]
    b.overdue, b.today = got.get("your tasks") or (None, None)
    b.mail, b.money = got.get("your email"), got.get("your money")
    b.weather, b.dead_lights = got.get("the house") or ("", [])
    return b


def fit(text: str, size: int = 3900) -> bytes:
    """ntfy turns a message above 4,096 bytes into a file, or refuses it."""
    raw = text.encode()
    return raw if len(raw) <= size else raw[:size].decode(errors="ignore").rsplit("\n", 1)[0].encode() + "\n…".encode()


def push(s: Settings, b: Briefing, client: httpx.Client | None = None) -> bool:
    headers = {"Title": "luwak: your day", "Markdown": "yes", "Tags": "coffee", "Authorization": f"Bearer {s.ntfy_token}"}
    try:
        r = (client or httpx.Client(timeout=10)).post(f"{s.ntfy_url}/{s.ntfy_topic}", content=fit(b.text()), headers=headers)
        if r.status_code >= 300:
            log.warning("briefing: ntfy answered %s", r.status_code)
        return r.status_code < 300
    except httpx.HTTPError as exc:
        log.warning("briefing: ntfy failed (%s)", type(exc).__name__)
        return False
