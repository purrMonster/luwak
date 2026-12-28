"""Two people, each with a secret word in everything that is theirs. A word that turns up at the other one is a failure:
never relax a test here to get to green."""
import json
import stat
import subprocess

import pytest
from conftest import CANARY, KEY, OWNER, fake_embed
from fastapi.testclient import TestClient

from luwak import briefing, people
from luwak.app import create_app
from luwak.brain import Brain
from luwak.config import PRIVATE, PUBLIC, load_sources
from luwak.house import HouseError
from luwak.mail import Mail
from luwak.models import ClaudeCode, Model, Plan
from luwak.money import Money
from luwak.notes import Passage
from luwak.people import Book, People

GUEST, THEIRS = "guest@example.test", "pelican-harmonica-9920"
MINE = CANARY
GROUP = "house-people"


class FakeVenice(Model):
    """Repeats everything it was given, so a passage that shouldn't be there is seen in the answer."""
    reads = frozenset({PUBLIC, PRIVATE})

    def __init__(self):
        self.saw, self.since = [], ""

    def plan(self, question, today):
        assert MINE not in question and THEIRS not in question or question in (MINE, THEIRS)
        return Plan(notes=("password hint",), since=self.since)

    def _call(self, prompt):
        self.saw.append(prompt)
        return "I read: " + prompt.replace("[", "(").replace("]", ")") + " [1]"


class FakeHouse:
    def __init__(self):
        self.did, self.ha = [], self

    def handle(self, text, before=()):
        self.did.append(text)
        return "The corridor light is off."

    def overview(self):
        return "Sunny, 24 degrees", []

    def tools(self):
        raise HouseError("not a real house")


@pytest.fixture
def world(settings, tmp_path, monkeypatch):
    """The first person and a guest, everything connected for both, with whose it is in every value."""
    vault = tmp_path / "their-vault"
    vault.mkdir()
    (vault / "diary.md").write_text(f"# Diary\n\n## Backup plans\n\nThe backup password hint is {THEIRS}.\n")
    git = lambda *a: subprocess.run(["git", "-C", str(vault), "-c", "user.name=t", "-c", "user.email=t@example.test", *a], check=True, capture_output=True)
    git("init", "-b", "main"), git("add", "."), git("commit", "-m", "x")

    s = settings
    s.house_group = GROUP
    s.vikunja_url, s.vikunja_token = "https://v.test", f"tasks-{MINE}"
    s.tally_url, s.tally_key = "https://t.test", f"money-{MINE}"
    s.mail_host = s.mail_user = s.mail_password = f"mail-{MINE}"
    s.ntfy_url, s.ntfy_token, s.ntfy_topic = "https://n.test", "n", f"topic-{MINE}"
    s.speak_key = "speak-key-that-is-long-enough"
    # The stand-ins hand back the setting they were called with, so one that belongs to the other person shows.
    monkeypatch.setattr(briefing, "tasks", lambda s, now, client: ([], [s.vikunja_token]))
    monkeypatch.setattr(briefing, "read_mail", lambda s, now: Mail(1, [s.mail_password]))
    monkeypatch.setattr(briefing, "read_money", lambda s, today, client: Money([s.tally_key], 1))
    monkeypatch.setattr("luwak.money.ask", lambda s, text, about, today: (s.tally_key, False))

    venice, house = FakeVenice(), FakeHouse()
    first = Brain(s, {PUBLIC: ClaudeCode(s.claude_bin), PRIVATE: venice}, fake_embed, house)
    first.reindex()
    book = Book(s)
    book.save({"name": "guest", "email": GUEST, "vault": vault.as_uri(), "vikunja_token": f"tasks-{THEIRS}",
               "tally_key": f"money-{THEIRS}", "mail_host": f"mail-{THEIRS}", "mail_user": f"mail-{THEIRS}", "mail_password": f"mail-{THEIRS}",
               "ntfy_topic": f"topic-{THEIRS}", "brief_at": "09:15"})
    crowd = People(first)
    crowd._brain(book.read("guest")).reindex()
    with TestClient(create_app(first, clock=False)) as c:
        yield type("W", (), {"c": c, "first": first, "book": book, "people": crowd, "venice": venice, "house": house, "s": s})


def head(email, account=None, groups=GROUP):
    return {"Authorization": f"Bearer {KEY}", "X-OpenWebUI-User-Email": email,
            "X-OpenWebUI-User-Id": f"id-of-{email}" if account is None else account, "X-OpenWebUI-User-Groups": groups}


