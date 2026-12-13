# Week 1 debrief: the foundations

This is a learning document. It explains what exists in the repo after week 1,
why each piece was built the way it was, what was skipped, and the questions an
interviewer could ask about it. Read it with the code open; every section points
at the file it describes.

## 1. Where things stand

Kinshift will be four AI agents for home-care agencies. **After week 1 there are
no agents and no AI calls at all.** What exists is the machinery the agents will
run on.

| Piece | State | File |
|---|---|---|
| Database schema, with each agency's data fenced off | Built, tested | [migrations/versions/0001_foundations.py](../../migrations/versions/0001_foundations.py) |
| A clock per agency (real, fast, or hand-set) | Built, tested | [src/kinshift/clock.py](../../src/kinshift/clock.py) |
| Job queue inside Postgres | Built, tested | [src/kinshift/jobs.py](../../src/kinshift/jobs.py), [worker.py](../../src/kinshift/worker.py) |
| Event log (every step, with its reason) | Built, tested | [src/kinshift/events.py](../../src/kinshift/events.py) |
| Message gateway (messages in, replies out) | Built, tested | [src/kinshift/gateway.py](../../src/kinshift/gateway.py) |
| Demo agency and per-visitor sandbox | Built, tested | [src/kinshift/seed.py](../../src/kinshift/seed.py), [sandbox.py](../../src/kinshift/sandbox.py) |
| HTTP API and a plain test page | Built, tested | [src/kinshift/api/](../../src/kinshift/api/) |
| The four agents, model calls, voice notes, Telegram, Google Sheet import, owner's console, real front end | Not started | |

Numbers: about 2,200 lines of Python including tests, 23 tests, one commit.

What you can do today: open the test page, start a sandbox, send a message as a
caregiver, and watch five steps appear on a timeline. The reply is a fixed
placeholder.

## 2. Why start here and not with an agent

The tempting first step was the shift monitor, because it is the impressive
part. It was not the first step, for three reasons.

1. **Every agent needs the same five things.** Each one receives messages, waits
   for things (ten minutes between waves, an hour before a shift), sends
   replies, records what it did, and must never leak one agency's data to
   another. Building those once means agent two, three and four are mostly
   business rules.
2. **The hard bugs live in the plumbing.** "Two caregivers both got confirmed"
   and "the reply was sent but the shift was not updated" are not AI bugs. They
   are concurrency and transaction bugs. They are far easier to get right, and
   to test, before any AI is in the picture.
3. **Tests need a controllable clock from day one.** The product is full of
   waits. If the clock were added later, every earlier test would have used real
   sleeping and would need rewriting.

The week-1 goal was deliberately small and checkable: *a chat message goes in and
shows up on a live timeline.* That one sentence forces every foundation piece to
exist and connect.

## 3. Follow one message through the system

This is the best way to learn the codebase. Open each file as you read.

1. **The browser posts the message.** `POST /api/chat/messages` in
   [api/app.py](../../src/kinshift/api/app.py). The API finds which sandbox the
   visitor owns from a cookie, then opens a transaction *scoped to that sandbox*.
2. **The gateway saves it once.** `gateway.receive` inserts the message. The
   browser sends an id with every message; a unique index on that id means a
   retried request inserts nothing (`ON CONFLICT DO NOTHING`).
3. **An event is recorded** (`message.received`) in the same transaction.
4. **A "read this chat" job is scheduled, not run.** It is due three seconds
   later. If another message arrives first, the *same* job is pushed back
   instead of a second one being added. This is the "wait for follow-ups" rule.
5. **The transaction commits.** Message, event and job all exist, or none do.
6. **The worker claims the job** when it is due (`jobs.claim`).
7. **The handler reads the chat** (`handlers.read_conversation`): marks all new
   messages as processed, records `conversation.read`, and puts a reply in the
   outbox with a "send this" job. One transaction again.
8. **Another job sends the reply** (`handlers.send_message`). It first checks
   whether a person has taken over the chat; if so it cancels instead.
9. **The page shows it.** The timeline endpoint reads new rows from the event
   log every half second and streams them to the browser.

## 4. Every decision, and why

Each entry gives the choice, the reason, what was turned down, and the cost.

### 4.1 The job queue lives in Postgres, not Redis
- **Why:** a decision and the work it causes must be saved together. With the
  queue in the same database, "update the shift" and "queue the message" are one
  transaction. With Redis, the app could crash between the two, leaving a shift
  changed with no message, or a message with no change.
- **Turned down:** Redis queues (Celery, RQ, arq), Kafka, Temporal.
- **Cost:** Postgres is slower than Redis as a queue. At a few hundred messages
  a day per agency that does not matter. It would at thousands per second.

### 4.2 Jobs are claimed with `FOR UPDATE SKIP LOCKED`
- **Why:** several workers can ask for work at once. `SKIP LOCKED` means "give
  me the first row nobody else has locked", so two workers never get the same
  job and never wait on each other.
