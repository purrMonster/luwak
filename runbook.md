# luwak runbook

## Backlog
- [ ] Task 2: public answers, scores beside Vault Cortex. Questions approved, search by words scored both ways; the rest is one command on grinder (`eval/README.md`)
- [x] Task 3: meowmery running again on a local node, with its vault: up on grinder, and the restored vault answers questions (owner, 2026-12-24)
- [x] Task 4: private answers through Venice: seen in the owner's chat, 2026-12-24
- [x] Task 5: typed house control through Home Assistant's MCP server: a real light off, and on at full brightness (owner's chat, 2026-12-24)
- [x] Task 6: basic briefing: built, and spoken in the PC Room (owner, 2026-12-24)
- [ ] The 08:00 briefing on the phone: a read-only Vikunja token and the ntfy login, then one real push (owner)
- [x] Task 7: grinder stack: 0.2.0 healthy on 2026-12-24, 0.2.2 since the same day
- [x] Task 8: email highlights: built
- [ ] Email highlights with a real mailbox: an app password (owner)
- [x] Task 9: finances in the briefing: luwak's key opens tabbyTally's numbers and nothing else, `[200, 401]` (owner, 2026-12-24)
- [ ] The money lines seen with real numbers, once tabbyTally has read the mailbox (owner)
- [x] Task 10: voice: "brief me" answers in the PC Room (owner, 2026-12-24)
- [ ] The spoken briefing said that it couldn't check something, heard as "emails" though no mailbox is set. Find out what: "brief me" in the chat names it
- [ ] Task 11: scores on the 20 public questions, on grinder, and on 10 private ones the owner writes
- [ ] Tingu cleaning a real room, by chat and by voice
- [ ] Web search and the new default model with a real Venice key, on grinder
- [ ] A second person on grinder: their chat, their briefing, and the house refused outside the group (owner)
- [ ] Release workflow, AGENTS.md (owner approves instruction files), licence (owner decides)

---

## 2026-12-28 — 0.4.0: more than one person, each in a space of their own

**Why.** The owner asked that luwak takes several accounts "with user isolation as well", and that only one group may control the house.

**What.**
- `luwak/people.py`: people are added on the node. Each has a folder under `/data/people/` with their settings, index, failure log and limits,
  and a `Brain` that knows this folder only. The owner's settings and data don't move.
- One function (`asking` in `app.py`) decides who is asking, from the email and the account id. An unknown account gets nothing.
- Shared: the public index, Venice, the house. Others never reach Claude, on the owner's decision and because the plan is for one person.
- `LUWAK_HOUSE_GROUP`: who may control the house. It applies to the owner too, so the groups header must be in place first.
- "What did I do lately?" leaves the public repos out for others, since those tell what the owner did.

**Checked.** 410 tests with stand-ins, among them two people with secret words in every note and connection.

**Not checked.** The real Open WebUI headers, Forgejo, Venice, ntfy and grinder.

**Undo.** Pin the version before. It doesn't read `/data/people/` and finds the owner's data where it was. Take `LUWAK_HOUSE_GROUP` out.

**Next.** The owner merges 0.3.2, then this, and tags `v0.4.0`; the fleet settings follow.

— Claude

## 2026-12-28 — 0.3.2: the private half can use the web, thinks harder, and has a stronger default model

**Why.** The owner asked that Venice can browse the internet and make deeper inferences, and for a more powerful default model.

**What.**
- `luwak/web.py`: up to three searches for a question, and up to two addresses the owner typed, through Venice's search. Pages are
  passages like notes, with their address as the source. Only in `luwak-private`; Claude's half is unchanged.
- The model that chooses the searches sees the question and nothing else, before the notes are searched. Venice's own search inside a chat
  (`enable_web_search`) was not used: it would make its searches from a message that holds the notes.
