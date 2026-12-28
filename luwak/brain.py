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

from . import __version__, briefing, money, notes, web
from .config import PRIVATE, PUBLIC, Settings
from .failures import Failures
from .house import NOTHING, HomeAssistant, House, HouseError, is_house, offered, strip_wake
from .models import ClaudeCode, Model, ModelError, Plan, Venice
from .search import Embedder, Store

log = logging.getLogger("luwak")
CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
BRIEFING = re.compile(r"^(?:(?:give me|read(?: me)?|tell me|what(?:'s| is)) )?(?:(?:my|the|a|today's) )?(?:daily |morning )?briefing\W*$|^good morning\W*$|"
                      r"^what(?:'s| is)? (?:matters|due|on) (?:for )?today\W*$|^brief me\W*$", re.I)
# Something to do that isn't about the house. "How do I restart Traefik?" is a question for the notes.
_DO = (r"(?:run|execute|open|close|lock|unlock|play|restart|reboot|shut down|delete|remove|add|send|start|stop|pause|resume|"
       r"install|deploy|enable|disable|cancel|undo)\s+(?:the|my|that|this|it|them|all|a|an|another)\b")
ACTION = re.compile(r"^(?:please\s+)?" + _DO + r"[^?]*$|^(?:can|could|will|would) you\s+(?:please\s+)?" + _DO + r"|"
                    r"[,.;]\s*(?:please\s+|(?:so|and|then|now)\s+)*" + _DO + r"[^?]*$|^(?:do (?:it|that|this)|go ahead|undo|remind me\b[^?]*)\W*$", re.I)
CANT = ("I can't do that, so nothing was changed. I can switch lights, send Tingu to clean, give you your briefing and tell you what you spent. "
        "To search your notes, ask a question, like \"how do I restart Vaultwarden?\"")
ABOUT = re.compile(r"^(?:which|what)(?: ai| llm| language)? model (?:are you|is this|do you use|am i (?:talking|speaking) to)\W*$|"
                   r"^(?:who|what) are you\W*$|^what can you do\W*$|^help\W*$", re.I)
STATUS = re.compile(r"^status\W*$|^(?:is|are) (?:you|venice|claude|home assistant|vikunja|ntfy|tabbytally|forgejo|"
                    r"(?:(?:my|the) )?(?:e-?mail|mailbox|tasks|money|vault|notes|house|briefing)) (?:connected|working|online)\W*$|"
                    r"^what(?:'s| is) (?:connected|working)\W*$", re.I)
FAILURES = re.compile(r"^(?:(?:show|give|list)(?: me)? )?(?:(?:the|my|your|all) )?(?:failures?|failure (?:report|log))( in full)?\W*$|"
                      r"^what (?:went wrong|failed)\W*$", re.I)
FORGET = re.compile(r"^(?:forget|clear|delete) (?:(?:the|my|your|all) )?(?:failures|failure log)\W*$", re.I)
WRONG = re.compile(r"^(?:no[\s,]+)?(?:(?:that|this|it)(?:'s| is| was) )?(?:wrong|incorrect|not right|a (?:bad|wrong) answer|(?:bad|wrong) answer)\W*$", re.I)
YES = re.compile(r"^(?:yes|yep|yeah|sure|correct|right|ok(?:ay)?|i did)(?:[\s,]+(?:please|do it|i did))?\W*$", re.I)
QUESTION = re.compile(r"\?|^(?:what|which|who|when|where|why|how|is|are|do|does|did|can|could|has|have)\b", re.I)
COULDNT = "I found notes but couldn't answer"
COULDNT_WEB = "I found web pages but couldn't answer"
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


LINK = re.compile(r"(?:\b[a-z][a-z0-9+.-]*:)?//[^\s<]+|\b(?:https?|ftp|mailto|javascript|data):[^\s<]+|\bwww\.[^\s<]+", re.I)


def only_known_links(text: str, known: str) -> str:
    """Leaves only addresses that stand word for word in what the model was given.

    A web page is written by a stranger, and the model that reads it also reads notes. A page could talk it into an
    address with a note inside, for the owner to click. An address that was there before the notes were read can't hold one.
    """
    text = re.sub(r"\]\s*([(:])", r"] \1", text)             # a link's address can't hide behind other words

    def check(m):
        bare = m[0].rstrip(".,;:!?)]*_\"'`")
        return m[0] if re.search(re.escape(bare) + r"(?![\w/?=&%#+~-])", known) else "(address removed)" + m[0][len(bare):]
    return LINK.sub(check, text)


