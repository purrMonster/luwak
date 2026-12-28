# luwak

A personal assistant for one person, or a few who each get a space of their own: ask your own notes a question and get an answer with its source, or
"That's not in your notes."

**State on 2026-12-24:** 0.2.2 runs on the owner's node. Web search (0.3.2, 2026-12-28) hasn't been tried with a real Venice key. Answers from public and private notes, lights by chat and the spoken briefing
have worked there. The push to the phone, email highlights and room cleaning are tested on copies only.

## How it works

luwak appears in Open WebUI as two models. You pick the model, so you pick the privacy level.

| Model | Reads | Answered by |
|---|---|---|
| `luwak-public` | The public repos | Claude Code, on the owner's plan |
| `luwak-private` | The vault, the public repos and, when a question needs it, the web | A Venice model that Venice lists as private |

Notes are cut into passages by heading, kept in one SQLite file per privacy level, and searched by words and by
meaning. An answer that cites no passage is replaced by "That's not in your notes."

In `luwak-private` the model is told to connect notes, draw conclusions and say which ones are its own. It thinks as hard as it can, so an
answer can take a minute or more.

Before it reads a note, the model turns the question into several searches in the words your notes would use, and works out which days it is
about. "What did I accomplish recently?" then reads everything dated in the last 14 days, from every project in turn. A date counts when it stands in
a heading, the file's name or the note's properties.

If a question needs the web, luwak searches first, reads the pages beside your notes, lists the pages as
sources and ends with what it searched for. Paste an address to have that page read. "Search the web for…" asks for it,
"only my notes" or "don't search the web" rules it out.

## Rules held in code

`tests/test_privacy.py` checks each of these:

- Private text never reaches Claude. The two indexes are separate, and each model refuses passages it may not read.
- Nothing falls back from private to public. If Venice can't confirm that its model is private, nothing is sent. It is asked
  again every day.
- A source without a clear privacy level, or a public folder that overlaps a private one, stops luwak from starting.
- Notes marked `private: true` are read by `luwak-private` only. Notes marked `local_only: true`, and folders named `_noai`, are never read.
- House commands, briefing requests and questions about your money never reach a model. Earlier messages in a chat aren't sent either.
- "Turn them on again" works right after a house command in the same chat. If it isn't clear what "them" is, nothing is changed.
  Questions still stand alone, so ask each one in full.
- "Which model are you?" and "status" are answered by luwak itself.
- luwak writes down what it couldn't do, for 90 days, in its own data folder and nowhere else. Say "failures" for the list, "that's
  wrong" after a bad answer to add it, and "forget the failures" to empty it. Messages from private chats are listed without their
  words. "Failures in full" shows them, in a `luwak-private` chat only.
- Pictures, HTML and code blocks a page would run are made plain text in private answers. Otherwise a note with
  hidden instructions could send other notes away inside a picture's address.
- A web search never holds a line from a note. Its words are chosen before the notes are searched, by the private model, from your question
  alone. So the words of a question can reach a search engine, through Venice and without your name. Venice's own search inside a chat stays off, because it would
  read the notes.
- A web address in a private answer is removed unless it stood word for word in your question, a note or a page. Otherwise a page
  with hidden instructions could get a note put inside a link for you to click.
- With the private half off, luwak deletes its own copy of the vault and its index. The vault itself is never written to.
- Only the owner's Open WebUI account gets answers, and those of [people added on the node](#more-than-one-person). `tests/test_people.py` gives two
  people a secret word each, in every note and connection, and fails if one shows up at the other.

## Run the tests

```bash
uv venv && uv pip install -e '.[dev]'
.venv/bin/pytest
```

They need no network and no keys.

## Run it

Copy `config/sources.example.yaml` to `config/sources.yaml`, then:

```bash
docker build -t luwak .
docker run -d --name luwak --read-only --tmpfs /tmp -p 8791:8000 \
  -v luwak-data:/data -v ./config:/config:ro --env-file .env luwak
```