- The owner asked "What did I accomplish recently?" and got "That's not in your notes" (2026-12-28). Its words are in no note that answers it, and
  luwak didn't know when anything was written. Now the same first step also turns the question into up to five searches in the words
  a note would use, and into days. Passages carry the date of their heading, file name or properties. A question about a time reads up to
  30 passages from those days: the start of every entry first, files in turn. Other questions read up to 24, before 10.
- Notes marked `private: true` are now read, in private sources only (owner, 2026-12-28: "read all notes"). Claude's half still skips them, and
  `local_only: true` and `_noai/` are still read nowhere, because Venice is not local.
- The size of the passages is unchanged. It wasn't the cause, and changing it would mean new vectors for every note.
- New instructions for Venice: connect notes, conclude, name its own conclusions, judge what matters most, up to 400 words.
  Thinking is set to the most the model offers. The rule that an answer must cite something stays.
- Addresses a model makes up are removed from private answers, since web pages can now try to steer it.
- Default model `z-ai-glm-5-4`. Before, there was none, so a key without a model now switches the private half on.

**Why GLM-5.4.** Venice's own list and Artificial Analysis, 2026-12-28. Seconds are the time to the first word of an answer.

| Private model | Intelligence Index | Seconds | $ per million tokens, in / out |
|---|---|---|---|
| Kimi K3.1 Pro (max) | 43 | 149 to 164 | 2.00 / 10.00 |
| Qwen 4 Max | 39 | 78 | 1.88 / 5.63 |
| GLM-5.4 (max) | 37 | 30 to 35 | 1.40 / 4.40 |
| Grok 4.7 (xhigh) | 34 | 55 | 2.27 / 6.80 |

Kimi scores highest but can run past the 300 seconds that Open WebUI waits. The times are from the makers' own services, not Venice's.

**On grinder.** The stack passes a `LUWAK_VENICE_MODEL` set by the owner, which wins over the default. Empty it to get the default. `LUWAK_WEB`,
`LUWAK_WEB_DAILY` and `LUWAK_VENICE_EFFORT` aren't in the stack yet; without them the defaults apply, so the web is on.

**Tried.** On four of the real public repos, without a model: 14 to 28 December gave 30 passages from 12 files in four projects, all of them
releases, finished work and project cards. The index gets its dates at the first read after the update, without new vectors.

**Not checked.** No real Venice answer, search or opened page: there is no key here. The requests follow Venice's published guide.

**Undo.** `LUWAK_WEB=off` for the web, or pin the version before. No data changes.

**Next.** The owner merges and tags `v0.3.2`; then the pin moves in the fleet repo.

— Claude

## 2026-12-24 — 0.3.1: money questions in the chat

**Why.** The owner asked how to get "how much did I spend this month?" answered. It was only a line in the briefing; asked directly,
it went to the notes.

**What.**
- Spending yesterday, this week and this month, the balance, what is due, and limits, from tabbyTally's `/api/briefing`. No model.
  "And yesterday?" works after a spending question.
- Another month, a category or a shop isn't in those numbers. luwak says that first, then shows what it has.
- If bank emails wait for a look or weren't read lately, the answer says so, because the sum may be too low.
- Chat only. The owner decided that amounts are never spoken; the speaking key still opens the spoken briefing and nothing else.
- Questions that can't be answered go in the failure log as private, without any amount.

**Version.** The `v0.3.0` tag was made before this was merged, so its image holds 0.2.2's code; don't pin it. A tag that doesn't match the
version in the code now fails the tests, and then nothing is published.

**Not checked.** Tried with made-up numbers, not with the running tabbyTally.

**Later, if wanted.** tabbyTally's assistant access (`GET /api/v1/totals`, `/api/v1/compare`) has any dates and sums by category. It needs a
"Totals only" key from Settings, Assistants, which ends after at most a year, one new luwak setting, and code that turns the question into dates and a category.

**Undo.** Pin 0.2.2 again. No data changes.

## 2026-12-24 — 0.2.2: a failure log, and a second round of follow-ups

**Why.** In the owner's chat with 0.2.1, "on again at full brightness" went to the notes, that miss made luwak forget the corridor, and
"coridoor" was only refused. The owner then asked for a log of all failures, to fix them from a report.

