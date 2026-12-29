# What luwak needs from other services

Written 2026-12-23. Each section can be handed to whoever works on that service. "Read in the source" means
checked in that version's code; "seen live" means checked on the running service. Sections 1 to 4, 8, 9 and 10 have been tried on test copies, not on the real services.

Rules for all of them: one login per service, used only by luwak, with the least access that works. Secrets
are typed on grinder, never into a chat or a repo. luwak runs on grinder; it is `luwak:8000` on the `proxy`
network and port **8791** on the node.

| # | Service | What luwak needs | Needed for | By |
|---|---|---|---|---|
| 1 | Home Assistant | MCP address, non-admin login, exposed devices | House, briefing | 26 Dec |
| 2 | Vikunja | Read-only task token | Briefing | 27 Dec |
| 3 | ntfy | One topic and a write-only token | Briefing | 27 Dec |
| 4 | Open WebUI | A second connection with one custom header | All typed use | 27 Dec |
| 5 | embedding-worker | Nothing new: confirm it runs | Search by meaning | 27 Dec |
| 6 | Claude Code | A plan token | Public answers | 27 Dec |
| 7 | Venice | A key with a spending cap | Private answers | 26 Dec |
| 8 | meowmery | The vault on grinder, and a read-only token for it | Private answers | 26 Dec |
| 9 | tabbyTally | Its briefing key, and tabbyTally running on a node | Finances | 29 Dec |
| 10 | Mailbox | An app password | Email highlights | 28 Dec |
| 11 | Voice (Whisper, Piper, satellite) | One working room, and a call from Home Assistant to luwak | Voice | 29 Dec |

## 1. Home Assistant (MCP)

For the thread doing the update.

- **Version:** 2026.12.2 or later. The facts below were read in the source of 2026.12.2.
- **Integration:** *Model Context Protocol Server*, exactly one entry.
- **Address:** `POST https://homeassistant.${DOMAIN}/api/mcp/assist`, reachable from grinder. Streamable HTTP, stateless.
  luwak never uses `/api/mcp`: that one can also serve admin tools.
- **Login:** a separate **non-admin** user for luwak with a long-lived access token. The `assist` address is the only one
  that doesn't require an admin, so "Require an administrator account" can stay on. The docs describe only OAuth, but a long-lived token works too.
- **Exposed to voice assistants:** this list is the real permission. Expose only:
  - the lights in Bedroom, Corridor, PC Room, Foyer and Living Room
  - Tingu (vacuum)
  - `script.tingu_clean_room`, with its field descriptions filled in (fields: `area`, `runs`, `work_mode`, `fan_speed`)
  - one weather entity
  - not exposed: cameras, locks, switches that power equipment, anything else
- **Seen live on 2026-12-23 through the owner's existing connection:** the lights and Tingu show up; the script and a
  weather entity do not. The Bedroom, Corridor and PC Room bulbs were `unavailable`. "Turn off the bedroom light" is a
  finish check, so the Bedroom bulb has to respond.
- **Not to expose, though it is today:** the floodlight on the Living Room camera. "Turn on the living room lights" would
  switch it on too.
- **Tools luwak will call, and no others:** `HassTurnOn`, `HassTurnOff`, `HassLightSet` (lights only), `HassVacuumStart`,
  `HassVacuumReturnToBase`, `tingu_clean_room`, `GetLiveContext`. Not `HassVacuumCleanArea`: Tingu rejects it.
  2026.12 lists them with the integration in front, such as `light__HassLightSet`. luwak accepts both forms.
- **luwak's settings:** `LUWAK_HASS_URL` is `https://homeassistant.${DOMAIN}`, without a path. `LUWAK_HASS_TOKEN` is typed on grinder.
- **Tried on 2026-12-23** against a throwaway Home Assistant 2026.12.2 with made-up devices: a non-admin's long-lived token
  works on this address and gets 403 on `/api/mcp`. The real house hasn't been tried.
- **Done when**, from grinder with luwak's token:
  1. `tools/list` includes those names;
  2. the same token on `/api/mcp` gets 403;
  3. `GetLiveContext` shows the lights, Tingu and the weather.

## 2. Vikunja

- **Address:** `https://vikunja.${DOMAIN}/api/v2/tasks`. The fleet pins 2.8.0; read in that version's source.
- **Token:** made by the owner in Settings → API tokens, with one permission: **Tasks → Read all**. No write, no projects.
- **Call:** `GET /api/v2/tasks?filter=done = false&page=1&per_page=50`. luwak reads `items[].title`, `due_date`, `done`
  and `total_pages`.
