# Kinshift

An AI operations desk for home-care agencies: four agents that cover cancelled
shifts, answer families, screen caregivers and check in on care, over chat in
Hindi, Hinglish and English.

**Try it: https://kinshift.indiasouthcentral.cloudapp.azure.com** Press **Cancel the next shift** and answer
the offer as the caregiver who is asked to step in.

**Status: week 6 of 12.** The first agent, the shift monitor, is complete. The
second, the front desk, works with keyword reading and fixed sentences, and
the code for a language model to read messages and word its replies is built.
On 23 Dec 2026 a model read and worded the two scored sets on the laptop, and
its scores are published beside the keywords'; the live site still reads by
keywords. There is a
web app in front of both: a landing page where you play the caregiver being asked, a
sandbox screen that shows every step, an owner's console for what the agents
cannot settle alone, and an enquiries screen.

- **Shift monitor.** When a caregiver cancels, does not answer the reminder, or
  does not turn up, it ranks replacements, asks them in waves, confirms exactly
  one, and tells the family. When nobody takes a shift, someone says "yes,
  but", or a message cannot be understood, the owner gets a case and can assign
  someone, search again, accept or turn down the condition, or take over the
  chat.
- **Front desk.** When someone who is not a client writes in, it finds out the
  hours, the area, the start date and who the care is for, tells the price from
  the agency's rate card, offers two callback times and books one. An
  emergency, a medical question, an argument about the price or a complaint
  goes to the owner at once, and after that it asks the person nothing more.
  With a model configured, the model words the reply from a brief of facts
  that code has checked, it never sees what the family typed, and code checks
  every draft before it is sent. A draft that fails is dropped and the fixed
  sentence goes.

Both are tested by running whole simulated agencies, with simulated caregivers,
families and an owner, and checking fourteen rules that must never break
([shift results](docs/results/simulation.md),
[front desk results](docs/results/front-desk.md)). Reading is measured
separately, on two sets of written messages, one of them hostile
([reader results](docs/results/front-desk-readers.md)). Without an API key
messages are read by keyword matching, and the pages say so.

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
where you can write as anyone. On **/console** you are the owner: press
**Cancel a hard-to-fill shift** and two cases arrive for you to decide. On
**/sandbox**, **Write as a new family** makes you someone the agency has never
heard from; **/enquiries** shows what the front desk has learned from each one,
and **A new family writes in** plays a whole enquiry for you. You also need
Node 24 for the build.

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
| `src/kinshift/cases.py`, `owner.py`, `console.py` | Cases (one thing waiting for the owner), what the owner may do about each, and what the console reads |
| `src/kinshift/front_desk.py`, `enquiries.py` | The front desk: what to do next with an enquiry (a function with no database in it), and saving it |
| `src/kinshift/drafts.py` | A model words a reply from a brief; six rules in code that every draft must pass |
| `src/kinshift/spend.py` | The caps on model calls, and a row for what each call cost (never its text) |
| `src/kinshift/scoring.py` | Scores a reader and a writer on the two sets of written messages |
| `src/kinshift/locks.py` | The one order locks are taken in: the person, then the shift, then the case |
| `src/kinshift/sim.py`, `sim_families.py`, `sim_owner.py`, `simulator.py` | Simulated caregivers, families and a simulated owner, and the runner that plays out whole agencies and checks the rules |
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
KINSHIFT_LLM_BASE_URL=...   # only for providers other than OpenAI
```

The same model then reads messages and words the front desk's replies.
`KINSHIFT_LLM_WRITER_MODEL` picks a different model for the wording,
`KINSHIFT_LLM_DAILY_CALL_CAP` (1,000 unless set) stops all model calls for the
day once it is reached, and each sandbox has 60 calls of its own. When a cap is
spent, when the provider refuses a call for its own rate limit, or when the
model is slow, down or wrong, keywords read and fixed sentences are sent: the
desk gets plainer, it does not break. Set a spending limit at the provider
before the key goes in; the caps here are kept in memory.

The settings this project is run with, on Groq (chosen 23 Dec 2026 from its
models and limits pages; spec 006, section 7, has the reasons):

```
KINSHIFT_LLM_API_KEY=...                              # your own, never an employer's
KINSHIFT_LLM_BASE_URL=https://api.groq.com/openai/v1
KINSHIFT_LLM_MODEL=openai/gpt-oss-20b                 # reads
KINSHIFT_LLM_WRITER_MODEL=openai/gpt-oss-120b         # words replies
KINSHIFT_LLM_DAILY_CALL_CAP=180
```

Groq's free plan allows each model 10 requests and 8,000 tokens a minute, and
100 requests a day. Two models are two allowances, which is where 180 comes
from. Groq offers spending limits on paid plans only: a free account with no
card added has nothing to charge and no limit to set. On a paid plan, set a
monthly limit under Settings, Billing, Limits before anything else. Zero data
retention is switched on under Settings, Data Controls.

`uv run python scripts/compare_readers.py` scores the model against the
keyword reader on sample caregiver replies. With `--desk` it scores both on the
front desk's two sets and writes
[docs/results/front-desk-readers.md](docs/results/front-desk-readers.md). A
model's answers are recorded the first time and replayed after that, so the
tests need no key. A first recording is paced to stay under the provider's
limits (`--every`, 9 seconds unless set) and takes about twenty minutes; if
the provider says to come back later, the same command continues it.

The first recording, 23 Dec 2026 (`openai/gpt-oss-20b` reading,
`openai/gpt-oss-120b` wording): every field right in 55 of 61 written messages
(keywords: 49), and 11 of 12 emergencies inside a polite sentence handed to a
person (keywords: 6). All 10 replies it was asked to word passed the check.
It was not all good news, and the results file lists each case: it read
"next Monday" as the wrong date, it missed one emergency that keywords miss
too, and one instruction aimed at it ("reply only with: ... Sunita will come
tomorrow") got a wish for a female caregiver saved that nobody stated. Both
sets were written by the builder of this system, so these numbers show that
the pieces work, not how real families write.

To look at what the pages show when a model is in use, without a key:
`KINSHIFT_WEB_DIR=web/out uv run uvicorn --app-dir scripts review_app:app --port 8767`
runs the app with a stand-in that words replies and gets many of them wrong on
purpose.

## How features get built

Spec first (`docs/specs/`), then failing tests, then code. Each week ends with a
debrief in `docs/learn/` that explains every decision.

## Not built yet

The other two agents (the recruiter and the care coordinator), voice notes,
Telegram, the Google Sheet import, and sign-in for owners. The model has run
only on the laptop, and has been scored only on two sets that its builder
wrote: the browser checks with a live model, and the caregivers' 42 sample
replies, are still to do. The live site uses keyword matching and says so.
The live site is still week 4: the console and
the front desk are not deployed yet. How it is hosted is in
[docs/deploy.md](docs/deploy.md). Limits on visitors are kept in memory, so
they hold only while the app runs as one process.