**What.**
- A follow-up needs no verb. A message that got nothing done doesn't end the search for "them"; a question still does.
- A misspelt room is offered: `Did you mean "…"?`, and "yes" does it. It isn't just taken, because the owner may mean something luwak
  doesn't know. "Yes" counts only after an answer that is nothing but that offer, so no text from a note can stand in for one.
- `failures.jsonl` in the data folder: commands not carried out, orders refused, nothing found, model errors, failed parts of the
  briefing, sources that didn't update, errors inside luwak, and answers the owner calls wrong. The report leaves out the words of
  private chats, house commands excepted, unless asked "in full" in a private chat. A briefing's contents are never written down.
- On the node: `sudo docker exec luwak python -m luwak.failures`, with `--full` for all words.

**Limits.** luwak can't tell that a confident answer is wrong. The owner has to say so.

**Next.** It can wait for the next release (`v0.2.2`).

— Claude

## 2026-12-24 — 0.2.1: follow-ups for the house

**Why.** 0.2.0 runs on grinder. In the owner's first real chat the notes, Venice and a real light worked, but "turn them on again at
full brightness" was searched in the notes and got a long, wrong answer. So did "run the command" and "which model are you?".

**What.** A command without a name takes its lights, or Tingu, from the house command just before it. A message about something else
ends that, and so does a command that wasn't understood. Earlier messages are read by the house code only. No model sees them.
Orders luwak can't carry out are refused instead of searched. "Which model are you?" and "status" have their own answers.

**Verified.** 205 tests, and the same chat against a throwaway Home Assistant 2026.12.2 with made-up lights.

**Not done.** Follow-up questions ("and on which port?"). They would send earlier messages to a model, and a chat can hold private ones.

**Next.** The owner merges and tags `v0.2.1`. Then the pin in the fleet repo moves.

— Claude

## 2026-12-24 — 0.2.0 behind the real Open WebUI

**Verified.** Open WebUI 0.13.4, the version grinder pins, with two made-up accounts and luwak 0.2.0 in a container set up like the
grinder stack. The owner got an answer with its source, the briefing, and streaming; the other account was refused. Open WebUI's
own title and tag requests reached no model. A stand-in played Claude, so no real answer has been seen yet.

**Also changed.** The briefing asks its services at the same time and stops waiting: after 18 seconds when spoken, because Home
Assistant gives up at 25, and after 60 otherwise. Before, one dead service could use up the whole wait.

**A second read of the joined code found bugs, each reproduced and now tested.**
- One mistyped date in a note's properties (`date: 2026-02-30`) stopped the index and the clock, so no briefing ever came.
- One malformed mail header, which any stranger can send, stopped the whole briefing.
- An unexpected error wrote its full text to the log, which could quote a note or a mail. Now only its kind and the line in the code.
- A chat with a file attached got `{}` as its answer. Open WebUI wraps such a question like its own title requests.
- A lock file left by a power cut would have stopped a source from updating until someone removed it.
- A briefing above ntfy's 4,096 bytes would have arrived as a file.

**Next.** The owner merges and tags `v0.2.0`. Then the pin in the fleet repo moves from 0.1.0.

— Claude

## 2026-12-24 — Money lines from tabbyTally

**Done.** The briefing has a Money part: the balance and its lowest point ahead, spending, what is due or late, limits nearly
used up, and bank emails that need a look. Spoken, it says only how many payments or dates are coming up. It stays off until
`LUWAK_TALLY_URL` and `LUWAK_TALLY_KEY` are set.

**Decided.**
- tabbyTally does the sums. luwak only words them, and shows nothing if the answer isn't what it expects.
- A limit gets a line from 80% on, so quiet ones don't fill the phone.
- Amounts do go into the push to the phone, over the owner's own ntfy. To keep them out, leave the two settings empty.

**Verified.** Unit tests, and the real tabbyTally image with made-up data: see the pull request.

