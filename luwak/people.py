"""More than one person, each in a space of their own.

The first person is set up in the environment and their data lies directly in LUWAK_DATA, as it did when luwak had one
user. Everyone else has a folder, LUWAK_DATA/people/<name>/, with their settings, copy of their vault, index, failure
log and daily counts. Each gets a Brain that knows this folder only, so there is no "whose" to filter by and to forget.

    python -m luwak.people add <name>        # asks for everything, on the node
    python -m luwak.people set <name>        # asks again; Enter keeps what is there
    python -m luwak.people list
    python -m luwak.people off <name>        # at once. Nothing is deleted.
    python -m luwak.people on <name>
    python -m luwak.people delete <name>     # only after `off`; asks for the name again
    python -m luwak.people new-account <email>   # after their Open WebUI account was made again

Names, addresses and tokens stay in this folder, readable by luwak's user only.
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import re
import shutil
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

from .brain import Brain, where
from .config import PRIVATE, Settings, Source, from_env
from .notes import SyncError, _git

log = logging.getLogger("luwak")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
FILE, IDS = "person.json", "accounts.json"
SECRET, PLAIN = True, False
# What a person can connect: key, question, whether it is typed unseen. All but the email may be blank, which means off.
ASK = (("email", "Email of their Open WebUI account", PLAIN),
       ("vault", "Address of their vault, without a user name or token", PLAIN),
       ("vault_token", "Token that can only read that vault", SECRET),
       ("vikunja_token", "Their Vikunja token, for tasks", SECRET),
       ("tally_key", "Their tabbyTally briefing key, for money", SECRET),
       ("mail_host", "Mail server (IMAP), for email highlights", PLAIN),
       ("mail_user", "Mail user", PLAIN),
       ("mail_password", "Mail app password", SECRET),
       ("mail_senders", "Senders who always matter, with commas between", PLAIN),
       ("ntfy_topic", "Their own ntfy topic, for the daily briefing", SECRET),
       ("brief_at", "Time of the briefing, such as 07:30", PLAIN))


def _write(file: Path, data: dict):
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = file.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    tmp.replace(file)


class Book:
    """The people added on this node, read from disk each time, so `off` works at once."""

    def __init__(self, s: Settings):
        self.s, self.root, self.lock = s, s.data / "people", threading.Lock()

    def read(self, name: str) -> dict | None:
        try:
            p = json.loads((self.root / name / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        # The folder decides who it belongs to: a copied file must not open a second door to the same space.
        return p if isinstance(p, dict) and NAME.fullmatch(name) and p.get("name") == name and p.get("email") else None

    def all(self) -> list[dict]:
        folders = sorted(self.root.iterdir()) if self.root.is_dir() else []
        return [p for f in folders if f.is_dir() and (p := self.read(f.name))]

    def on(self) -> list[dict]:
        return [p for p in self.all() if not p.get("off")]

    def save(self, p: dict):
        _write(self.root / p["name"] / FILE, p)

    # ---- which Open WebUI account an email belongs to ----
    def _ids(self) -> dict[str, str]:
        try:
            return dict(json.loads((self.root / IDS).read_text(encoding="utf-8")))
        except FileNotFoundError:
            return {}

    def same_account(self, email: str, account: str, mine: set[str]) -> bool:
        """An email can be changed by its user, an account's id can't. So the first id seen with an email is kept, and
        someone who later takes over that email is refused. `mine`: every email of the person this one leads to."""
        with self.lock:
            try:
                ids = self._ids()
            except (OSError, ValueError, TypeError):
                log.error("people: %s can't be read, so nobody with an account id is let in", IDS)
                return False
            if any(i == account and e not in mine for e, i in ids.items()):
                return False
            if email not in ids:
                _write(self.root / IDS, {**ids, email: account})
                return True
            return ids[email] == account

    def forget_account(self, *emails: str) -> bool:
        with self.lock:
            ids = self._ids()
            left = {e: i for e, i in ids.items() if e not in emails}
            if len(left) < len(ids):
                _write(self.root / IDS, left)
            return len(left) < len(ids)

    def settings(self, p: dict) -> Settings:
        """Built from nothing, so a connection of the first person can't slip in: each shared one is named here."""
        s, g = self.s, lambda key: str(p.get(key) or "").strip()
        push = g("ntfy_topic") and s.ntfy_url and s.ntfy_token
        return Settings(
            guest=True, owners=(p["email"],), data=self.root / p["name"], tz=s.tz, index_at=s.index_at,
            embed_url=s.embed_url, venice_url=s.venice_url, venice_key=s.venice_key, venice_model=s.venice_model,
            venice_effort=s.venice_effort, venice_daily=s.venice_daily, web=s.web, web_daily=s.web_daily,
            vikunja_url=s.vikunja_url, vikunja_token=g("vikunja_token"), tally_url=s.tally_url, tally_key=g("tally_key"),
            ntfy_url=s.ntfy_url if push else "", ntfy_token=s.ntfy_token if push else "", ntfy_topic=g("ntfy_topic"),
            mail_host=g("mail_host"), mail_user=g("mail_user"), mail_password=g("mail_password"),
            mail_senders=tuple(a.strip().lower() for a in g("mail_senders").split(",") if a.strip()),
            brief_at=g("brief_at") or s.brief_at,
            sources=[Source("vault", PRIVATE, url=g("vault"), token=g("vault_token"))] if g("vault") else [])