def say(w, email, text, model="luwak-private", before=(), **more):
    messages = [m for q, a in before for m in ({"role": "user", "content": q}, {"role": "assistant", "content": a})]
    r = w.c.post("/v1/chat/completions", headers=head(email, **more),
                 json={"model": model, "messages": [*messages, {"role": "user", "content": text}]})
    assert r.status_code == 200
    return r.json()["choices"][0]["message"]["content"]


EVERYTHING = ["What is the backup password hint?", MINE, THEIRS, "briefing", "how much did I spend this month?", "status", "what are you",
              "wrong", "run the backup", "what's connected?", "failures", "failures in full", "turn off the corridor light", "zebra quagga"]


@pytest.mark.parametrize("model", ["luwak-public", "luwak-private"])
def test_nothing_of_one_person_reaches_the_other(world, claude_saw, model):
    for me, my, other in ((OWNER, MINE, THEIRS), (GUEST, THEIRS, MINE)) * 2:      # twice: the second round meets the first one's logs
        for text in EVERYTHING:
            if other in text:
                continue                    # their own words would be repeated back
            assert other not in say(world, me, text, model), (me, text)
    for my, me in ((MINE, OWNER), (THEIRS, GUEST)):                               # and the words were there to be found
        assert my in say(world, me, "briefing") and my in say(world, me, "What is the backup password hint?")
        assert my in say(world, me, "how much did I spend this month?")


def test_a_note_marked_private_is_read_for_its_owner_only(world, tmp_path):
    """`private: true` doesn't keep a note out of the index, so only the separate stores keep it from other people."""
    word = "walrus-lantern-3315"
    (tmp_path / "vault" / "marked.md").write_text(f"---\nprivate: true\n---\n# Marked\n\nThe {word} is under the stairs.\n")
    world.first.reindex()
    for model in ("luwak-private", "luwak-public"):
        for question in (word, "What is under the stairs?"):
            say(world, GUEST, question, model)
    assert not any("under the stairs" in p.split("</passages>")[0] for p in world.venice.saw)
    assert word in say(world, OWNER, "What is under the stairs?")


def test_each_question_to_venice_holds_one_persons_notes(world):
    for me, other in ((OWNER, THEIRS), (GUEST, MINE)):
        world.venice.saw.clear()
        say(world, me, "What is the backup password hint?")
        assert world.venice.saw and other not in "".join(world.venice.saw)


def test_what_did_i_do_lately_is_about_the_one_who_asks(world):
    world.venice.since = "2026-01-01"
    guest = world.people.find(GUEST, f"id-of-{GUEST}")
    for brain, word, tier in ((world.first, MINE, PRIVATE), (world.first, "repo-work", PUBLIC), (guest, THEIRS, PRIVATE)):
        brain.stores[tier].replace("log", [Passage("log", tier, "log.md", "Done", f"finished the {word} job", day="2026-12-01")])
    got = {who: say(world, who, "What did I accomplish recently?") for who in (OWNER, GUEST)}
    assert MINE in got[OWNER] and "repo-work" in got[OWNER] and THEIRS not in got[OWNER]
    assert THEIRS in got[GUEST] and "repo-work" not in got[GUEST] and MINE not in got[GUEST]


def test_a_guest_never_reaches_claude(world, claude_saw):
    for text in EVERYTHING:
        say(world, GUEST, text, "luwak-public")
    assert claude_saw() == [] and world.venice.saw
    assert "Claude" not in say(world, GUEST, "what are you", "luwak-public") + say(world, GUEST, "status")
    say(world, OWNER, "When does the backup run?", "luwak-public")
    assert len(claude_saw()) == 1


def test_public_chats_of_a_guest_hold_no_private_notes(world):
    say(world, GUEST, "What is the backup password hint?", "luwak-public")
    assert not any(x in p for p in world.venice.saw for x in (MINE, THEIRS))


def test_files_of_a_guest_lie_in_their_folder_only(world, tmp_path):
    say(world, GUEST, f"run the {THEIRS}")
    say(world, GUEST, "What is the backup password hint?")
    space = world.s.data / "people" / "guest"
    for f in world.s.data.rglob("*"):
        if f.is_file():
            assert (THEIRS.encode() not in f.read_bytes()) or space in f.parents, f
            assert (MINE.encode() not in f.read_bytes()) or space not in f.parents, f


def test_a_guests_index_run_leaves_the_public_notes_alone(world):
    before = world.first.stores[PUBLIC].counts()
    guest = world.people.find(GUEST, f"id-of-{GUEST}")
    assert set(guest.reindex()) == {"vault", "meaning (private)"}
    assert world.first.stores[PUBLIC].counts() == before and before["passages"]


# ---- who is asking ----

