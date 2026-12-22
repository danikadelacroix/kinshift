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
- `uv run uvicorn kinshift.api.main:app --reload --port 8765` serves the API.
  Set `KINSHIFT_WEB_DIR=web/out` for it to serve the built web app too.
- In `web/`: `npm run build` builds the static site into `web/out`, `npm test`
  runs the unit tests, `npm run lint` lints, and `npm run e2e` runs the browser
  tests (it starts the API itself; needs the dev database and a build).
- `node review.mjs` and `node states.mjs` in `web/` write review screenshots to
  `.review/` (app running on 8765).
- `docker build -t kinshift:local .` builds the one image that is deployed.
- `./scripts/deploy.sh` puts the newest published image on the live machine
  (after CI is green on `main`); `./scripts/azure-create.sh` made the machine
  and database and is safe to re-run. `docs/deploy.md` has the rest.
- Live: https://kinshift.indiasouthcentral.cloudapp.azure.com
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

## Design

Read `DESIGN.md` before any UI work and follow it exactly. Use only its tokens:
no raw hex, no off-scale spacing, no Tailwind colour classes. One primary button
per screen. Real words and real states, never placeholder text or invented
numbers. Build one slice, screenshot it at 390 and 1440 wide into `.review/`,
read the screenshots and critique them against `DESIGN.md` before going on. If a
design mistake repeats, add the rule that prevents it to `DESIGN.md`.

## Web app

- `web/AGENTS.md`: this Next.js is newer than most examples; read the bundled
  docs in `web/node_modules/next/dist/docs/` before using an API.
- The pages decide nothing. They show what the API returns and send what the
  visitor did; anything that looks like a decision belongs in Python.
- Limits on strangers are kept in memory, so they are right only with one process.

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
- **Week 4, done and live (spec 003):** the web app in `web/` (Next.js static
  export served by the API): a landing page where the visitor plays the
  caregiver in a live chat, and a sandbox screen. Limits on strangers, a
  Dockerfile and CI. Deployed 22 Dec 2026 on the owner's Azure for Students
  credit: one small machine in India South Central (app + Caddy in Docker) and
  Azure's managed Postgres, in the resource group `kinshift`. The free hours
  end 12 months after the subscription started. The old test page is gone.
- **Deploy access** is the SSH key `~/.ssh/kinshift_azure` on the owner's
  laptop. Database passwords exist only in `/opt/kinshift/.env` on the machine;
  never print that file.
- **Known problem on this laptop:** the installed Chrome quits 30 seconds after
  the browser tests start it, so any run over 30 seconds fails. Cause unknown.
  The fix is `npx playwright install chromium` and dropping `channel: "chrome"`
  from `web/playwright.config.ts`, once the owner approves the download.
- **Week 5, next:** the owner's console to act on escalations and
  conditional yeses; fix the "fillable" measure and re-ask people whose offers
  were withdrawn (`docs/results/uncovered-shifts.md`).
