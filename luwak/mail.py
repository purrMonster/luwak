"""Email highlights by plain rules. Read-only: folders are opened with EXAMINE, and only headers are fetched.

Nothing here is stored, indexed, logged or sent to a model. Subjects are written by strangers, so they
are cleaned before they are shown.
"""
from __future__ import annotations

import imaplib
import re
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import message_from_bytes, policy
from email.utils import parseaddr

from .config import Settings

DAYS = 3             # how far back unread mail counts
MAX_FETCH = 200      # the newest ones, if a folder holds more
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class MailError(Exception):
    pass


@dataclass
class Mail:
    unread: int              # in the last few days
    picks: list[str]         # unread from someone named in the settings, or flagged by the owner


def clean(text: str, limit: int = 90) -> str:
    """One plain line: no links, formatting or invisible characters, whatever the sender wrote."""
    text = "".join(c if c.isprintable() else " " for c in text)
    text = re.sub(r"[\[\]<>`*_#|\\~]", "", re.sub(r"\bhttps?://[^\s)]+|\bwww\.[^\s)]+", "(link)", text, flags=re.I))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit - 1] + "…" if len(text) > limit else text


def matters(address: str, senders: tuple[str, ...]) -> bool:
    """A sender is a whole address, or a domain written as @example.org."""
    address = address.lower()
    return any(address == s or (s.startswith("@") and address.endswith(s)) for s in senders)


def _ok(answer, what: str):
    kind, data = answer
    if kind != "OK":
        raise MailError(what)
    return data


def _header(head, name: str) -> str:
    """Python's parser trips over some malformed headers, and anyone can send one. That mail mustn't cost the briefing."""
    try:
        return str(head.get(name) or "")
    except Exception:
        return ""


def _folder(box: imaplib.IMAP4, name: str, since: str, senders: tuple[str, ...]) -> tuple[int, list[tuple[str, str]]]:
    quoted = '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'
    _ok(box.select(quoted, readonly=True), "open")
    unread = (_ok(box.uid("SEARCH", "UNSEEN", "SINCE", since), "search")[0] or b"").split()
    flagged = (_ok(box.uid("SEARCH", "FLAGGED"), "search")[0] or b"").split()
    wanted = sorted(set(unread) | set(flagged), key=int, reverse=True)[:MAX_FETCH]
    if not wanted:
        return len(unread), []
    data = _ok(box.uid("FETCH", b",".join(wanted).decode(), "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])"), "fetch")
    found = {}
    for part in data:
        if not isinstance(part, tuple) or not (uid := re.search(rb"\bUID (\d+)", part[0])):
            continue
        head = message_from_bytes(part[1], policy=policy.default)
        name_, address = parseaddr(_header(head, "From"))
        if uid[1] in flagged or matters(address, senders):
            line = f"{clean(name_ or address, 40) or '(sender unreadable)'}: {clean(_header(head, 'Subject') or '(no subject)')}"
            found[uid[1]] = (_header(head, "Message-ID") or f"{name}/{uid[1].decode()}", line)
    return len(unread), [found[u] for u in wanted if u in found]


def read(s: Settings, now: datetime, connect=None) -> Mail:
    day = now - timedelta(days=DAYS)
    since = f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}"        # not strftime: IMAP wants English months
    connect = connect or (lambda: imaplib.IMAP4_SSL(s.mail_host, s.mail_port, ssl_context=ssl.create_default_context(), timeout=20))
    box = None
    try:
        box = connect()
        box.login(s.mail_user, s.mail_password)
        total, picks = 0, {}
        for folder in s.mail_folders:
            n, items = _folder(box, folder, since, s.mail_senders)
            total += n
            for key, line in items:           # the same mail can sit in two folders
                picks.setdefault(key, line)
        return Mail(total, list(picks.values()))
    except (imaplib.IMAP4.error, OSError, ValueError) as exc:
        # The server's own words can hold the address or a subject, so only the kind of failure goes on.
        raise MailError(type(exc).__name__) from None
    finally:
        if box is not None:
            try:
                box.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