class People:
    def __init__(self, first: Brain):
        self.first, self.book, self.lock = first, Book(first.s), threading.Lock()
        self.open: dict[str, tuple[dict, Brain]] = {}

    def added(self) -> bool:
        return bool(self.book.on())

    def _brain(self, p: dict) -> Brain:
        with self.lock:
            had = self.open.get(p["name"])
            if not had or had[0] != p:          # new, or its settings were changed
                had = self.open[p["name"]] = (p, Brain(self.book.settings(p), first=self.first))
            return had[1]

    def find(self, email: str, account: str) -> Brain | None:
        """Whose space this account opens. None: nobody's."""
        email = email.lower()
        if not email:
            return None
        if email in self.first.s.owners:
            # Without the id header it is as it was with one user. With it, the first person's email is guarded too.
            return self.first if not account or self.book.same_account(email, account, set(self.first.s.owners)) else None
        for p in self.book.on():
            if p["email"] == email:
                return self._brain(p) if account and self.book.same_account(email, account, {email}) else None
        return None

    def tick(self):
        on = self.book.on()
        with self.lock:
            for gone in self.open.keys() - {p["name"] for p in on}:
                del self.open[gone]
        for p in on:
            try:
                self._brain(p).safe_tick()
            except Exception as exc:            # one broken space must not stop the others
                log.error("people: %s", where(exc))

    def run_clock(self, stop: threading.Event):
        while not stop.wait(20):
            try:
                self.tick()
            except Exception as exc:
                log.error("people: %s", where(exc))


# ---- commands ----

def same_vault(a: str, b: str) -> bool:
    def key(x):
        # Git servers ignore case here. The host is left out: one server can have a name and a container's name.
        return urlsplit(x.strip()).path.strip("/").removesuffix(".git").lower()
    return key(a) == key(b)