| Setting | Needed | Meaning |
|---|---|---|
| `LUWAK_API_KEY` | yes | What Open WebUI signs in with; 24 characters or more |
| `LUWAK_OWNERS` | yes | The email of the owner's Open WebUI account. Several emails are one person with several accounts, never several people: they all see the owner's things. List only emails that have an account |
| `LUWAK_HOUSE_GROUP` | no | Only accounts in this Open WebUI group control the house, the owner included. Blank: the owner only |
| `CLAUDE_CODE_OAUTH_TOKEN` | for public answers | From `claude setup-token` |
| `LUWAK_VENICE_KEY` | for private answers | Without it, the private half is off |
| `LUWAK_VENICE_MODEL` | no | Default `z-ai-glm-5-4`; must be one that Venice lists as private |
| `LUWAK_VENICE_EFFORT` | no | How hard it thinks: `low`, `medium`, `high`, `xhigh` or `max` (default). A level the model doesn't have becomes the next lower one |
| `LUWAK_WEB` | no | `auto` (default) searches when a question needs it, `ask` only when you say so or paste an address, `off` never |
| `LUWAK_WEB_DAILY` | no | Questions a day that may use the web, default 50. Each costs up to $0.05 for searches and pages |
| `LUWAK_EMBED_URL` | no | Embedding service; without it, search is by words only |
| `LUWAK_CLAUDE_MODEL` | no | Default `sonnet` |
| `LUWAK_CLAUDE_DAILY`, `LUWAK_VENICE_DAILY` | no | Questions a day, default 100 each |
| `LUWAK_HASS_URL`, `LUWAK_HASS_TOKEN` | for house control | Home Assistant's address without a path, and the token of a non-admin user |
| `LUWAK_VIKUNJA_URL`, `LUWAK_VIKUNJA_TOKEN` | for tasks in the briefing | Vikunja's address, and a token that can only read tasks |
| `LUWAK_NTFY_URL`, `LUWAK_NTFY_TOKEN`, `LUWAK_NTFY_TOPIC` | for the daily push | Topic default `luwak-briefing` |
| `LUWAK_BRIEF_AT` | no | When the briefing is sent, default 08:00; up to four hours late after a power cut |
| `LUWAK_MAIL_HOST`, `LUWAK_MAIL_USER`, `LUWAK_MAIL_PASSWORD` | for email highlights | IMAP over TLS, with an app password; port 993 unless `LUWAK_MAIL_PORT` says otherwise |
| `LUWAK_MAIL_SENDERS` | no | Who always matters: addresses, or whole domains as `@example.org`, with commas between |
| `LUWAK_MAIL_FOLDERS` | no | Default `INBOX`; commas between |
| `LUWAK_TALLY_URL`, `LUWAK_TALLY_KEY` | for money lines | tabbyTally's address (on the same node `http://tabbytally:8790`), and the key from its `people.sh briefing-key` |
| `LUWAK_SPEAK_KEY` | for voice | Opens `/v1/briefing/spoken` and nothing else; 24 characters or more |
| `LUWAK_INDEX_AT` | no | When the notes are read again, default 03:30 |
| `TZ` | no | Default UTC |

## More than one person

The owner stays in the settings above, and their data stays where it is. Others are added on the node, never in a file in Git:

```bash
docker exec -it luwak python -m luwak.people add <name>    # asks for their email, vault, tokens and briefing time
docker exec -it luwak python -m luwak.people set <name>    # change something; Enter keeps, - removes
docker exec luwak python -m luwak.people list
docker exec luwak python -m luwak.people off <name>        # works at once and deletes nothing; `on` undoes it
docker exec -it luwak python -m luwak.people delete <name> # their settings and luwak's copy of their notes; their vault stays
```

Only the email is required. What is left blank is off for them; nothing of the owner's is used instead.

| Their own | Shared with everyone |
|---|---|
| Vault and its index, failure log, daily limits | The public repos and their index |
| Tasks, email, money | The Venice key, so all questions are on one bill |
| Briefing: contents, time and ntfy topic | The house, for members of `LUWAK_HOUSE_GROUP` |

- Both models answer them through Venice. Claude runs on the owner's own plan, which is for one person.
- Open WebUI has to send the account's id and groups too ([Open WebUI](docs/INTEGRATIONS.md#4-open-webui)). Without the id, nobody but the owner is answered.
- The first account seen with an email keeps it, so someone who later takes over that email gets nothing. If an account was really made again:
  `docker exec luwak python -m luwak.people new-account <email>`.
- The spoken briefing is the owner's: a speaker can't tell who asks.
- Whoever runs the node can read everything on it. This keeps people apart in the app, not from the node's administrator.

What luwak needs from the other services: [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## How this was built

Claude Code wrote nearly all of luwak from my specs, including the privacy tests; I reviewed and merged every pull request, so the rules above are ones I chose and checked.
