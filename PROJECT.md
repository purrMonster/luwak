---
project: luwak
status: active
status_reason: "v0 runs on grinder; phone briefing, email and the scores are left. Work stops on 2026-12-31."
resume_trigger: n/a
last_activity: 2026-12-24
last_reviewed: 2026-12-25
repo: https://github.com/purrMonster/luwak
related: ["[[purrbrews-containers]]", "[[meowmery]]", "[[tabbyTally]]", "[[pourOver]]"]
tags: [project]
---

# luwak

## What it is
A personal assistant: answers from the owner's notes with sources, controls the house and sends a daily briefing.
Python 3.13, FastAPI and SQLite in one container, used through Open WebUI.

## Current state
| Area | State | Evidence |
|---|---|---|
| Code | Reading notes, search, the two models, the API, house control, the briefing with email and money, private notes | [runbook](runbook.md) |
| Release | 0.3.1 (2026-12-24) is the newest. Don't pin `v0.3.0`: it holds 0.2.2's code. A version tag publishes the image | [releases](https://github.com/purrMonster/luwak/releases) |
| Deployment | 0.2.2 on grinder since 2026-12-24, used through Open WebUI; fleet PR 147 pins 0.3.1 | [the stack](https://github.com/purrMonster/purrbrews-containers/tree/main/stacks/ai/luwak), [fleet PR 147](https://github.com/purrMonster/purrbrews-containers/pull/147) |
| Tests / CI | Tests with stand-ins for every service; CI also builds and starts the image | `tests/`, `.github/workflows/ci.yml` |

## Open points
See the backlog in the [runbook](runbook.md), and [what other services must provide](docs/INTEGRATIONS.md).

## Key decisions
- 2026-12-23 · You pick the model, so you pick the privacy level; nothing falls back · [README](README.md)
- 2026-12-23 · House control goes through Home Assistant's MCP server · [integrations](docs/INTEGRATIONS.md)

## How to resume
1. Read the newest runbook entry.
2. Run the tests.
3. Take the first open backlog item.

## Card history
- 2026-12-23 · created by Claude
- 2026-12-24 · brought up to date by Claude, after the first day on grinder
- 2026-12-25 · release and deployment rows brought up to date by Claude
