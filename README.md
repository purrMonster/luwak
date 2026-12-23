# luwak

A personal assistant for one person: ask your own notes a question and get an answer with its source, or
"That's not in your notes."

**State on 2026-12-23:** the core and house control work and are tested. The briefing, email, finances and voice aren't
built yet. Nothing is deployed.

## How it works

luwak appears in Open WebUI as two models. You pick the model, so you pick the privacy level.

| Model | Reads | Answered by |
|---|---|---|
| `luwak-public` | The public repos | Claude Code, on the owner's plan |
| `luwak-private` | The vault, and the public repos | A Venice model that Venice lists as private |

Notes are cut into passages by heading, kept in one SQLite file per privacy level, and searched by words and by
meaning. An answer that cites no passage is replaced by "That's not in your notes."

## Rules held in code

`tests/test_privacy.py` checks each of these:

- Private text never reaches Claude. The two indexes are separate, and each model refuses passages it may not read.
- Nothing falls back from private to public. If Venice can't confirm that its model is private, nothing is sent.
- A source without a clear privacy level, or a public folder that overlaps a private one, stops luwak from starting.
- Notes marked `private: true` or `local_only: true` are never read.
- House commands and briefing requests never reach a model. Earlier messages in a chat aren't sent either.
- Only the owner's Open WebUI account gets answers.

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
| `LUWAK_OWNERS` | yes | The email of the Open WebUI account that may use luwak |
| `CLAUDE_CODE_OAUTH_TOKEN` | for public answers | From `claude setup-token` |
| `LUWAK_VENICE_KEY`, `LUWAK_VENICE_MODEL` | for private answers | Without both, the private half is off |
| `LUWAK_EMBED_URL` | no | Embedding service; without it, search is by words only |
| `LUWAK_CLAUDE_MODEL` | no | Default `sonnet` |
| `LUWAK_CLAUDE_DAILY`, `LUWAK_VENICE_DAILY` | no | Questions a day, default 100 each |
| `LUWAK_HASS_URL`, `LUWAK_HASS_TOKEN` | for house control | Home Assistant's address without a path, and the token of a non-admin user |
| `LUWAK_INDEX_AT` | no | When the notes are read again, default 03:30 |
| `TZ` | no | Default UTC |

What luwak needs from the other services: [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).