class Brain:
    def __init__(self, s: Settings, models: dict[str, Model] | None = None, embed=None,
                 house: House | None = None, lookup: web.Web | None = None, first: Brain | None = None):
        """`first`: the first person's brain, given for everyone else. They share what isn't anyone's: the public index,
        Venice, the web and the house. Everything a person says or connects lies in their own `s.data`."""
        self.s, self.first = s, first
        self.memo_lock = threading.Lock()
        embed = embed or (first.embed if first else Embedder(s.embed_url) if s.embed_url else None)
        self.embed = embed
        self.failures = Failures(s.data / "failures.jsonl")
        self.tiers = [PUBLIC] + ([PRIVATE] if s.private_on else [])
        if PRIVATE not in self.tiers:
            self._forget_private()
        # The public index is the first person's to fill. Anyone else only searches it.
        self.own = {t: Store(s.data / f"{t}.db", t, embed) for t in self.tiers if not (first and t == PUBLIC)}
        self.stores = {PUBLIC: first.stores[PUBLIC], **self.own} if first else self.own
        if first:       # Claude runs on the first person's own plan, which is for one person
            models = {PUBLIC: first.models[PRIVATE], PRIVATE: first.models[PRIVATE]}
        self.models = models or {PUBLIC: ClaudeCode(s.claude_bin, s.claude_model),
                                 PRIVATE: Venice(s.venice_url, s.venice_key, s.venice_model, effort=s.venice_effort)}
        self.web = lookup or (first.web if first else None) or (web.Web(s.venice_url, s.venice_key) if s.private_on and s.web != "off" else None)
        self.home = first.home if first else house or (House(HomeAssistant(s.hass_url, s.hass_token)) if s.hass_url and s.hass_token else None)
        self.may_house = bool(self._memo().get("house")) if first else True
        self.status: dict[str, str] = {}
        self.last: dict[str, str] = {}           # how the last question to each model went
        self.busy = threading.Lock()
        self.tries = self.wait = 0               # sending today's briefing
        self.started = False

    @property
    def house(self) -> House | None:
        """The house, for someone who may control it."""
        return self.home if self.may_house else None

    def allow_house(self, yes: bool):
        """What this person's groups say right now. Kept for others, because a briefing is sent when nobody is signed in."""
        if yes != self.may_house:
            self.may_house = yes
            if self.first:
                self._memo(lambda d: d.update(house=yes))

    def _forget_private(self):
        """Switched off means gone: luwak's own copy of the vault and its index, both made again when it's on, and what failed there."""
        self.failures.drop(secret_only=True)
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
        """`tier`, or "web" for a question that is looked up."""
        limit = {PUBLIC: self.s.claude_daily, PRIVATE: self.s.venice_daily, "web": self.s.web_daily}[tier]
        if self.first and tier == PUBLIC:
            tier = PRIVATE                       # one model, one limit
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
            for tier, store in self.own.items():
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
                        self._failed("inside", "", f"{src.name} didn't update")
                    except Exception as exc:         # one odd note must not stop the other sources or the clock
                        self.status[src.name] = "failed: kept the last good copy"
                        log.warning("source %s: %s", src.name, where(exc))
                        self._failed("inside", "", f"{src.name} didn't update: {where(exc)}")
                problem = store.fill_vectors()
                self.status[f"meaning ({tier})"] = problem or ("ok" if store.embed else "off")
            self._memo(lambda d: d.update(indexed=self.now().isoformat()))
            return dict(self.status)
        finally:
            self.busy.release()

    # ---- messages ----
    def reply(self, text: str, tier: str, before: list[tuple[str, str]] = ()) -> str:
        """`before`: the owner's earlier messages in this chat, each with luwak's answer, newest first.

        Only the house and the failure log look at them, never a model.
        """
        text = strip_wake(text)
        if YES.match(text) and before and (command := offered(before[0][1])):
            text = command
        try:
            return self._reply(text, tier, before)
        except Exception as exc:
            log.error("reply: %s", where(exc))
            self._failed("inside", text, where(exc), tier)
            return "Something broke inside luwak. I've written it down: say \"failures\" for the list."

    def _failed(self, kind: str, text: str, answer: str, tier: str = PUBLIC):
        # A house command is safe to show. Anything else said to the private half may not be.
        self.failures.add(self.now(), kind, text, answer, secret=tier == PRIVATE and not is_house(text))

    def _reply(self, text: str, tier: str, before: list[tuple[str, str]]) -> str:
        if not text:
            return "Yes?"
        if is_house(text):
            if not self.house:
                return ("House control isn't connected yet, so nothing was changed." if not self.home
                        else "Your account isn't in the group that may control the house, so nothing was changed.")
            answer = self.house.handle(text, self._commands(before))
            if NOTHING in answer or any(w in answer for w in ("That didn't work", "doesn't show", "can't reach")):
                self._failed("house", text, answer, tier)
            return answer
        if BRIEFING.match(text):
            return self.briefing().text()
        if ABOUT.match(text):
            return self.about(tier)
        if STATUS.match(text):
            return self.parts()
        if m := FAILURES.match(text):
            if m[1] and tier != PRIVATE:
                return self.failures.report() + "\n\nThe full list has words from private chats, so ask for it in a luwak-private chat."
            return inert(self.failures.report(full=bool(m[1])))
        if FORGET.match(text):
            n = self.failures.drop()
            return f"I deleted {n} failure{'s' * (n != 1)} from the list."
        if WRONG.match(text) and before:
            asked, answer = before[0]
            # The words of a briefing or a money answer are never written down: they hold email and money.
            if self._about_money(before):
                self._failed("wrong", asked, "(a money answer)", PRIVATE)
            else:
                self._failed("wrong", asked, "(a briefing)" if BRIEFING.match(strip_wake(asked)) else answer, tier)
            return "I've written it down, so it can be fixed. Say \"failures\" for the list."
        if about := self._about_money([(text, ""), *before]):
            return self.money(text, about)
        if ACTION.search(text):
            self._failed("refused", text, "", tier)
            return CANT if self.may_house else CANT.replace("switch lights, send Tingu to clean, give you", "give you")
        answer = self.ask(text, tier)
        if answer.startswith(NOT_FOUND):
            self._failed("notes", text, "", tier)
        elif answer.startswith((COULDNT, COULDNT_WEB)):
            self._failed("model", text, answer.split("\n")[0], tier)
        return answer

    @staticmethod
    def _about_money(messages: list[tuple[str, str]]) -> str | None:
        """What the first of these messages asks about money, with the one before it for "and yesterday?"."""
        said = [strip_wake(text) for text, _ in messages[:2]]
        return money.topic(*said) if said else None

    def money(self, text: str, about: str) -> str:
        if not (self.s.tally_url and self.s.tally_key):
            return "Money isn't connected yet: I have no key for tabbyTally."
        try:
            answer, covered = money.ask(self.s, text, about, self.now().date())
        except money.MoneyError as exc:
            self._failed("money", text, str(exc), PRIVATE)
            return f"I couldn't get your numbers from tabbyTally ({exc})."
        if not covered:
            # What the owner spends on is private in either chat, and no amount is ever written down.
            self._failed("money", text, "tabbyTally's briefing numbers don't hold this", PRIVATE)
        return answer

    @staticmethod
    def _commands(before: list[tuple[str, str]]) -> list[str]:
        """The house commands right before this message, newest first.

        A question ends the search, because "them" may be about that. A message that got nothing done doesn't.
        """
        out = []
        for i, (text, answer) in enumerate(before):
            text = strip_wake(text)
            if YES.match(text) and i + 1 < len(before):
                text = offered(before[i + 1][1]) or text
            if is_house(text):
                out.append(text)
            elif not (ACTION.search(text) or WRONG.match(text) or answer.startswith(NOT_FOUND) and not QUESTION.search(text)):
                break
        return out

    def about(self, tier: str) -> str:
        model = (f"a private Venice model, {self.s.venice_model}" if tier == PRIVATE or self.first
                 else f"Claude ({self.s.claude_model}), on your own plan")
        reads = "your public and private notes" if tier == PRIVATE else "your public notes only"
        if tier == PRIVATE and self.web:
            reads += " and, when you ask for it, the web" if self.s.web == "ask" else " and the web"
        return (f"I'm luwak {__version__}. In this chat your questions are answered by {model}, from {reads}. "
                f"I handle {'lights, Tingu, ' if self.may_house else ''}the briefing and questions about your spending, balance, bills and limits myself, without a model.")

    def parts(self) -> str:
        """What is set up, and what is known to work. A setting that is filled in proves nothing, so it isn't called connected."""
        s, out = self.s, [f"- {'Venice' if self.first else 'Claude'} (public notes): {self.last.get(PUBLIC, 'no question yet since I started')}"]
        out.append(f"- Venice (private notes): {self.last.get(PRIVATE, 'no question yet since I started')}" if PRIVATE in self.stores
                   else "- Venice (private notes): off")
        out.append("- Web search (private chats): " + ({"auto": "on", "ask": "only when you ask for it"}[s.web] if self.web else "off"))
        house = "not set up" if self.may_house else "not for your account"
        if self.house:
            try:
                self.house.ha.tools()
                house = "connected"
            except HouseError as exc:
                house = f"not working: {exc}"
        out.append(f"- House: {house}")
        bad = [k for k, v in self.status.items() if v not in ("ok", "off")]
        out.append("- Notes: " + (f"these didn't update: {', '.join(bad)}" if bad else "up to date" if self.status else "still being read"))
        on = {"tasks": s.vikunja_url and s.vikunja_token, "email": s.mail_host and s.mail_user and s.mail_password,
              "money": s.tally_url and s.tally_key, "phone push": s.ntfy_url and s.ntfy_token}
        for label, items in (("set up", [k for k, v in on.items() if v]), ("not set up", [k for k, v in on.items() if not v])):
            if items:
                out.append(f"- Briefing, {label}: {', '.join(items)}")
        return "\n".join(out) + "\n\nSay \"briefing\" to try the parts of the briefing."

    def ask(self, question: str, tier: str) -> str:
        answer = self._ask(question, tier)
        return inert(answer) if tier == PRIVATE else answer

    def _plan(self, question: str) -> tuple[Plan, str]:
        """How to search, chosen before any note is read and without them: part of it goes to a search engine, see web.py."""
        try:
            return self.models[PRIVATE].plan(question, f"{self.now():%A %d %B %Y}"), ""
        except ModelError as exc:
            log.warning("plan: %s", exc)
            return Plan(), str(exc)

    def _look_up(self, question: str, plan: Plan, problem: str) -> tuple[list[notes.Passage], str]:
        """Web pages for a private question, and a line that says what was searched for or why it wasn't."""
        asked, urls = web.wanted(question), web.addresses(question)
        if not self.web or asked is False or self.s.web == "ask" and not asked:
            return [], ""
        searches = list(plan.web)
        if not searches and not urls:
            if problem:
                self._failed("web", question, problem, PRIVATE)
                return [], f"I didn't look on the web: {problem}."
            return [], "I didn't search the web: I found nothing to look up without your private details." if asked else ""
        if not self._spend("web"):
            return [], "I didn't look on the web: today's limit is reached. It resets at midnight."
        pages, problems = self.web.find(searches, urls)
        said = []
        if searches:
            said.append("Searched the web for: " + "; ".join(f'"{x}"' for x in searches))
        if urls:
            said.append("Opened: " + ", ".join(urls))
        if problems:
            self._failed("web", question, "; ".join(problems), PRIVATE)
            said.append("Problem: " + "; ".join(problems))
        return pages, ". ".join(said) + "."

    def _gather(self, question: str, plan: Plan) -> list[notes.Passage]:
        """Notes for a private question: what is dated in the days it asks about, then the best of several searches."""
        # The private side may also read the public notes; never the other way round.
        private, public = self.stores[PRIVATE], self.stores[PUBLIC]
        dated: list[notes.Passage] = []
        fits = lambda p: True
        if plan.since:
            until = plan.until or str(self.now().date())
            mine = private.recent(plan.since, until, 30)
            repos = [] if self.first else public.recent(plan.since, until, 30)      # the repos tell what the first person did
            mine = mine[:max(15, 30 - len(repos))]
            dated = mine + repos[:30 - len(mine)]
            fits = lambda p: not p.day or plan.since <= p.day <= until
            if len(dated) < 5:              # a quiet time: the last things before it say more than nothing
                dated = private.recent("0001-01-01", until, 8) + ([] if self.first else public.recent("0001-01-01", until, 8))
        score: dict[notes.Passage, float] = {}
        for words in dict.fromkeys((question, *plan.notes)):
            for hit in private.search(words) + public.search(words):
                score[hit.passage] = score.get(hit.passage, 0.0) + hit.score
        best = sorted(filter(fits, score), key=lambda p: -score[p])[:12 if dated else 24]
        return list(dict.fromkeys(dated + best))

    def _ask(self, question: str, tier: str) -> str:
        if tier not in self.stores:
            return "The private half is switched off."
        question, limit = question[:2000], "I've reached today's limit for this model. It resets at midnight."
        pages, looked = [], ""
        if tier == PRIVATE:
            if not self._spend(tier):
                return limit
            plan, problem = self._plan(question)
            pages, looked = self._look_up(question, plan, problem)
            hits = self._gather(question, plan)
        else:
            hits = [h.passage for h in self.stores[tier].search(question)]
        found = hits + pages
        after = f"\n\n{looked}" if looked else ""
        if not found:
            return NOT_FOUND + after
        if tier == PUBLIC and not self._spend(tier):
            return limit
        closest = f"\n\nClosest notes:\n{self._list(found[:min(3, len(hits))])}" if hits else ""
        try:
            raw = self.models[tier].answer(question, found)
            self.last[tier] = f"last answer at {self.now():%H:%M} worked"
        except ModelError as exc:
            self.last[tier] = f"last answer at {self.now():%H:%M} failed: {exc}"
            return f"{COULDNT if hits else COULDNT_WEB}: {exc}.{closest}{after}"
        used = list(dict.fromkeys(int(n) for m in CITE.findall(raw) for n in re.split(r"\s*,\s*", m)
                                  if 1 <= int(n) <= len(found)))
        if "NOT_IN_NOTES" in raw or not used:
            # An answer without a source is treated as a guess, however good it sounds.
            return f"{NOT_FOUND}{' The web pages I found don\'t answer it either.' if pages else ''}{closest}{after}"
        order = {n: i for i, n in enumerate(used, 1)}
        body = CITE.sub(lambda m: "".join(f"[{order[int(n)]}]" for n in re.split(r"\s*,\s*", m[1]) if int(n) in order), raw)
        if tier == PRIVATE:      # after the numbers are put in, because taking one out can join two halves of an address
            body = only_known_links(body, "\n".join([question, *(f"{p.path}\n{p.text}" for p in found)]))
        return f"{body}\n\n**Sources**\n" + "\n".join(
            f"[{i}] {self._source(found[n - 1], n > len(hits))}  " for n, i in order.items()) + after

    @staticmethod
    def _source(p: notes.Passage, page: bool) -> str:
        return f"{p.heading} · {p.path}" if page else f"`{p.source}/{p.path}` · {p.heading}"

    @staticmethod
    def _list(items) -> str:
        return "\n".join(dict.fromkeys(f"- `{p.source}/{p.path}` · {p.heading}" for p in items))

    def briefing(self, seconds: float = 60) -> briefing.Briefing:
        # Project cards are read from public sources only, so a push to the phone holds nothing from the vault.
        roots = [Path(x.path) if x.path else self.s.data / "sources" / PUBLIC / x.name
                 for x in self.s.sources if x.tier == PUBLIC]
        # The first person's briefing is also sent and spoken, when no account is there to ask for its groups.
        got = briefing.build(self.s, self.house if self.first else self.home, roots, self.now(), seconds=seconds)
        if self.home and not self.may_house and "the house" in got.missing:
            got.missing.remove("the house")          # it is connected, only not for them
        if got.problems:
            self._failed("briefing", "", f"couldn't check {', '.join(got.problems)}")
        return got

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

    def tick(self):
        """What is due now. Late the same morning is better than never, so a power cut or a sleeping ntfy only delays the briefing."""
        if not self.started:
            self.started = True
            self.reindex()
        if self.s.ntfy_url and self.s.ntfy_token and self.due("briefing", self.s.brief_at, 4):
            self.tries, self.wait = 12, 0
        if self.tries and self.wait <= 0:
            self.tries, self.wait = (0, 0) if briefing.push(self.s, self.briefing()) else (self.tries - 1, 15)
        self.wait -= 1
        if self.due("index", self.s.index_at, 20):
            self.reindex()

    def safe_tick(self):
        try:
            self.tick()
        except Exception as exc:                # the clock must survive one bad day
            log.error("clock: %s", where(exc))
            self._failed("inside", "", f"clock: {where(exc)}")

    def run_clock(self, stop: threading.Event):
        self.started = True
        try:
            self.reindex()
        except Exception as exc:
            log.error("first index: %s", where(exc))
        while not stop.wait(20):
            self.safe_tick()
