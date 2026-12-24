"""Decides what a message is and answers it. Questions reach a model; house and briefing requests never do."""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import briefing, notes
from .config import PRIVATE, PUBLIC, Settings
from .house import HomeAssistant, House, is_house, strip_wake
from .models import ClaudeCode, Model, ModelError, Venice
from .search import Embedder, Store

log = logging.getLogger("luwak")
CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
BRIEFING = re.compile(r"^(?:(?:give me|read(?: me)?|tell me|what(?:'s| is)) )?(?:(?:my|the|a|today's) )?(?:daily |morning )?briefing\W*$|^good morning\W*$|"
                      r"^what(?:'s| is)? (?:matters|due|on) (?:for )?today\W*$|^brief me\W*$", re.I)
NOT_FOUND = "That's not in your notes."


def where(exc: Exception) -> str:
    """What failed and in which line. Not the message: it can quote a note or an email."""
    at = traceback.extract_tb(exc.__traceback__)[-1]
    return f"{type(exc).__name__} at {Path(at.filename).name}:{at.lineno}"


def inert(text: str) -> str:
    """Text that a chat page can show but not act on.

    A note can hold text copied from anywhere, and that text can talk a model into writing an image whose
    address contains other notes. The browser would send it on by loading the image. So in private answers
    pictures become links, HTML stops being HTML, and code blocks lose the language that makes a page run them.
    """
    text = re.sub(r"!+\[", "[", text)
    text = re.sub(r"<(?=[A-Za-z/!?])", "< ", text)
    return re.sub(r"^([ \t\d.)>*+-]*(?:`{3,}|~{3,}))[^`\n]*$", r"\1", text, flags=re.M)