- **Done when:** that call returns 200, and a `POST` to `/api/v2/projects/<id>/tasks` with the same token is refused. Both held on a test copy of 2.8.0.

## 3. ntfy

- **Topic:** `luwak-briefing`. **User:** `luwak`, write-only on that topic, with a token.
- Made by the fleet since purrbrews-containers PR 221 (2026-12-28): sieve's ntfy setup makes luwak's account and token
  next to Gatus's, and `scripts/update-fleet.sh` carries the token to grinder's `LUWAK_NTFY_TOKEN`. Nothing is typed;
  don't also add luwak to `NTFY_EXTRA_*` (if it's there, the fleet leaves its own out).
- The phone subscribes to the topic as the existing admin user.
- **Done when:** the token can publish to `luwak-briefing`, gets 403 on `purrbrews-alerts`, and can't read either. All held on a test copy of 2.38.1.

- **Each other person** has a topic of their own, hard to guess, that luwak's user may write and only they may read.

## 4. Open WebUI

- **A second OpenAI-type connection:** URL `http://luwak:8000/v1`, key `LUWAK_API_KEY`.
- **One custom header on that connection only:** `X-OpenWebUI-User-Email: {{USER_EMAIL}}`. luwak answers nobody
  without it. Set this way, no other connection receives the address (read in the source of v0.13.4).
- **Two more headers once there is more than one person:** `X-OpenWebUI-User-Id: {{USER_ID}}` and `X-OpenWebUI-User-Groups: {{USER_GROUPS}}`
  (both read in the source of v0.14.3). luwak refuses people it added when the id is missing. The groups decide who controls the house, if
  `LUWAK_HOUSE_GROUP` is set, so add the header first. A group from the sign-in service reaches Open WebUI when the person signs in, so someone
  taken out of it keeps the house until they next sign in.
- Set it in the admin page: Open WebUI keeps connections in its database, so environment values may be ignored after the first start.
- **Turn off** every task under Settings → Admin → Interface → Generation: titles, tags, follow-ups, autocomplete, retrieval and web
  search queries. They send the chat, private answers included, to the task model. Never give them another model: LiteLLM's
  is a cloud model. Left on "Current Model" they reach luwak, which answers with an empty result.
- **One chat, one model.** Changing the model inside a chat sends that model the whole chat so far. luwak looks at the
  earlier ones only for house commands, on its own, and sends none to a model; LiteLLM's model would read them. Start a new chat after private answers.
- **Done when:** `luwak-public` appears in the model list for the owner, and another account gets "luwak only answers its owner."
  Both held on a test copy of 0.13.4 on 2026-12-24, with the header set as above.

## 5. embedding-worker

- Existing service on grinder: `POST http://embedding-worker:8000/embed` with `{"texts": [...]}`, answering `{"embeddings": [[…384 numbers…]]}`.
- **Done when:** `/health` answers `ok` from a container on the `proxy` network. Without it luwak still searches, by words only.

## 6. Claude Code

- The owner runs `claude setup-token` and types the result on grinder as `CLAUDE_CODE_OAUTH_TOKEN`.
- It uses his own plan, so it answers only him. People added on the node are answered by Venice in both models.
- luwak starts it with no tools, no MCP servers and no other secret.

## 7. Venice

