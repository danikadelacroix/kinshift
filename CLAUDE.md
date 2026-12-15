# Kinshift: notes for working in this repo

Kinshift is a personal portfolio project: an AI operations desk for home-care
agencies in India (shift monitor, front desk, recruiter, care coordinator),
built one agent at a time over about 12 weeks. The full plan (PRD, HLD, build
plan) is a private page: https://claude.ai/artifact/FrxDbq1xtUUkzhpukft2Su

## Commands

- `uv sync` installs everything.
- `./scripts/dev-db.sh start|stop|reset` runs a private Postgres in `.pgdata` on port 54329.
- `uv run pytest` runs the tests against their own throwaway Postgres.
- `uv run ruff check .` lints.
- `uv run uvicorn kinshift.api.main:app --reload --port 8765` serves the app.
- `uv run python scripts/compare_readers.py` scores the readers on the sample replies.
- `uv run python scripts/run_simulation.py --runs 300` runs simulated agencies
  against the dev database and writes `docs/results/simulation.md`.

## Rules the design depends on

- **Code decides, the model only reads and writes.** Model output is a filled-in
  form (intent, which item, or "unclear"). Never let model output change state
  directly.
- **Never call a model while holding a database transaction or lock.** Call it
  first, then open the transaction, lock, re-check that nothing changed, and save.
- **Tenant data goes through `db.transaction(tenant_id)`.** That sets the tenant
  for row-level security. `tenants` and `jobs` are system tables with no
  policies; every other table must get the `tenant_isolation` policy in its migration.
- **State change, event and outgoing message in one transaction.** Use
  `events.record` and `gateway.queue_reply` inside the transaction that made the
  decision. Never send a message directly from a decision.
- **Time comes from the tenant clock** (`clock.now`, or `tenant_now(tenant_id)`
  in SQL), never from `datetime.now()` or bare `now()`, except for worker
  bookkeeping such as `locked_until`.
- **Durations given in real seconds are stretched for scaled clocks** before they
  are stored (see `sandbox.create`).
- **One lock order: the person, then the shift.** Anything a caregiver does
  about a shift takes `_lock_person` before `_lock_shift`, so one person's
  actions happen one at a time and cannot deadlock.
- **The simulator only sends messages.** It never changes a shift, an offer or
  a timer; its dice are keyed on phone numbers and shift times, never on
  database ids, so a seed gives the same run every time.
- **A bug the simulator finds becomes a failing test first**, named
  `test_found_by_the_simulator_...`, and a row in the spec's amendments table.
- **Demo and test data is invented.** No real names with phone numbers, no data
  from any employer, and no real customer conversations.

## How work is done here (asked for by the owner, 13 Dec 2026)

- **Spec first.** Write the spec in `docs/specs/NNN-name.md` (format in
  `docs/specs/README.md`) and get it approved before writing code.
- **Test first.** Turn each acceptance check into a failing test, show it
  failing, then write the code. Do not add behaviour without a failing test.
- **Teach while building.** The owner wants to learn from this project, not
  read about it afterwards. Explain each decision and its alternatives as it is
  made, and end every week with a debrief in `docs/learn/` like
  `week-1-debrief.md`: what was built, every decision and why, what went wrong,
  honest weaknesses, interview questions, and exercises.

## Conventions

- SQL is written by hand with `sqlalchemy.text`. asyncpg runs one statement per
  call, so migrations list statements one by one.
- Tests use a real Postgres and connect as the app role, like the application.
- Tests are named for the behaviour they protect.
- The product that inspired this one is never named in code, docs or commits.
- Chat only: no AI phone calls.

## Where things stand

- **Week 1, done:** schema, per-tenant clock, job queue, event log, outbox,
  gateway, demo agency, sandbox, API and a plain test page.
- **Week 2, done (spec 001):** the shift monitor refills a cancelled shift:
  router, reader and interpreter, ranking, offers in waves, confirm exactly one,
  escalation, simulated replies, and a demo button on the test page.
- **Open:** no live model call has been made; with no `KINSHIFT_LLM_API_KEY` the
  sandbox reads messages with `RuleBasedReader` (keywords). The owner must supply
  a personal key, never an employer's.
- **Week 3, done (spec 002, and section 6 of spec 001):** six holes in week 2
  fixed; reminders, confirmation, check-in, no-show and check-out; simulated
  caregivers with fixed habits; a scenario runner and eight rules checked after
  every run (`simulator.py`, `tests/test_invariants.py`); a no-show button on the
  test page.
- **Week 4, next:** the Next.js front end and first deployment, moved from week 3.
  Still missing: an owner's console to act on escalations and conditional yeses.
