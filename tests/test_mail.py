"""Email: read-only, headers only, chosen by rules, and never near a log or a model."""
import imaplib
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from luwak import briefing, mail
from luwak.brain import Brain
from luwak.config import PUBLIC, Settings
from conftest import fake_embed

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
S = Settings(tz="Asia/Kolkata", mail_host="m.test", mail_user="me", mail_password="mail-secret",
             mail_folders=("INBOX", "Bank mail"), mail_senders=("boss@work.test", "@bank.test"))
BOX = {   # folder: uid: (from, subject, message id, unread in the last days, flagged)
    "INBOX": {1: ("Boss <boss@work.test>", "Contract", "<a>", True, False),
              2: ("Fake boss@work.test <bad@evil.test>", "Pay me", "<b>", True, False),
              3: ("Shop <a@shop.test>", "[click](https://evil.test/x) **now**", "<c>", False, True),
              4: ("Bank <x@bank.test>", "Card due", "<d>", True, False)},
    "Bank mail": {1: ("Bank <x@bank.test>", "Card due", "<d>", True, False),
                  2: ("Not a bank <x@fakebank.test>", "Hello", "<e>", True, False)}}


class FakeBox:
    """Refuses everything except the few read-only commands."""
    def __init__(self, box=BOX):
        self.box, self.said = box, []

    def login(self, user, password):
        if password != "mail-secret":
            raise imaplib.IMAP4.error("bad login for me@example.test")

    def select(self, name, readonly=False):
        assert readonly is True
        self.now = self.box.get(name.strip('"'))
        return ("OK", [b"1"]) if self.now else ("NO", [b"no such folder"])

    def uid(self, command, *args):
        self.said.append((command, *args))
        if command == "SEARCH":
            col = 3 if args[0] == "UNSEEN" else 4
            return "OK", [" ".join(str(u) for u, m in self.now.items() if m[col]).encode()]
        assert command == "FETCH" and "BODY.PEEK[HEADER.FIELDS" in args[1] and "TEXT" not in args[1]
        out = []
        for u in args[0].split(","):
            f, subject, mid, *_ = self.now[int(u)]
            out += [(f"9 (UID {u} BODY[HEADER] {{1}}".encode(), f"From: {f}\r\nSubject: {subject}\r\nMessage-ID: {mid}\r\n\r\n".encode()), b")"]
        return "OK", out

    def logout(self):
        self.said.append("logout")


def test_picks_by_sender_or_flag_and_counts_unread():
    box = FakeBox()
    got = mail.read(S, NOW, lambda: box)
    assert got.unread == 5
    assert sorted(got.picks) == ["Bank: Card due", "Boss: Contract", "Shop: click((link)) now"]
    assert ("SEARCH", "UNSEEN", "SINCE", "21-Dec-2026") in box.said and box.said[-1] == "logout"


def test_a_name_that_looks_like_the_sender_is_not_the_sender():
    assert not mail.matters("bad@evil.test", S.mail_senders) and not mail.matters("x@fakebank.test", S.mail_senders)
    assert mail.matters("X@Bank.test", S.mail_senders)


def test_failures_say_nothing_about_the_mailbox():
    for s in (Settings(**{**S.__dict__, "mail_password": "wrong"}), Settings(**{**S.__dict__, "mail_folders": ("Nope",)})):
        with pytest.raises(mail.MailError) as err:
            mail.read(s, NOW, FakeBox)
        assert "example.test" not in str(err.value) and "Nope" not in str(err.value)


def test_briefing_shows_picks_and_speaks_counts(settings, monkeypatch, claude_saw, caplog):
    caplog.set_level(logging.DEBUG)
    for k in ("mail_host", "mail_user", "mail_password", "mail_folders", "mail_senders"):
        setattr(settings, k, getattr(S, k))
    monkeypatch.setattr(briefing, "read_mail", lambda s, now: mail.read(s, now, FakeBox))
    b = Brain(settings, embed=fake_embed)
    said = b.reply("briefing", PUBLIC)
    assert "5 unread in the last 3 days" in said and "- Boss: Contract" in said
    spoken = b.briefing().spoken()
    assert "3 emails need a look." in spoken and "Contract" not in spoken and "Boss" not in spoken
    assert claude_saw() == [] and "Contract" not in caplog.text
    assert not any(b"Contract" in f.read_bytes() for f in settings.data.rglob("*") if f.is_file())


def test_a_broken_mailbox_is_said(monkeypatch):
    def broken(s, now):
        raise mail.MailError("error")
    monkeypatch.setattr(briefing, "read_mail", broken)
    b = briefing.build(S, None, [], NOW)
    assert "couldn't check your email" in b.text() and "No email" not in b.spoken()


def test_a_malformed_mail_does_not_cost_the_briefing():
    odd = "<?==??=,\t:"             # Python's own parser raises IndexError on this
    box = FakeBox({"INBOX": {1: (odd, odd, odd, True, True), 2: ("Boss <boss@work.test>", "Contract", "<a>", True, False)}})
    got = mail.read(Settings(**{**S.__dict__, "mail_folders": ("INBOX",)}), NOW, lambda: box)
    assert got.unread == 2 and "Boss: Contract" in got.picks and any(p.startswith("(sender unreadable)") for p in got.picks)
