# Kinshift

An AI operations desk for home-care agencies: four agents that cover cancelled
shifts, answer families, screen caregivers and check in on care, over chat in
Hindi, Hinglish and English.

**Status: week 1 of 12.** The foundations exist and are tested. There are no
agents yet: a message that comes in is read by a background job and gets a
placeholder reply, and every step shows on a live timeline.

## Run it

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and PostgreSQL 16
(`brew install postgresql@16`). Nothing else has to be running.

```bash
uv sync
```

```bash
./scripts/dev-db.sh start
```

```bash
uv run uvicorn kinshift.api.main:app --reload --port 8765
```

Open http://localhost:8765, press **Start a sandbox**, and send a message.

`dev-db.sh` keeps a private Postgres in `./.pgdata` on port 54329, so it never
touches any other database on the machine. Stop it with `./scripts/dev-db.sh stop`.

## Test it

```bash
uv run pytest
```

The tests start their own throwaway Postgres, so they need no setup. They run
against a real database on purpose: row locks, `SKIP LOCKED` and row-level
security do not exist in a fake.

## How it is built

Five rules shape the code.

1. **The AI reads and writes messages. Code makes every decision.** A model may
   turn "aaj nahi aa paungi" into "cancel tonight's shift". It can never change
   a shift itself.
2. **A decision, its reason and its messages are saved together.** State, the
   event log and the outbox commit in one transaction (`events.py`,
   `gateway.queue_reply`).
3. **Real and simulated people use the same door.** Everything enters through
   `gateway.receive`.
4. **Each agency's data is fenced off by Postgres itself.** Row-level security,
   with the app connecting as a role that cannot bypass it (`db.py`,
   `migrations/`).
5. **Time is a per-tenant clock.** Real for agencies, fast for sandboxes, manual
   for tests (`clock.py`). Timers are due on that clock.

| Path | What it holds |
|---|---|
| `src/kinshift/jobs.py`, `worker.py` | The job queue in Postgres: one worker per job, retry after a crash, ordered per chat |
| `src/kinshift/gateway.py` | Messages in (saved once, read after a short pause for follow-ups) and replies out (through the outbox) |
| `src/kinshift/handlers.py` | What each background job does |
| `src/kinshift/clock.py` | The per-tenant clock |
| `src/kinshift/events.py` | The event log behind the timeline |
| `src/kinshift/seed.py`, `sandbox.py` | The demo agency (invented people only) and each visitor's private copy |
| `src/kinshift/api/` | The HTTP API and the week-1 test page |
| `migrations/` | The schema, including the row-level security policies |

## Not built yet

The agents (weeks 2 to 10), the model calls, voice notes, Telegram, the Google
Sheet import, the owner's console and the real front end. The week-1 page is a
plain test page, not the product's interface.