**Not checked.** A tabbyTally that reads a real mailbox.

**Next.** tabbyTally PR 5 merged and tagged `v0.1.0`, its stack on grinder, then the key.

— Claude

## 2026-12-24 — Vault Cortex on the same questions, words only

**Measured.** Right file in the top 5: luwak 14 of 15; Vault Cortex 8 of 15 as written and 11 of 15 with key words only. The same
files and questions, both without search by meaning. That is not Vault Cortex at its best: see `eval/README.md`.

**Done.** `eval/on-node.sh` runs the full comparison on grinder with one command, in a temporary container.

**Not checked.** Anything by meaning, and the script on grinder itself. It was rehearsed in a sandbox, where the models can't
be downloaded.

— Claude

## 2026-12-23 — The private half, tried end to end with a made-up vault

**Done.** Most of it existed. This closes what was still open:
- **A private answer can't make the browser send notes away.** A note can hold text copied from anywhere, and that text can talk
  a model into writing a picture whose address contains other notes. Pictures become links, HTML stays text, and code blocks
  lose their language, because Open WebUI runs some of them.
- Venice is asked every day, not only once per start, whether its model is still private.
- Switched off means gone: luwak deletes its copy of the vault and the private index at the next start.
- The Forgejo token isn't sent on if the address redirects, and a changed vault address takes effect.
- **A leak in our own instructions.** `docs/INTEGRATIONS.md` allowed another model for Open WebUI's titles and tags. That would
  have sent private answers to a cloud model. It now says to turn them off.

**Verified.** luwak against a real Git server (Gitea 28.5.0) with a private made-up vault and a read-only user, a stand-in for
Venice and one for Claude. The private question was answered from the vault; Claude was sent none of it. Notes marked private,
the journal and `from-repo/` weren't sent anywhere. A model listed as anonymized got nothing. The token was refused
when it pushed, and was in no file or log. Each new test fails without its change.

**Not checked.** A real Venice answer, Forgejo itself (its registry refuses this machine), the real vault, Open WebUI.

**Next.** The settings for grinder are in the fleet repo. The owner's 10 private questions are still needed for a score.

— Claude

## 2026-12-23 — Email highlights

**Done.** The briefing shows how much mail is unread from the last three days, and lists unread mail from senders the owner
names and anything flagged. Spoken, it gives a count only. It stays off until the mailbox settings are in.

**Decided.** Rules, not a model. Folders are opened read-only and only headers are fetched. Nothing is stored or logged.
Subjects lose links and formatting, because strangers write them and the phone shows Markdown.

**Verified.** Against a throwaway Dovecot 2.4.5 with ten made-up mails in two folders: the right ones were picked, nothing was
marked as read, and a self-signed certificate was refused.

**Not checked.** The owner's real mailbox and provider.

**Next.** The mailbox, app password and senders come from the owner.

— Claude

## 2026-12-23 — The basic briefing (0.2.0)

**Done.** "Briefing" in the chat, a push to the phone at 08:00, and a spoken form with counts only. It has overdue and due tasks,
the weather, lights that don't respond, and active projects gone quiet. No model is involved.

**Decided.**
- If something can't be checked, the briefing says so. It never shows "no tasks" because Vikunja was down.
- A failed push is tried again every five minutes, for about an hour.
- A project counts as quiet after a week without a commit or a dated note on its card. The cards alone lag behind the work.
- Cards are read from public sources only, so nothing from the vault goes into the push.
- The spoken form has its own key, which opens nothing else.

**Verified.** Against throwaway copies of Vikunja 2.8.0 (75 tasks, two pages) and ntfy 2.38.1: the right tasks showed, the push
arrived, and neither token could do more than its job.

**Not checked.** The real services, and a weather entity from a real Home Assistant.

**Next.** The owner merges and tags `v0.2.0`; then the grinder stack gets the new settings.

— Claude

## 2026-12-23 — House control