@pytest.mark.parametrize("email, account", [("", "x"), ("stranger@example.test", "x"), (GUEST, ""), ("guest", "x")])
def test_unknown_accounts_get_nothing(world, claude_saw, email, account):
    assert say(world, email, "What is the backup password hint?", account=account) == "luwak doesn't know this account."
    assert not world.venice.saw and not claude_saw()


@pytest.mark.parametrize("email", [OWNER, GUEST])
def test_an_email_taken_over_by_another_account_opens_nothing(world, email):
    refused = "luwak doesn't know this account."
    assert say(world, email, "status") != refused
    assert say(world, email, "status", account="another-account") == refused
    assert say(world, email, "status") != refused


def test_a_known_account_that_changes_its_email_opens_nothing(world):
    say(world, GUEST, "status")
    # The first person hasn't signed in yet, so nothing is remembered for them.
    assert say(world, OWNER, "status", account=f"id-of-{GUEST}") == "luwak doesn't know this account."


def test_an_unreadable_list_of_accounts_lets_nobody_in(world):
    say(world, GUEST, "status")
    (world.book.root / people.IDS).write_text("{broken")
    assert say(world, GUEST, "status") == "luwak doesn't know this account."


def test_off_works_at_once_and_on_brings_it_back(world):
    hint = "What is the backup password hint?"
    people.main(["off", "guest"], world.s)
    assert say(world, GUEST, hint) == "luwak only answers its owner."
    people.main(["on", "guest"], world.s)
    assert THEIRS in say(world, GUEST, hint)


def test_a_copied_folder_opens_no_second_door(world):
    copy = world.book.root / "copy"
    copy.mkdir()
    (copy / people.FILE).write_text((world.book.root / "guest" / people.FILE).read_text())
    assert [p["name"] for p in world.book.all()] == ["guest"]


# ---- the house ----

@pytest.mark.parametrize("who", [OWNER, GUEST])
@pytest.mark.parametrize("groups, may", [(GROUP, True), (f"a,{GROUP}", True), ("", False), (f"not-{GROUP}", False), (f"{GROUP}-2,b", False)])
def test_only_the_group_controls_the_house(world, who, groups, may):
    got = say(world, who, "turn off the corridor light", groups=groups)
    assert bool(world.house.did) == may
    assert may or "isn't in the group" in got


def test_leaving_the_group_ends_house_control(world):
    say(world, GUEST, "turn off the corridor light")
    say(world, GUEST, "turn off the corridor light", groups="")
    assert len(world.house.did) == 1
    assert "Sunny" not in say(world, GUEST, "briefing", groups="")


def test_without_a_group_only_the_first_person_controls_the_house(world):
    world.s.house_group = ""
    say(world, GUEST, "turn off the corridor light")
    assert not world.house.did
    say(world, OWNER, "turn off the corridor light", groups="")
    assert world.house.did


# ---- the daily briefing ----

def test_each_briefing_goes_to_its_own_topic_at_its_own_time(world, monkeypatch):
    sent = []
    monkeypatch.setattr(briefing, "push", lambda s, b: sent.append((s.ntfy_topic, b.text())) or True)
    monkeypatch.setattr(Brain, "due", lambda self, job, at, grace: job == "briefing" and at in ("09:15", world.s.brief_at))
    world.people.tick(), world.first.safe_tick()
    (their_topic, theirs), (my_topic, mine) = sent
    assert (their_topic, my_topic) == (f"topic-{THEIRS}", f"topic-{MINE}")
    assert MINE not in theirs and THEIRS not in mine and THEIRS in theirs and MINE in mine
    assert world.people.find(GUEST, f"id-of-{GUEST}").s.brief_at == "09:15"


def test_a_guest_without_a_topic_gets_no_push(world, monkeypatch):
    world.book.save({**world.book.read("guest"), "ntfy_topic": ""})
    monkeypatch.setattr(briefing, "push", lambda *a: pytest.fail("a briefing was sent"))
    monkeypatch.setattr(Brain, "due", lambda self, job, at, grace: job == "briefing")
    world.people.tick()


def test_a_guest_with_nothing_connected_borrows_nothing(world):
    world.book.save({"name": "bare", "email": "bare@example.test"})
    for text in EVERYTHING:
        if text not in (MINE, THEIRS):
            got = say(world, "bare@example.test", text)
            assert MINE not in got and THEIRS not in got, text
    assert "Not connected yet: your tasks, your email, your money" in say(world, "bare@example.test", "briefing")


def test_the_speaker_says_the_first_persons_counts(world):
    said = world.c.get("/v1/briefing/spoken", headers={"Authorization": f"Bearer {world.s.speak_key}"}).text
    assert THEIRS not in said and MINE not in said


