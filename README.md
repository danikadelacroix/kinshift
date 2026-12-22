# Kinshift

An AI operations desk for home-care agencies: four agents that cover cancelled
shifts, answer families, screen caregivers and check in on care, over chat in
Hindi, Hinglish and English.

**Try it: https://kinshift.indiasouthcentral.cloudapp.azure.com** Press **Cancel the next shift** and answer
the offer as the caregiver who is asked to step in.

**Status: week 4 of 12.** The first agent, the shift monitor, is complete, with
a web app in front of it: a landing page where you play the caregiver being
asked, and a sandbox screen that shows every step. When
a caregiver cancels, does not answer the reminder, or does not turn up, it ranks
replacements, asks them in waves, confirms exactly one, and tells the family. It
is tested by running whole simulated agencies and checking eight rules that must
never break ([results](docs/results/simulation.md)). No real model reads
messages yet; without an API key the sandbox uses keyword matching.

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
(cd web && npm ci && npm run build)
```

```bash
KINSHIFT_WEB_DIR=web/out uv run uvicorn kinshift.api.main:app --port 8765
```

Open http://localhost:8765 and press **Cancel the next shift**: a caregiver
cancels, and you answer the offer as the person asked to step in. The
**/sandbox** page shows the shift board, every step with its reason, and a chat
where you can write as anyone. You also need Node 24 for the build.

`dev-db.sh` keeps a private Postgres in `./.pgdata` on port 54329, so it never
touches any other database on the machine. Stop it with `./scripts/dev-db.sh stop`.

## Test it

```bash
uv run pytest
```

The tests start their own throwaway Postgres, so they need no setup. They run
against a real database on purpose: row locks, `SKIP LOCKED` and row-level
security do not exist in a fake.

```bash
cd web && npm test && npm run lint && npm run e2e
```

`npm test` checks the page wording and that every colour and size comes from
the design tokens ([DESIGN.md](DESIGN.md)). `npm run e2e` drives the real app
in a browser; it needs the dev database running and `npm run build` done first.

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
| `src/kinshift/shift_monitor.py` | The shift monitor: refill, reminders, check-in, no-show |
| `src/kinshift/sim.py`, `simulator.py` | Simulated caregivers, and the runner that plays out whole agencies and checks the rules |
| `src/kinshift/api/` | The HTTP API; it also serves the built web app |
| `web/` | The web app: Next.js built to static files, which the API serves |
| `migrations/` | The schema, including the row-level security policies |
| `Dockerfile`, `.github/workflows/ci.yml` | One container image; CI runs the checks on every push and publishes the image from `main` |
| `deploy/`, `scripts/azure-create.sh`, `scripts/deploy.sh` | What runs on the Azure machine, and the two scripts that create it and update it |

## Using a model

Without a key, messages are read by keyword matching. To use a model, put these
in a local `.env` file (it is git-ignored):

```
KINSHIFT_LLM_API_KEY=...
KINSHIFT_LLM_MODEL=...
KINSHIFT_LLM_BASE_URL=...   # only for providers other than OpenAI, e.g. Groq
```

`uv run python scripts/compare_readers.py` then scores the model against the
keyword reader on the sample replies.

## How features get built

Spec first (`docs/specs/`), then failing tests, then code. Each week ends with a
debrief in `docs/learn/` that explains every decision.

## Not built yet

The other three agents, voice notes, Telegram, the Google Sheet import and the
owner's console. No language model reads messages yet; the live site uses
keyword matching and says so. How it is hosted is in
[docs/deploy.md](docs/deploy.md). Limits on visitors are kept in memory, so
they hold only while the app runs as one process.