**Done.** Lights and Tingu by typing in Open WebUI, through Home Assistant's MCP server. No model is involved. It stays off
until `LUWAK_HASS_URL` and `LUWAK_HASS_TOKEN` are set.

**Decided.**
- If any word of a command isn't understood, nothing changes. "Turn off the lights except the bedroom" would otherwise turn
  off every light.
- After switching lights, luwak reads their state again and reports that. For Tingu it only says what it asked for.
- `HassTurnOff` also unlocks doors, so luwak refuses to send it for anything but lights.
- One call per light, because a bulb that can't be reached could fail its whole room.
- Not done: pausing Tingu, mopping, timers, "brighter" without a number.

**Verified.** 19 commands against a throwaway Home Assistant 2026.12.2 with made-up lights, vacuum and lock, using a non-admin
token. The right device changed each time and the lock never did. The unit tests use a stand-in.

**Not checked.** The real house, its bulbs and the real `tingu_clean_room` script.

**Next.** On the Home Assistant side: `docs/INTEGRATIONS.md`, section 1.

— Claude

## 2026-12-23 — Image publishing; the vault comes from Forgejo

**Done.** A tag such as `v0.1.0` runs the tests and publishes `ghcr.io/purrmonster/luwak`. The run's summary shows the line to
pin. luwak will read the vault from Forgejo on grinder with a read-only token, instead of from a mounted folder. The code
could already do that; the docs and the example now say so.

**Since the first entry.** GitHub's CI has built the real Dockerfile, `apt-get` step included, and started the image.

**Not checked.** The release workflow needs a tag to run. The same file has published meowmery's image.

**Next.** The owner tags `v0.1.0`, then a pull request in purrbrews-containers puts luwak on grinder.

— Claude

## 2026-12-23 — Draft questions, first search score

**Done.** `eval/public.yaml`: 15 questions with an answer and 5 without. Claude wrote them, so they wait for the owner's
approval. The 10 private ones must come from the owner: the build agent doesn't read the vault.

**Measured (draft questions, search by words only).** Right file first: 9 of 15. In the top 5: 14 of 15. It was 8 and 13 until a
file that does hold p13's answer was added to its list. Missed: p07, publishing to ntfy.

**Not checked.** Search by meaning (the model couldn't be downloaded where this was built), answers, Vault Cortex.

**Approved.** The owner approved the 20 questions on 2026-12-23, after this score.

**Next.** Score by meaning on grinder, answers, and the baseline.

— Claude

## 2026-12-23 — Core built from the draft

**Context.** The owner approved an 11-task order and said to start building. Private notes, email, finances and voice all
stay in v0. The Home Assistant update is handled elsewhere. Getting meowmery running again is part of this work.

**Decided.**
- Kept the draft's note reader, search, models and API; they were sound. Left out its house and briefing code: the house
  part used Home Assistant's conversation API, and MCP was chosen since. Both return in their own tasks.
- Both models answer only the owner, not just the private one: public answers use his personal Claude plan.
- A house command typed before house control exists gets "isn't connected yet". It never becomes a question for a model.

**Fixed in the draft.**
- A note marked private was still read if its file began with a byte-order mark or blank line, wrote the flag as `Private`,
  or never closed its properties block.
- A public folder could overlap the vault, and a source needing a token could be called public. Both now stop the start.
- A change of embedding model would have stopped luwak from starting.

**Verified.** 74 tests pass. In a container (read-only, no extra rights, 300 MB limit) it read the 7 public repos into 2,140
passages, used about 100 MB and reported healthy. A question found notes and said that Claude Code isn't signed in.

**Not checked.** A real answer from Claude or Venice; search by meaning; Open WebUI. The Dockerfile's `apt-get` step couldn't
run where this was built (that host is blocked), so the test image used a base that already includes git. Search quality
isn't measured: for "Which node runs ntfy?" the right page came third.

**Undo.** Nothing is deployed. Drop the branch.

**Where we stopped / next step.** Task 2: the question set and the scores.

— Claude
