---
project: luwak
status: active
status_reason: "v0 in progress; core built and tested, nothing deployed. Work stops on 2026-12-31."
resume_trigger: n/a
last_activity: 2026-12-23
last_reviewed: 2026-12-23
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
| Release | 0.1.0, the public notes only; 0.2.0 is ready to tag; a version tag publishes the image | `.github/workflows/release.yml` |
| Deployment | Not deployed; a stack for grinder waits in the fleet repo | [PR 129](https://github.com/purrMonster/purrbrews-containers/pull/129) |
| Tests / CI | 148 tests; CI also builds and starts the image | `tests/`, `.github/workflows/ci.yml` |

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