class Brain:
    def __init__(self, s: Settings, models: dict[str, Model] | None = None, embed=None,
                 house: House | None = None):
        self.s = s
        embed = embed or (Embedder(s.embed_url) if s.embed_url else None)
        self.tiers = [PUBLIC] + ([PRIVATE] if s.private_on else [])
        if PRIVATE not in self.tiers:
            self._forget_private()
        self.stores = {t: Store(s.data / f"{t}.db", t, embed) for t in self.tiers}
        self.models = models or {PUBLIC: ClaudeCode(s.claude_bin, s.claude_model),
                                 PRIVATE: Venice(s.venice_url, s.venice_key, s.venice_model)}
        self.house = house or (House(HomeAssistant(s.hass_url, s.hass_token)) if s.hass_url and s.hass_token else None)
        self.status: dict[str, str] = {}
        self.busy = threading.Lock()
        self.memo_lock = threading.Lock()

    def _forget_private(self):
        """Switched off means gone: luwak's own copy of the vault and its index. Both are made again when it's on."""
        for end in ("", "-wal", "-shm"):
            (self.s.data / f"{PRIVATE}.db{end}").unlink(missing_ok=True)
        copy = self.s.data / "sources" / PRIVATE
        if copy.is_dir():
            shutil.rmtree(copy)

    # ---- small persistent facts: last runs and today's use of each model ----
    def _memo(self, change=None) -> dict:
        file = self.s.data / "state.json"
        with self.memo_lock:
            try:
                d = json.loads(file.read_text())
            except (OSError, ValueError):
                d = {}
            if change:
                change(d)
                tmp = file.with_suffix(".tmp")
                tmp.write_text(json.dumps(d))
                tmp.replace(file)
            return d

    def _spend(self, tier: str) -> bool:
        limit = self.s.claude_daily if tier == PUBLIC else self.s.venice_daily
        today, ok = str(self.now().date()), []

        def change(d):
            use = d.setdefault("use", {}).setdefault(tier, {})
            n = use.get(today, 0)
            if n < limit:
                d["use"][tier] = {today: n + 1}
                ok.append(1)
        self._memo(change)
        return bool(ok)

    def now(self) -> datetime:
        return datetime.now(ZoneInfo(self.s.tz))

    # ---- index ----
    def reindex(self) -> dict:
        if not self.busy.acquire(blocking=False):
            return {"busy": True}
        try:
            for tier, store in self.stores.items():
                mine = [x for x in self.s.sources if x.tier == tier]
                store.drop_except({x.name for x in mine})
                for src in mine:
                    try:
                        folder = notes.sync(src, self.s.data / "sources" / tier)
                        items = notes.read_source(src, folder)
                        if not items:            # an empty mount must not wipe a good index
                            raise notes.SyncError(f"{src.name}: no notes found, kept the old index")
                        got = store.replace(src.name, items)
                        self.status[src.name] = "ok"
                        log.info("indexed %s: %s passages %s", src.name, len(items), got)
                    except (notes.SyncError, OSError) as exc:
                        self.status[src.name] = "failed: kept the last good copy"
                        log.warning("source %s: %s", src.name, exc)
                    except Exception as exc:         # one odd note must not stop the other sources or the clock
                        self.status[src.name] = "failed: kept the last good copy"
                        log.warning("source %s: %s", src.name, where(exc))
                problem = store.fill_vectors()
                self.status[f"meaning ({tier})"] = problem or ("ok" if store.embed else "off")
            self._memo(lambda d: d.update(indexed=self.now().isoformat()))
            return dict(self.status)
        finally:
            self.busy.release()

    # ---- messages ----
    def reply(self, text: str, tier: str) -> str:
        text = strip_wake(text)
        if not text:
            return "Yes?"
        if is_house(text):
            return self.house.handle(text) if self.house else "House control isn't connected yet, so nothing was changed."
        if BRIEFING.match(text):
            return self.briefing().text()
        return self.ask(text, tier)

    def ask(self, question: str, tier: str) -> str:
        answer = self._ask(question, tier)
        return inert(answer) if tier == PRIVATE else answer

    def _ask(self, question: str, tier: str) -> str:
        if tier not in self.stores:
            return "The private half is switched off."
        question = question[:2000]
        hits = self.stores[tier].search(question)
        if tier == PRIVATE:      # the private side may also read the public notes; never the other way round
            hits = sorted(hits + self.stores[PUBLIC].search(question), key=lambda h: -h.score)[:10]
        if not hits:
            return NOT_FOUND
        if not self._spend(tier):
            return "I've reached today's limit for this model. It resets at midnight."
        found = [h.passage for h in hits]
        try:
            raw = self.models[tier].answer(question, found)
        except ModelError as exc:
            return f"I found notes but couldn't answer: {exc}.\n\nClosest notes:\n{self._list(found[:3])}"
        used = list(dict.fromkeys(int(n) for m in CITE.findall(raw) for n in re.split(r"\s*,\s*", m)
                                  if 1 <= int(n) <= len(found)))
        if "NOT_IN_NOTES" in raw or not used:
            # An answer without a source is treated as a guess, however good it sounds.
            return f"{NOT_FOUND}\n\nClosest notes:\n{self._list(found[:3])}"
        order = {n: i for i, n in enumerate(used, 1)}
        body = CITE.sub(lambda m: "".join(f"[{order[int(n)]}]" for n in re.split(r"\s*,\s*", m[1]) if int(n) in order), raw)
        return f"{body}\n\n**Sources**\n" + "\n".join(
            f"[{i}] `{found[n - 1].source}/{found[n - 1].path}` · {found[n - 1].heading}  " for n, i in order.items())

    @staticmethod
    def _list(items) -> str:
        return "\n".join(dict.fromkeys(f"- `{p.source}/{p.path}` · {p.heading}" for p in items))

    def briefing(self, seconds: float = 60) -> briefing.Briefing:
        # Project cards are read from public sources only, so a push to the phone holds nothing from the vault.
        roots = [Path(x.path) if x.path else self.s.data / "sources" / PUBLIC / x.name
                 for x in self.s.sources if x.tier == PUBLIC]
        return briefing.build(self.s, self.house, roots, self.now(), seconds=seconds)

    # ---- clock ----
    def due(self, job: str, at: str, grace_h: float) -> bool:
        """True once a day at or after `at`. A power cut delays a job instead of losing it, within `grace_h`."""
        now = self.now()
        h, m = map(int, at.split(":"))
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if not start <= now < start + timedelta(hours=grace_h):
            return False
        ok = []

        def change(d):
            if d.get(f"ran_{job}") != str(now.date()):
                d[f"ran_{job}"] = str(now.date())
                ok.append(1)
        self._memo(change)
        return bool(ok)

    def run_clock(self, stop: threading.Event):
        try:
            self.reindex()
        except Exception as exc:
            log.error("first index: %s", where(exc))
        tries, wait = 0, 0
        while not stop.wait(20):
            try:
                # Late the same morning is better than never, so a power cut or a sleeping ntfy only delays it.
                if self.s.ntfy_url and self.s.ntfy_token and self.due("briefing", self.s.brief_at, 4):
                    tries, wait = 12, 0
                if tries and wait <= 0:
                    tries, wait = (0, 0) if briefing.push(self.s, self.briefing()) else (tries - 1, 15)
                wait -= 1
                if self.due("index", self.s.index_at, 20):
                    self.reindex()
            except Exception as exc:                # the clock must survive one bad day
                log.error("clock: %s", where(exc))