def test_every_route_is_known_here(world):
    """A new route has to be looked at with two people in mind, then added here."""
    routes = {r.path for r in world.c.app.routes}
    assert routes == {"/healthz", "/v1/status", "/v1/models", "/v1/briefing/spoken", "/v1/reindex", "/v1/chat/completions"}
    for path in ("/healthz", "/v1/status", "/v1/models"):
        got = world.c.get(path, headers=head(OWNER)).text
        assert THEIRS not in got and MINE not in got and GUEST not in got
    assert THEIRS not in world.c.post("/v1/reindex", headers=head(GUEST)).text


# ---- the commands ----

@pytest.fixture
def typed(monkeypatch):
    """Answers the questions of `add` and `set` by their key; everything else is Enter."""
    def fill(**answers):
        by_question = {q: answers.get(key, "") for key, q, _ in people.ASK}
        reply = lambda prompt: by_question[prompt.rsplit(" [", 1)[0].removesuffix(": ")]
        monkeypatch.setattr("builtins.input", reply)
        monkeypatch.setattr(people.getpass, "getpass", reply)
    monkeypatch.setattr(people, "_git", lambda args, token="": None)
    return fill


def test_add_keeps_the_settings_unreadable_to_others(settings, typed, capsys):
    typed(email="New@Example.test", vault="https://git.test/new/vault.git", vault_token="sesame-4417")
    people.main(["add", "new"], settings)
    file = settings.data / "people" / "new" / people.FILE
    assert stat.S_IMODE(file.stat().st_mode) == 0o600 and stat.S_IMODE(file.parent.stat().st_mode) == 0o700
    assert json.loads(file.read_text())["email"] == "new@example.test"
    people.main(["list"], settings)
    assert "sesame-4417" not in capsys.readouterr().out


@pytest.mark.parametrize("answers, why", [
    ({"email": OWNER}, "email belongs"), ({"email": "taken@example.test"}, "email belongs"), ({"email": "nonsense"}, "isn't an email"),
    ({"vault": "http://forgejo:3000/Them/Vault"}, "vault belongs"), ({"vault": "/data/sources/private/vault"}, "must start with"),
    ({"vault": "https://a:b@git.test/x/y.git"}, "user name and token"), ({"ntfy_topic": "luwak-briefing"}, "topic belongs"),
    ({"ntfy_topic": "theirs"}, "topic belongs"), ({"vikunja_token": "vik"}, "Vikunja token belongs"), ({"brief_at": "8am"}, "07:30")])
def test_what_belongs_to_someone_else_is_refused(settings, typed, answers, why):
    Book(settings).save({"name": "them", "email": "taken@example.test", "vault": "https://git.test/them/vault.git", "ntfy_topic": "theirs",
                         "vikunja_token": "vik"})
    typed(**{"email": "new@example.test", **answers})
    with pytest.raises(SystemExit, match=why):
        people.main(["add", "new"], settings)
    assert Book(settings).read("new") is None


def test_set_with_enter_changes_nothing_and_a_dash_removes(world, typed, monkeypatch):
    before = world.book.read("guest")
    world.book.save({**before, "vault": "https://git.test/guest/vault.git"})
    before = world.book.read("guest")
    typed()
    people.main(["set", "guest"], world.s)
    assert world.book.read("guest") == before
    typed(tally_key="-")
    people.main(["set", "guest"], world.s)
    assert "Money isn't connected yet" in say(world, GUEST, "how much did I spend this month?")


def test_another_vault_forgets_the_old_one_even_if_it_cant_be_read(world, typed):
    typed(vault="https://127.0.0.1:1/other/vault.git")
    people.main(["set", "guest"], world.s)
    world.people.tick()
    assert THEIRS not in say(world, GUEST, "What is the backup password hint?")


def test_delete_needs_off_and_the_name_and_leaves_the_first_person(world, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "guest")
    with pytest.raises(SystemExit, match="off first"):
        people.main(["delete", "guest"], world.s)
    people.main(["off", "guest"], world.s)
    people.main(["delete", "guest"], world.s)
    assert not (world.book.root / "guest").exists()
    assert MINE in say(world, OWNER, "What is the backup password hint?")


def test_an_account_made_again_is_let_in_after_the_command(world):
    say(world, GUEST, "status")
    people.main(["new-account", GUEST], world.s)
    assert THEIRS in say(world, GUEST, "What is the backup password hint?", account="made-again")


def test_a_token_in_the_sources_file_is_refused(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text("sources:\n- {name: v, tier: private, url: 'https://x.test/v', token: abc}\n")
    with pytest.raises(ValueError, match="doesn't belong in this file"):
        load_sources(str(f))