- **Where:** the `_CLAIM` query in [jobs.py](../../src/kinshift/jobs.py).

### 4.3 A dead worker's job is handed out again after a timeout
- **Why:** if a worker dies mid-job, the job is stuck as "running" forever
  unless something notices. Each claim sets `locked_until` 60 seconds ahead; a
  job still "running" past that time can be claimed again.
- **Cost:** a job that honestly takes longer than 60 seconds could run twice.
  No job is that slow today; model calls later will need care.

### 4.4 The handler's changes and "job done" commit together
- **Why:** this gives exactly-once *database* effects. If the worker dies before
  the commit, nothing was saved and the retry starts clean. See `run_once` in
  [worker.py](../../src/kinshift/worker.py).
- **Limit:** it cannot cover things outside the database. Sending a message to a
  chat app is at-least-once: a crash at the wrong instant can send it twice.
  That is accepted, because no decision depends on a message being sent exactly
  once.

### 4.5 Jobs sharing a `lock_key` run one at a time, oldest first
- **Why:** two messages from the same person must be handled in order. Jobs for
  one chat share a key such as `read:<conversation id>`; a job is not handed out
  while an older or running job has the same key.

### 4.6 A pause before reading a chat (debounce)
- **Why:** people send "Haan" and then "par 9 baje ke baad". Acting on the first
  message alone would confirm a shift the caregiver only half accepted.
- **How:** a `dedupe_key` on the job. A second enqueue with the same key updates
  the waiting job's time instead of adding a job.
- **Cost:** every reply is at least three seconds slower.

### 4.7 The outbox: replies are saved first, sent later
- **Why:** the same "together or not at all" rule as 4.1. A reply is a row in
  the `messages` table with status `queued`, written inside the decision's
  transaction. A separate job sends it.
- **Bonus:** takeover is checked at send time, so a reply queued before the
  owner took over a chat is cancelled, not sent.

### 4.8 Every tenant table has row-level security
- **Why:** the worst possible bug is one agency seeing another's patients. If
  isolation depends on every query remembering `WHERE tenant_id = ...`, one
  forgotten clause is a leak. With row-level security Postgres itself hides
  other tenants' rows, whatever the query says.
- **How:** the app sets `app.tenant_id` at the start of each transaction
  (`db.transaction(tenant_id)`), and a policy on every table compares against
  it. The app connects as a role that does not own the tables and cannot bypass
  policies; migrations run as a separate owner role.
- **Exception:** `tenants` and `jobs` have no policy, because the worker must
  find jobs across all tenants. Job payloads hold only ids.
- **Cost:** two database roles to manage, and a little overhead per query.

### 4.9 Each tenant has its own clock, and it lives in the database
- **Why three modes:** a real agency needs real time; a sandbox visitor will not
  wait ten minutes, so sandbox time runs 60 times faster; tests need time to
  stand still and move only when told.
- **Why in the database:** the question "is this timer due?" is asked inside the
  SQL query that claims the job. If the clock lived in Python, the query could
  not use it. See the `tenant_now` function in the migration.
- **Rule that follows:** code never calls `datetime.now()` for business time.

### 4.10 Tests jump the clock instead of sleeping
- **Why:** `run_until_idle(advance_clock=True)` runs every ready job, and when
  nothing is ready it moves the clock to the next timer. A test covering a
  ten-minute wait finishes in milliseconds and gives the same result every run.

### 4.11 Tests use a real Postgres
- **Why:** the things being tested are row locks, `SKIP LOCKED` and row-level
  security. A fake or an in-memory database has none of them, so tests against
  one would prove nothing.
- **How:** the test suite starts its own throwaway Postgres in a temp folder and
  connects as the app role, exactly as the application does.
- **Cost:** PostgreSQL must be installed to run the tests.

### 4.12 SQL is written by hand
- **Why:** the interesting parts of this project *are* the SQL (the claim query,
  the conflict rules, the policies). An ORM would hide them and make them harder
  to get exactly right.
- **Cost:** more typing, and no automatic check that a column name is spelled
  correctly until the query runs.

### 4.13 Each sandbox visitor gets a private copy of the demo agency
- **Why:** nobody sees a stranger's chat, a reset is just a new copy, and it
  exercises the tenant isolation for real on every visit.
- **Limits built in:** the copy expires after two hours, and accepts at most 300
  incoming messages, so a visitor cannot run up costs.

### 4.14 Demo data is obviously invented
- **Why:** a public repo and a public sandbox must never contain a real person.
  Phone numbers start with `00000`, which no Indian mobile number does, and a
  test checks that every seeded number follows that pattern.

### 4.15 A plain HTML test page, not the real front end
- **Why:** week 1 needed proof the loop works, not a product interface. One HTML
  file served by the API was enough. The Next.js app starts in week 3.

### 4.16 Redis left out for now
- **Why:** the plan uses Redis to push live updates. Reading the event log every
  half second does the same job at this size with one less thing to run. It goes
  in when something needs it.

## 5. What went wrong, and what it taught