def problem(book: Book, p: dict) -> str:
    """What is wrong with these settings, or ""."""
    s, others = book.s, [x for x in book.all() if x["name"] != p["name"]]
    if not re.fullmatch(r"[^@\s,]+@[^@\s,]+", p["email"]):
        return "that isn't an email address"
    if p["email"] in s.owners or any(x["email"] == p["email"] for x in others):
        return "this email belongs to someone else here"
    if p.get("brief_at") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", p["brief_at"]):
        return "the time must look like 07:30"
    topic = p.get("ntfy_topic")
    if topic and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic):
        return "an ntfy topic has only letters, digits, - and _"
    if topic and (topic == s.ntfy_topic or any(x.get("ntfy_topic") == topic for x in others)):
        return "this ntfy topic belongs to someone else here: they would read each other's briefing"
    for key, label in (("vikunja_token", "Vikunja token"), ("tally_key", "tabbyTally key")):
        if p.get(key) and (p[key] == getattr(s, key) or any(x.get(key) == p[key] for x in others)):
            return f"this {label} belongs to someone else here"
    if vault := p.get("vault"):
        u = urlsplit(vault)
        if u.scheme not in ("http", "https") or not u.hostname:
            return "the vault's address must start with http:// or https://"
        if u.username or u.password:
            return "leave the user name and token out of the vault's address"
        if any(same_vault(vault, x) for x in [y.url for y in s.sources if y.url] + [y["vault"] for y in others if y.get("vault")]):
            return "this vault belongs to someone else here: each person needs their own"
        try:
            _git(["ls-remote", "--exit-code", "--", vault, "HEAD"], p.get("vault_token") or "")
        except SyncError:
            return "the Git server refused this vault or token, or the vault has no first commit yet"
    return ""


def ask(p: dict) -> dict:
    print("Enter keeps what is there, or leaves it off. - removes it. Tokens and passwords are not shown.")
    out = dict(p)
    for key, question, secret in ASK:
        had = out.get(key)
        said = (getpass.getpass if secret else input)(f"{question} [{'set' if secret else had}]: " if had else f"{question}: ").strip()
        if said:
            out[key] = "" if said == "-" else said
    return {**out, "email": (out.get("email") or "").lower()}


def store(book: Book, new: dict, old: dict | None):
    if wrong := problem(book, new):
        sys.exit(f"Nothing was saved: {wrong}.")
    if old and old["email"] != new["email"]:
        book.forget_account(old["email"])
    if old and old.get("vault", "") != new.get("vault", ""):
        # another vault: the copy and the index of the old one must not answer for it
        folder = book.root / new["name"]
        shutil.rmtree(folder / "sources", ignore_errors=True)
        for end in ("", "-wal", "-shm"):
            (folder / f"{PRIVATE}.db{end}").unlink(missing_ok=True)
    book.save(new)


def delete(book: Book, p: dict, again: str):
    if not p.get("off"):
        sys.exit(f"Switch '{p['name']}' off first, and wait a minute.")
    if again.strip().lower() != p["name"]:
        sys.exit("Not the same name: nothing was deleted.")
    shutil.rmtree(book.root / p["name"])
    book.forget_account(p["email"])


def main(argv=None, s: Settings | None = None):
    ap = argparse.ArgumentParser(prog="python -m luwak.people")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("add", "set", "off", "on", "delete"):
        sub.add_parser(cmd).add_argument("name", type=str.lower)
    sub.add_parser("new-account").add_argument("email", type=str.lower)
    sub.add_parser("list")
    a = ap.parse_args(argv)
    book = Book(s or from_env())
    if a.cmd == "list":
        for p in book.all():
            print(f"{p['name']:24} {p['email']:40} {'off' if p.get('off') else 'on'}")
        return
    if a.cmd == "new-account":
        if not book.forget_account(a.email):
            sys.exit("No account was remembered for this email.")
        print("Their next message decides which account it is.")
        return
    p = book.read(a.name)
    if a.cmd == "add":
        if not NAME.fullmatch(a.name):
            sys.exit("name: small letters, digits and . _ - only")
        if (book.root / a.name).exists():
            sys.exit(f"'{a.name}' exists already: use `set`, or `off` and `delete` first.")
        store(book, ask({"name": a.name, "off": False}), None)
        print(f"Added '{a.name}'. Their notes are read within a minute.")
        return
    if not p:
        sys.exit(f"Nobody is called '{a.name}'.")
    if a.cmd == "set":
        store(book, ask(p), p)
        print("Saved.")
    elif a.cmd == "delete":
        print("This deletes luwak's copy of their notes, their settings and failure log. Their vault stays.")
        delete(book, p, input("Type the name again to delete: "))
        print("Deleted.")
    else:
        book.save({**p, "off": a.cmd == "off"})
        print(f"'{a.name}' is {a.cmd}.")


if __name__ == "__main__":
    main()