- An API key for inference only, with a spending cap: `LUWAK_VENICE_KEY`.
- The same key pays for web searches and opened pages (`/augment/search`, `/augment/scrape`): $0.01 each, at most five for a question
  ([Venice's guide](https://docs.venice.ai/guides/tools/web-retrieval), read on 2026-12-28). luwak asks for Exa, which Venice lists as
  keeping nothing. Both are marked experimental, so they may change; if they fail, luwak answers from the notes and says so.
- `LUWAK_VENICE_MODEL` (default `z-ai-glm-5-4`) must be a model that `GET /models` lists with `model_spec.privacy: "private"`. luwak checks this
  before the first question after each start and once a day, and sends nothing otherwise.
- Venice says it keeps no prompts or answers of its private models, only details such as the time, the model and the size
  ([its privacy page](https://docs.venice.ai/overview/privacy), read on 2026-12-23).

## 8. The vault (Forgejo and meowmery)

Forgejo on grinder holds the vault. meowmery adds new notes to it. luwak only reads it, straight from Forgejo.

- **luwak needs:** a Forgejo user of its own, not an admin, added to the vault with **Read** only, and a token of that user
  with the scope `read:repository`. It goes into luwak's settings as `VAULT_TOKEN`, typed on the node.
- **Address:** `http://forgejo:3000/<owner>/vault.git`, on the node's own Docker network.
- **Notes to hold back** carry `local_only: true`; luwak never reads those. `private: true`, which meowmery's Private switch sets,
  keeps a note from Claude: only `luwak-private` reads it, through Venice's private model.
- **Left out by the example settings:** `from-repo/`, which repeats the public repos. Every other folder is read, a diary included.
- **Done when:** luwak can fetch the vault, and a push with its token is refused. This held on a test Gitea 28.5.0, the
  project Forgejo came from, with a made-up vault.

## 9. tabbyTally

Built in [tabbyTally PR 5](https://github.com/purrMonster/tabbyTally/pull/5); every other page of it still needs a person's sign-in.

- **`GET /api/briefing`** with `Authorization: Bearer <key>`.
- **The key:** belongs to one person, sees only what that person sees, is stored as a hash, can be revoked, and works on
  this endpoint only. Every other endpoint must refuse it.
- **Answer** (whole paise, dates as `YYYY-MM-DD`, `null` when not known):

```json
{
  "as_of": "2026-12-29",
  "mail_fresh": true,
  "balance": {"now": 0, "lowest": 0, "lowest_on": "2027-01-05"},
  "spent": {"yesterday": 0, "week": 0, "month": 0},
  "due": [{"name": "string", "paise": 0, "on": "2026-12-31"}],
  "limits": [{"name": "string", "paise": 0, "spent": 0, "every": "month"}],
  "needs_look": 0
}
```

- `due` covers the next 7 days and anything late; money coming in is left out. `every` is `week`, `month` or `year`, and
  `spent` is for that period. `mail_fresh` is `null` when no mailbox is connected.
- `needs_look` is a count only: no payees, account numbers, email text or references.
- **Make the key** where tabbyTally runs: `people.sh briefing-key NAME`. It is shown once. Put it in `LUWAK_TALLY_KEY`.
- **Address:** `LUWAK_TALLY_URL` is `http://tabbytally:8790` in the fleet, where both run on grinder. tabbyTally refuses requests
  under a name it doesn't know; the fleet's stack tells it this one.
- **What it shows:** the balance and its lowest point, spending, what is due, limits that are 80% spent, and how many bank
  emails need a look. Spoken, only how many payments or dates are coming up.
- **In the chat:** "how much did I spend this month?", "what's my balance?", "which bills are due?" and "what are my limits?" are
  answered from the same numbers, without a model. A category, a shop or last month isn't in them, and luwak says so. Chat only:
  amounts are never spoken (owner, 2026-12-24).
- **Also:** a published 0.1.0 image, a stack on a node, and a real mailbox connected.
- **Done when:** the key gets 200 on `/api/briefing` and 401 on `/api/entries`, and the numbers match the web page.

## 10. Mailbox

- IMAP over TLS: host, port 993, username, and an **app password** made for luwak.
- An app password usually allows everything on the mailbox. luwak keeps it read-only in code: it opens folders read-only,
  fetches with `BODY.PEEK`, and has no code to send, move, delete or mark.
- **Also needed from the owner:** the folders to read (default: Inbox) and the senders that always matter.
- **What it shows:** how many are unread from the last 3 days, then unread mail from those senders and anything flagged. Sender
  names can be forged; luwak compares the address, which is harder to forge but not impossible.
- **Done when:** the unread count is the same before and after a briefing. This held on a test Dovecot 2.4.5 server.

## 11. Voice

- **One room first**, as in the fleet's `docs/voice.md`: Whisper (10300), Piper (10200) and the satellite (6053) on that
  room's ThinkCentre, open to cellar only. It needs a USB speaker and a microphone.
- Home Assistant's pipeline for the room uses the built-in **Home Assistant** agent, that node's Whisper and that node's Piper.
  No cloud agent on any pipeline with a microphone.
- **From Home Assistant to luwak:** cellar may reach grinder's port 8791, and nothing else new may. The call is
  `GET /v1/briefing/spoken` with its own key, answering `{"speech": "…"}` with counts only. Built; the key is `LUWAK_SPEAK_KEY`.
- The two Home Assistant files (sentences, and the call) are in the fleet repo, `stacks/home/homeassistant/luwak-voice`.
  Home Assistant waits 25 seconds. luwak answers after 18 at most and names any service that was too slow.
- **Done when:** "turn off the bedroom light" and "brief me" both work by voice with the internet unplugged.