- **The first test run failed before any test ran.** Postgres refused to start
  because this shell has no locale set. Fix: set `LC_ALL=C` for the database
  commands. Lesson: setup scripts must not depend on the developer's shell.
- **The planning page was nearly published.** A copy of it had landed in the
  project folder and `git add -A` picked it up. It was caught by scanning the
  staged files before pushing. Lesson: read what is staged before a first push.
- **Commits would have carried a work email.** Caught by checking `git config`
  before committing. This repo now uses GitHub's no-reply address.

## 6. Honest weaknesses

- **Week 1 was not test-first.** The code was written, then the tests. From week
  2 the order is spec, then failing tests, then code (see section 9).
- **The crash test simulates a dead worker** by expiring the lock. It does not
  actually kill a process.
- **Nothing is deployed.** Everything has only run on one laptop.
- **Three of four week-1 assumptions are untested:** an always-on host, Telegram
  account linking, and importing a messy Google Sheet.
- **The numbers are small.** The concurrency test uses three workers and twenty
  jobs. It shows the logic is right, not how it behaves under load.

## 7. Interview questions, with short answers

Practise saying these aloud in your own words.

**Why not just use Celery and Redis?**
Because the job and the state change must commit together. See 4.1.

**What happens if the worker crashes halfway through a job?**
The handler's transaction never committed, so nothing was saved. After 60
seconds the job is claimed again and runs from scratch. See 4.3 and 4.4.

**Can a message be sent twice?**
Yes, rarely: if the worker dies after the chat app accepted the message but
before the commit. Database effects are exactly-once; external sends are
at-least-once. Nothing depends on exactly-once sending.

**Two caregivers reply "yes" at the same second. What stops both being
confirmed?**
Not built yet (week 2), but the plan is two layers: changes to one shift happen
one at a time under a row lock, and a unique index allows only one accepted
offer per shift, so the database refuses the second even if the code is wrong.

**How do you stop one agency seeing another's data?**
Row-level security in Postgres, with the app connecting as a role that cannot
bypass it. A test checks that a query with no tenant set sees zero rows.

**Why not filter by tenant in the application?**
One forgotten `WHERE` clause would be a data leak. The database enforces it
regardless of the query.

**How do you test something that waits ten minutes?**
The clock is per tenant and tests set it by hand. The test runner jumps to the
next timer when nothing is ready.

**Why does the clock live in the database?**
The query that claims a job has to know whether the job is due. See 4.9.

**Where is the AI?**
Nowhere yet, on purpose. The model will only turn a message into a filled-in
form; code makes every decision. That boundary was designed before any model
call was written.

**What would break first at 100 times the load?**
The queue's claim query, since it checks for older jobs with the same key, and
the timeline's half-second polling. Next steps would be better indexes,
`LISTEN/NOTIFY` or Redis for push, and partitioning the jobs table.

**What would you do differently?**
Write the tests first, and kill a real process in the crash test.

## 8. Try it yourself

Reading is not enough. Each of these takes under fifteen minutes.

1. Run the app, send "Haan", then quickly "par kal". Check the timeline shows
   two `message.received` but one `conversation.read`.
2. In `tests/test_jobs.py`, change the claim to remove `SKIP LOCKED` from
   `jobs.py` and run the tests. See which one fails and why.
3. Connect to the dev database as `kinshift_app` and run `SELECT * FROM people`.
   You get nothing. Then run `SELECT set_config('app.tenant_id', '<a tenant id>', false)`
   and try again.
4. Read `test_failed_handler_leaves_no_trace_and_is_retried` and explain to
   yourself why the event count is zero after the first attempt.

## 9. What comes next, and how it will be built

**Week 2 is the shift monitor**, the first real agent: reading a caregiver's
message with a model, reminders and check-in, ranking who to ask, asking in
waves, and confirming exactly one person.

From week 2 the work follows two rules.

- **Spec first.** Before any code, a short spec is written in `docs/specs/`. It
  says what the feature does, the rules it must never break, and a list of
  acceptance checks in plain language. You read and approve it.
- **Test first.** Each acceptance check becomes a test that fails. Code is then
  written until it passes. No behaviour is added without a failing test first.

Each week also ends with a debrief like this one in `docs/learn/`.

## 10. Words used here

- **Transaction:** a group of database changes that all happen or none do.
- **Tenant:** one customer of the system. Here: an agency, a sandbox, or a test.
- **Row-level security:** a Postgres feature that hides rows from a query based
  on a rule, here "only this tenant's rows".
- **Outbox:** saving a message in the database first and sending it afterwards,
  so the message and the decision that caused it cannot come apart.
- **Debounce:** waiting briefly for more input before acting.
- **Idempotent:** safe to do twice. Saving the same message twice saves it once.
- **At-least-once / exactly-once:** how many times something is guaranteed to
  happen. At-least-once may repeat; exactly-once never does.
- **Visibility timeout:** how long a claimed job stays hidden from other workers
  before it is assumed abandoned.
