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
- `node review.mjs`, `node states.mjs`, `node console.mjs` and
  `node enquiries.mjs` in `web/` write review screenshots to `.review/` (app
  running on 8765).
- `KINSHIFT_WEB_DIR=web/out uv run uvicorn --app-dir scripts review_app:app --port 8767`
  runs the app with a stand-in for the model (keywords counted as a model, and
  a writer that gets drafts wrong on purpose), so every state of a worded
  reply can be seen with no key. `node model.mjs` in `web/` takes its
  screenshots. Never deployed.
- `docker build -t kinshift:local .` builds the one image that is deployed.
- `./scripts/deploy.sh` puts the newest published image on the live machine
  (after CI is green on `main`); `./scripts/azure-create.sh` made the machine
  and database and is safe to re-run. `docs/deploy.md` has the rest.
- Live: https://kinshift.indiasouthcentral.cloudapp.azure.com
- `uv run python scripts/compare_readers.py` scores the readers on the sample
  replies. With `--desk` it scores readers and the writer on the front desk's
  two sets and writes `docs/results/front-desk-readers.md`; a test checks that
  file against the code, so run it again after changing a reader, the sets or
  the report's wording. With a key it asks the model once and records the
  answers under `tests/data/recordings/`.
- `uv run python scripts/compare_markers.py` scores what marks an applicant's
  two situation answers, and what reads their five facts, on three sets
  (`tests/data/practice_interviews.jsonl`, `hostile_answers.jsonl`,
  `applicant_facts.jsonl`) and writes `docs/results/recruiter-marks.md`; a
  test checks that file against the code, so run it again after changing the
  marker, the keyword lists, a set or the report's wording. `--sheet` writes
  the owner's marking sheet (never over one with answers in it). With a key,
  `--record --one` makes one call to each model and `--record` records what
  is missing (84 marking calls, 60 reading calls; `--only marks` or
  `--only facts` for one of the two).
- `uv run python scripts/compare_care_readers.py` scores how the care
  coordinator reads a report answer and a client's family's message on two
  sets (`tests/data/care_reports.jsonl`, `care_family.jsonl`) and writes
  `docs/results/coordinator-readers.md`; a test checks that file against the
  code, so run it again after changing a word list, a rule of the
  coordinator's, a set or the report's wording. Nothing in it calls a model
  unless `--record` is given, whatever `.env` holds. With a key,
  `--record --one` makes one call to each model and `--record` records what
  is missing (at most 84 readings and 12 notes; `--only readings` or
  `--only notes` for one of the two).
- `uv run python scripts/run_simulation.py --runs 300` runs simulated agencies
  against the dev database and writes `docs/results/simulation.md`. Add
  `--owner` for a simulated owner and three workers; that prints its counts and
  leaves the file alone. Add `--front-desk` for twelve simulated families an
  agency; that writes `docs/results/front-desk.md` and leaves `simulation.md`
  alone. Add `--recruiter` for ten simulated applicants an agency; that writes
  `docs/results/recruiter.md` and leaves the other two alone (with `--owner`
  it only prints). Add `--coordinator` for a report after every visit, a
  note to the family after it, the weekly question (a week is one day
  there), the clients' families writing in and a simulated owner for care
  cases only; that writes `docs/results/coordinator.md` and leaves the other
  three alone (with `--owner`, `--front-desk` or `--recruiter` it only
  prints). Its lines about visits and reports are one run's numbers: with
  three workers two runs of the same code differ by a few. A plain run with fewer than 2000 runs overwrites the published
  2000-run file: put it back afterwards. **Stop the app first:** its worker takes any agency's
  jobs, so a running app sharing the database can end a simulated day early.
  When the app that is running belongs to another session, do not stop it:
  start a second Postgres somewhere else (the same four commands as
  `dev-db.sh`, another folder and port), run the migrations there with
  `KINSHIFT_MIGRATIONS_URL`, and point the script at it with
  `KINSHIFT_DATABASE_URL`. Copy the published result files aside first
  and copy them back after.
- `uv run python scripts/timelines.py run --out a.jsonl` plays 300 plain
  agencies with one worker and writes each one's timeline, with every id
  replaced by what a seed fixes (`--care` for reports, notes and the weekly
  question on; `--no-notes` with it for reports alone). `... compare
  a.jsonl b.jsonl` compares two such files event for event; `--moments`
  ignores the order inside one moment and `--shifts` compares each shift's
  own steps. It writes nothing under `docs/`. Same warning about a running
  app as `run_simulation.py`.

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
- **One lock order: the person, then the shift, then the case**
  (`locks.py`). Anything a caregiver or the owner does about a shift takes
  `lock_person` before `lock_shift`, and a case row last, so one person's
  actions happen one at a time and cannot deadlock.
- **What the owner may do is checked twice.** `owner.allowed` lists a case's
  actions for the screen; that is a courtesy. Each action checks again under
  the locks and refuses, in a sentence, if the case has moved on.
- **A timer belongs to one booking.** A shift counts its bookings
  (`shifts.booking`); a reminder or no-show timer carries that number and does
  nothing if the shift has been booked again since.
- **"Say it once" is decided where sends are in a line.** The check made while
  deciding cannot see another transaction's unsaved message, so the send job
  (one at a time per person) checks again.
- **The simulator only sends messages.** It never changes a shift, an offer or
  a timer; its dice are keyed on phone numbers and shift times, never on
  database ids, so a seed gives the same run every time.
- **A bug the simulator finds becomes a failing test first**, named
  `test_found_by_the_simulator_...`, and a row in the spec's amendments table.
- **A query that makes jobs for many rows names its order.** Jobs due at the
  same moment run in the order they were made. Without an `ORDER BY` that
  is the order the rows sit in the table, and Postgres moves rows when it
  reuses space, so the same seed gave two answers on a busy machine (found
  24 Dec 2026). Order by what a seed fixes (a start time, a phone), and by
  the id only last (`shift_monitor._IN_ONE_ORDER`). The same goes for a
  query that tells many people something at once: messages queued at the
  same moment go out in the order they were queued, and an `UPDATE ...
  RETURNING` hands rows back in the order they sit (`_close_other_offers`,
  from week 2, found 25 Dec 2026).
- **"The same seed gives the same run" is checked on timelines, not
  totals, and with the database's clean-up running.** Before the fix any
  two runs differed in the order of same-moment events in about 25 of 300
  agencies while every total agreed. Run the 300 once quietly and once
  with `VACUUM` in a loop beside them, and compare every agency's events
  in order. **Compare whose chat each message is for, too.** The first
  comparison read each event's type, time and reason, and two people told
  the same thing at the same moment in the other order looked the same to
  it; reading the chat as well found 91 of 300 agencies differing. Ids
  differ between runs, so replace them by what a seed fixes (a phone, a
  client and a start time) before comparing. `scripts/timelines.py` does
  both; the two earlier comparisons were written in a scratch folder and
  lost, which is how the second came to be stricter than the first.
- **The front desk decides in a function with no database in it.**
  `front_desk.next_move` takes the enquiry, the checked form, the agency's
  facts and the time, and returns one move. The first rule that applies wins,
  so the order of the rules is the design; change it only with a test.
- **A price is a lookup, never a sum or a guess.** The rate card is in the
  agency's settings. No line for the hours asked means a hand-over. A screen
  shows the API's own line and formats no amount itself.
- **Emergency wording is caught by code before any reader is asked**
  (`front_desk.sounds_like_emergency`), and it errs toward a person. After a
  hand-over the front desk asks that person nothing more.
- **Two steps are tied together by an id, never by having the same time.**
  With several workers a hand-set clock can move between two steps of one
  transaction. A hand-over names its case (`case_id`).
- **A simulated message carries what it means** (`messages.sim`), so a
  simulated family costs no model call. A batch with a typed message in it is
  always read by a reader.
- **The recruiter decides in a function with no database in it too.**
  `recruiter.next_move` takes the application, the checked form, the agency's
  facts and what code can see of the batch (which messages, how many words,
  whether a number was taken out), and returns one move. A "what would you do
  if" answer is the applicant's own words: no reader is asked, and a form
  never answers one.
- **The recruiter tells an applicant no decision, and only the owner's action
  shortlists or closes** (`owner.shortlist`, `owner.close_application`). The
  owner's decision sends nothing: the owner says it in their own words.
- **A mark is the applicant's own words, or it is not a mark.** `marks.check`
  keeps a "found" only with a quote it has found, word for word and as whole
  words, in one message of that answer, and saves the words as the applicant
  wrote them. Keyword matching goes through the same check as a model.
- **Nothing acts on a mark.** No stage, message, order or filter depends on
  one, and there is no total and no rank. The simulator measures it: the
  applications must end number for number as they did before marks existed.
- **A model marks only when it has earned it.** `KINSHIFT_LLM_MARKER_MODEL`
  is its own setting and a key alone turns nothing on. It is set only if the
  model beats keyword matching's kappa against the key and gives no more
  wrong "found" on the hostile answers (`mark_scoring.may_mark`).
- **The test and the instructions have different writers.** The three sets
  were written by writers who never saw the code; a model's instructions are
  written by someone who has not read the set that scores them. A sentence
  from a set is never added to a keyword list or to instructions.
- **An applicant's identity number is never stored.** `gateway.receive`
  replaces seven or more digits in a row, or a PAN-shaped code, before the
  message is saved (`applications.without_id_numbers`), for applicants only.
  A phone number or a pay range typed as one long number is lost too; that is
  the side to err on.
- **No question is asked more than twice, and no saved answer is changed.**
  After the second asking the answer is saved as "not answered" and the
  interview goes on, so every interview reaches a person. An answer, or a
  question given up on, is never overwritten by a later message.
- **A read can be stale.** With two of one person's batches read at the same
  moment, the open question may have changed by the time the second is
  saved. What the messages hold is still saved, but nothing is asked again
  or given up on because of them (`stale` in `recruiter.next_move`).
- **A search for a stored number must not be able to match an id or a time.**
  A random id has seven digits in a row about four times in ten, and a time
  has its fraction of a second. Rule I16 skips keys ending `_id`, `_ids` and
  `_at`, id-shaped and time-shaped strings and plain numbers
  (`simulator.holds_id_number`); a test searches for eight digits or more.
  `jobs` and `tenants` are not fenced by agency, so a search of "every table"
  sees every other test's rows.
- **The coordinator decides in two functions with no database in them.**
  `coordinator.next_move` takes a report, the reading of one batch, the
  agency's facts and what code can see of the batch; `care_family.family_move`
  takes a client's family's messages and the next visit. The first rule that
  applies wins, as at the front desk.
- **A report's problem is the caregiver's own messages, whole.** No summary,
  no category and no severity is written by code. Rule I23 finds every such
  message on a care case for that visit, character for character.
- **Problem wording is caught by code before anything is read**
  (`coordinator.sounds_like_problem`), and it beats the order of turns: with
  an offer waiting, "woh gir gaye" is still the coordinator's. The list errs
  toward a person ("dard nahi tha" is caught). Its headings come from a
  published source cited in spec 010; no sentence from a set is added to it.
- **One chat, the shift first.** With an offer, a reminder or a shift just
  taken away waiting, a reply is the shift monitor's and the report's
  question stands (`coordinator.split`). Known weakness: a typed "haan"
  meant for the report then accepts the offer.
- **After a problem is raised the report asks nothing more.** What the
  caregiver writes next is added to the same case.
- **The family's line belongs to the case.** Its timer carries the case's id
  and sends nothing if the owner closed the case first; "once" is the case's
  own column (`family_told_at`), checked under the locks. Nothing the product
  sends a client's family says anything about health (rule I26, which reads
  the shift monitor's sentences to a family too).
- **An answer from the roster is read under the visit's lock.** "Meena is
  booked" must not be written to the timeline after her cancellation. Rule
  I27 reads who was booked at that point from the shift's own steps.
- **Nothing acts on a report but the case it opens.** The check is each
  shift's own steps with reports on and off, same seeds, in order. A
  simulated caregiver puts a report answer off while anything of theirs is
  unread, so a report message never moves the moment a shift reply is read.
- **A note belongs to one booking and is decided once.** The job that
  decides it carries the report's id (`care_notes.decide`), and "once" is
  the note's own row, which the database refuses twice
  (`visit_notes_one_per_booking`). While a care case of the visit is open
  the note is held; "spoken to the family" on any care case of that visit
  means no note; in quiet hours it waits for six, by one timer. The owner's
  action on a care case queues the note's job and sends nothing itself.
  Rule I28 reads it after every run.
- **A timer that sets the next timer carries its own time.** The weekly
  question's timer carries its week and when it was due, and sets next
  week's from that, never from when it ran. Before it looks for an open
  care case it locks the client's visits of the week (after the person: the
  one order), because a care case opens under its visit's lock.
- **Words written before a question was asked never answer it.** Both go by
  message id (`care_weekly.open_for`, `newest`): a timer can come due in the
  pause before a message is read (found by the simulator, 26 Dec 2026). And
  only a message of ours that went counts as the last thing we said.
- **In the family's function rule 7 comes before rule 8.** Straight after the
  weekly question "theek hai" is its answer, not a thank-you. A thank-you is
  decided by code alone and is never given to a model: it is the one rule by
  which a family's words reach nobody.
- **A care model reads only when it has earned it.**
  `KINSHIFT_LLM_CARE_MODEL` is its own setting and a key alone turns nothing
  on. It is set only if `care_scoring.may_read` says yes on the two sets: no
  more problems lost than the lists, fewer false alarms, no more wrong
  roster answers, thank-yous or "fine"s, at least as many roster questions
  answered. What is scored is what the product does with a message, never
  the model's own answer.
- **Where code and a model disagree, the reading that sends more to a person
  wins** (`coordinator.combine`). A model never makes a reply over twelve
  words, or one with a "but" in it, a plain answer, and the twelve are
  counted on the report's part of a batch. A model is not asked about what
  a list caught, a simulated message, a held chat, a reply that is only the
  shift monitor's, or a report with no question open.
- **The note's writer sees no name.** Its brief has a blank for each name and
  code puts the names in (`drafts.note_brief`, `drafts.filled`); a note
  whose names could be mistaken for each other or for a blank keeps its
  fixed sentence. The check's seventh rule: no word about how anyone is, and
  "as usual" only together with "told us", only when the caregiver said so.
- **A set is opened last.** The two care sets were written before the code
  and opened only after the lists and the instructions existed. A test
  searches every sentence of both sets in the source.
- **With three workers a run does not repeat.** Who goes first at one moment
  is the machine's, not the seed's: two runs of the same code differed in 32
  of 300 agencies (26 Dec 2026). A comparison that must be exact (notes on
  against off, quiet against `VACUUM`) is made with one worker. Two runs
  that agree to the number may be one run read twice: look at the seconds.
- **Two things wrong at once test only the first.** A draft with no "as
  usual" and no "told us" never reaches the second rule, and a "but" in a
  six-word reply is hidden by the length. Give each rule a case where it is
  the only thing wrong. A guard against a race is tested by putting the
  state the race leaves in place by hand (spec 011's breaks found all three).
- **A lock that is taken gets a test that waits on it.** Hold the lock in one
  transaction, start the action, see that it has not finished, let go, see
  that it finishes. Three locks in spec 010 had no such test until a
  deliberate break could not be noticed by anything.
- **A test for a bug is run before the fix, and must fail.** The first test
  for the order bug of 25 Dec moved the rows in two ways that cancelled out
  and passed against the broken code.
- **A model's words are sent only after code has checked them.** The writer is
  given a brief of checked facts and the fixed sentence, never what a person
  typed. `drafts.check` runs six rules in order; a draft that breaks one is
  dropped, never tried again, and the fixed sentence goes. Hand-overs and
  emergencies are never worded. The shift monitor sends fixed sentences only.
- **Wording happens in the send job, before any lock.** The fixed sentence is
  already saved with its brief, so a writer that is slow, down or wrong costs
  nothing but the wording. "Say it once" compares fixed sentences, not wordings.
- **What code can see for certain, code decides.** Which script a family
  wrote in is checked by code (Devanagari is Hindi; Latin letters never are),
  whatever the reader says. A number a reader writes in quotes ("3") is still
  that number. Both were found by the first live call: a model can be right
  and still not fit the form.
- **Every model call is counted twice and recorded once.** `spend.Budget.take`
  counts it against the sandbox's cap and the site's daily cap, or against
  neither; `model_calls` keeps what it cost and has no column for text.
- **No test can reach a model.** `tests/conftest.py` empties the model
  settings, because `Settings()` reads `.env`, where the owner's key is. A
  test that wants a model passes a scripted one. It also puts a stand-in
  where a provider's client is made (`llm.client_for`) and fails any test
  that asked it, because a test that passes a made-up key of its own gets
  past the empty settings.
- **A recording belongs to its prompt.** Recorded model answers are found by
  the instructions plus what the model was shown. Change a prompt and the
  recordings must be made again with a key; they never replay silently.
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
- Dialogs are the Radix primitives (`radix-ui`) wrapped in `Dialog.tsx` with
  this app's tokens. shadcn's installer is not run.
- A chat scrolls inside its own box (`useNewestInView`), never with
  `scrollIntoView`, which also moves the page.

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
- **With no `KINSHIFT_LLM_API_KEY`** the sandbox reads messages by keywords
  (`RuleBasedReader` for caregivers, `KeywordDeskReader` for the front desk)
  and sends fixed sentences. The key is the owner's personal one, never an
  employer's. **It is in `.env` on the laptop since 23 Dec 2026, so the app
  and every script that builds `Settings()` there now call the model:** pass
  `KINSHIFT_LLM_API_KEY= KINSHIFT_LLM_MODEL=` to anything that should not.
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
- **Known problem, any machine:** a sandbox's clock keeps running while the
  app is stopped. Start the app after a long stop with many sandboxes alive
  and its worker needs minutes to work through their overdue timers; browser
  tests and screenshot scripts run in that window time out. Wait for it, or
  `./scripts/dev-db.sh reset` if the dev data does not matter. Not fixed.
  **It also gets visits wrong** (seen 26 Dec 2026 in a test that moved a
  sandbox's clock three hours at once). An overdue deadline runs before a
  message that arrived in the same catch-up is read, because a message is
  read after its short pause. Each caregiver's "coming" and the confirmation
  deadline were overdue together, so all eight visits were opened for no
  confirmation and searched for. Then "coming" and "arrived" were read as one
  batch and taken as "coming": each visit was given back, the arrival was
  lost, and its no-show timer had already run and found nobody booked. None
  was checked in, none ended, none had a report, and nobody was told. By the
  same reasoning an app stopped for about a minute and a half with a sandbox
  alive (ninety sandbox minutes) would do this, and a shorter stop that
  covers one message and its deadline would ask other caregivers, or tell
  the family, for nothing; neither has been tried. Every deploy is such a
  stop. Not fixed, and not looked for on the live site. In a test, move a
  sandbox's clock a few minutes at a time.
- **Week 5, done, pushed and deployed 25 Dec 2026 (spec 004):** cases (one
  thing waiting for the owner), the owner's actions (assign, search again,
  close unfilled, accept or turn down a "yes, but"), taking over a chat and
  handing it back, asking again people who never got to answer, the "fillable"
  measure fixed, a simulated owner, and the `/console` screen. Migrations 0004
  to 0006 are new: the deploy runs them. `docs/learn/week-5-debrief.md` has
  the decisions and the weaknesses.
- **Week 6, first half, done, pushed and deployed 25 Dec 2026 (spec 005):** the
  front desk with fixed sentences. A stranger writes in and becomes an
  enquirer with one open enquiry; a reader fills a form (keywords without a
  key), code checks it, `next_move` decides, and the turn is saved under the
  person's lock. Price from the rate card, two callback times, one booked;
  hand-overs open a chat case. The owner closes an enquiry as won or lost.
  Simulated families, rules I11 to I14, `/enquiries`, "Write as a new family"
  on `/sandbox`. Migration 0007 is new. The decisions made while building are
  in section 6 of the spec.
- **Week 6, second half, done, pushed and deployed 25 Dec 2026 (spec 006,
  approved 23 Dec 2026):** a model reader for the front
  desk, a writer that words four kinds of reply from a brief, the check on
  each draft, wording in the send job, the caps, `model_calls`, rule I15, the
  two scored sets, `/api/reading`, and the page wording. Migration 0008 is
  new. Section 7 of the spec has the decisions made while building;
  `docs/learn/week-6-debrief.md` has the rest.
- **First live calls, 23 Dec 2026, on the laptop only.** The owner's key is
  from Groq; `openai/gpt-oss-20b` reads and `openai/gpt-oss-120b` words
  (`README.md`, "Using a model"; reasons in spec 006, section 7). Both scored
  sets are recorded under `tests/data/recordings/` (95 readings, 8 drafts) and
  the model's scores are in `docs/results/front-desk-readers.md` beside the
  keywords'. The debrief, sections 2 and 5.18 to 5.21, has what it showed.
- **Weeks 5 to 7 went live on 25 Dec 2026** (`./scripts/deploy.sh`, after CI
  was green on `1c77c5e`). Migrations 0004 to 0010 ran on the live database
  for the first time. Checked in a browser the same day: the landing chat
  fills a shift, a new family is told the night rate, `/console` and
  `/enquiries` load, `/api/applications` answers. The live site reads by
  keywords: the key lines are not on the machine. The redesign in `web/`
  is not in that deploy; it is still uncommitted in the other session.
- **A new step the backend records needs its words in
  `web/src/lib/timeline.ts` in the same commit.** CI's web job reads the
  backend's event types and failed on 25 Dec 2026 for three of week 7's.
  The same goes for an action `owner.allowed` can list and
  `web/src/lib/cases.ts`. Its test does not look for `application.` steps.
- **Week 8, first half, built 25 and 26 Dec 2026, pushed 27 Dec 2026, not
  deployed (spec 010, approved 25 Dec 2026):** the care coordinator's report after a visit.
  `coordinator.py` (reading an answer by counting words, the problem list,
  `next_move`, whose turn it is in one chat), `reports.py`,
  `care_family.py` (the family's one line, and a client's family answered
  from the roster), `sim_reports.py`, migration 0011, rules I22 to I27,
  `run_simulation.py --coordinator`, `docs/results/coordinator.md`. No model
  is called anywhere in it and there is no screen. Section 7 of the spec has
  what changed while building; `docs/learn/week-8-debrief.md` has the rest.
- **Week 8, second half, built 26 Dec 2026, pushed 27 Dec 2026, not deployed
  (spec 011, approved 26 Dec 2026):** the note a family gets after a visit (`care_notes.py`,
  migration 0012, `shifts.left_by`), the weekly question (`care_weekly.py`),
  a family's reply to it and a thank-you that opens nothing (rules 7 and 8
  of `care_family.family_move`), simulated families who thank us and
  answer, rules I28 to I31, two scored sets, `care_scoring.py`,
  `scripts/compare_care_readers.py`, `docs/results/coordinator-readers.md`,
  a model that reads beside the lists (`llm.ModelCareReader`,
  `care_reading.py`) and a writer for the note (`drafts.note_brief`, a
  seventh rule in `drafts.check`). The API returns a report's note and the
  weekly questions; there is no screen. Section 7 of the spec has what
  changed while building; `docs/learn/week-8-second-half-debrief.md` has
  the rest. Migrations 0011 and 0012 have run only on test databases and a
  private one.
- **No care model has been scored, so none reads, and no live call has been
  made for spec 011.** `KINSHIFT_LLM_CARE_MODEL` is empty. Everything "with
  a key" in it was built against scripted stand-ins. Check 326, the
  recording day, is the owner's: `compare_care_readers.py --record --one`,
  then `--record`.
- **The word lists' first reading scores (26 Dec 2026, no model,
  `docs/results/coordinator-readers.md`).** All 24 written problems reach
  the owner, 11 of them only because the reply was too long to be a plain
  answer. 18 of the 24 answers with no problem in them reach the owner too
  (none tells a family anything). 18 of 36 family messages end as the key
  says, and 2 of 11 complaints or weekly problems are answered from the
  roster, so that nobody reads them (f17, f32). Not fixed: their sentences
  are never the fix. The simulated run's 100% is still about steps; do not
  quote it as a reading score.
- **Week 8's commit took only this session's lines of
  `web/src/lib/timeline.ts`** (GitHub's file plus the words for the new
  steps, staged with `git update-index --cacheinfo`, the working file
  untouched). The working file still differs from the commit in two ways
  that are the other session's to settle: its `longDate` lines, and the old
  `timeOf`. GitHub's `timeOf` ends in `.toLowerCase()` (commit `9af92bf`,
  made outside this folder); committing the working file whole would undo
  that.
- **Decided by the owner, 27 Dec 2026, for week 9:** week 8 is deployed only
  after a stop of the app no longer counts as time passing in a sandbox
  (spec 012); then the rulebook (spec 013): the owner's own rules for waves,
  waits, quiet hours, the rate card and a daily limit on offers, with an API
  and no screen. This session runs the recordings, one a day, one live call
  first. A family approving a replacement gets its own spec later. This
  folder commits as `anushkarajput-dev` since that day, and `origin` is the
  renamed account's address.
- **Rule I8 broke once in about 3,000 agencies run with three workers
  (26 Dec 2026)** and not again in 1,248 tries, so how is not known. What
  was fixed is what reading the code showed: "checked in", "message when
  you arrive" and "the shift has not started" are now said once a minute
  (spec 002, section 6).
- **Still open from spec 006:** checks 130 and 131 in a browser with the live
  model, and the caregivers' 42 replies (`compare_readers.py`, plain). Each
  needs the reader's allowance (100 calls a day on the free plan), so they
  are for a day when nothing else uses it. Check 132 waits for a deploy.
- **Check 123 is narrower than first approved; the owner confirmed it on
  23 Dec 2026** (spec 006, section 7). A real model saved one detail from an
  instruction that its words did not state. The test lists each such case by
  name (`KNOWN_MISREADINGS` in `tests/test_desk_sets.py`) and fails on a new
  one. Do not tune the reader's instructions to make that sentence pass.
- **Decided by the owner, 23 Dec 2026, for week 7:** first close what the
  live run showed (spec 007), then the recruiter in two halves with a spec
  each, as week 6 was: the apply link, the interview and the pipeline with
  no key (spec 008), then scoring with quoted evidence (spec 009). No voice
  notes yet.
- **Week 7, done, pushed and deployed 25 Dec 2026 (specs 007 and 008, approved 23 Dec
  2026):** spec 007: at a cap of ours or a provider's 429 a caregiver's reply
  is read by keywords at once; "we do not serve your area" needs the place
  in the family's own words (`interpreter.check_form` is given the
  messages); a reader says how a date was said and code counts the days.
  Spec 008: the recruiter's interview with no key (`recruiter.py`,
  `applications.py`, migration 0009, five endpoints under
  `/api/applications` and `/api/recruiter/applicants`), simulated applicants
  (`sim_applicants.py`), rules I16 to I19, `docs/results/recruiter.md`. No
  screen: that is the other session's, agreed with the owner first. Each
  spec's last section has what changed while building;
  `docs/learn/week-7-debrief.md` has the rest.
- **Still open from spec 007:** the reader's instructions do not yet ask for
  the place or for the new date shapes (the lines are in section 3.4). They
  change on the day the 95 readings are recorded again: one live call first,
  then the recording, then the "take it back if it reads worse" rule (checks
  148 and 149). Until then the model's published score is lower than on
  23 Dec, and the sheet says why.
- **Week 7, second half, done, pushed and deployed 25 Dec 2026 (spec 009, approved
  24 Dec 2026):** the agency's checklist (four things for each "what would
  you do if" answer), `marks.py` (the check that every "found" quotes the
  applicant, keyword matching through the same check, the marking job, the
  owner's "check again"), migration 0010, rules I20 and I21, three sets
  written by writers who never saw the code, `mark_scoring.py` with kappa
  and the owner's sheet, `scripts/compare_markers.py`,
  `docs/results/recruiter-marks.md`, and a model reader for an applicant's
  five facts. Section 7 of the spec has what changed while building;
  `docs/learn/week-7-second-half-debrief.md` has the rest. Migration 0010 is
  on the dev database (run 24 Dec 2026; it only adds).
- **With a key, a model now reads what an applicant types** while one of the
  five fact questions is open (`llm.ModelApplicantReader`, the app's own
  reading model). The two situation answers are read by nobody. A model
  marks only if `KINSHIFT_LLM_MARKER_MODEL` is set, and it is not.
- **Fixed while checking spec 009 (spec 002, section 6):**
  the timers for a whole agency were made in no fixed order, so the same
  seed could give two runs (two of 300 agencies on a busy machine; the
  order of same-moment events in about 25 of 300 on any run). Now a quiet
  run and a run with `VACUUM` in a loop give the same timelines. The 2,000
  published agencies were run again on 24 Dec 2026: every measure the
  same, one timeline event more (648,176), and the file carries that run.
- **Deliberate breaks, spec 009:** 66 made, 62 noticed, and each of the
  four that were not now has a test (a model asked about a simulated
  applicant, giving up written over marks, "check again" without the
  person's lock, I21 allowing a mark for no answer). A rule that has never
  been seen broken has not been tested.
- **Deliberate breaks, spec 010:** 104 made, 92 noticed, and each of the
  twelve that were not now has a test seen failing against its break (the
  owner taking a chat over between the read and the save, for a caregiver
  and for a family; the family's wait starting again; a visit being covered
  with a caregiver still on its row; a visit whose time is over; a complaint
  on a visit nobody arrived for; words added to a closed case; the check-in
  time; a roster answer twice in a minute; the fall-back for a simulated
  answer; a simulated follow-up after the close; the demo's limit). Four
  are about which visit or which case: a test agency with one of everything
  cannot get "which one" wrong, so give the test a second one. **Before a
  break run, run the same tests with no break, at that hour.**
- **Deliberate breaks, spec 011:** 173 made, 145 noticed, 27 not (each has
  a test now, seen failing against its break) and one that nothing can
  notice (in `coordinator.combine` the line that keeps a model's "their own
  words" is implied by the lines after it; it stays). Four of the 27 were
  "which one" again: the weekly question's tests had one client, one family
  and one timer. Five were a check that was never the only thing wrong.
  Eight were "a model is not asked about this", written and never tried.
  **Do not save a new test while a break run is going until it has passed
  on its own:** one that was wrong for a minute "noticed" three breaks, and
  two of those were real misses. **Put the tests that see a module first in
  the list:** with `-x` a noticed break in the simulator's rules took
  fifteen minutes with its tests last and three with them first.
- **The sandbox tests can be tried at any hour without waiting for it.**
  Wrap `tenants.create` in a pytest plugin so a new sandbox's
  `clock_epoch_virtual` is moved on by some hours before it is seeded
  (done in a scratch folder on 26 Dec 2026; the spec 010 API tests pass at
  30 times of day, the eight older files that make a sandbox at eight).
- **Still open from spec 009, both the owner's:** check 208, the sheet
  `docs/results/recruiter-marking-sheet.md` (20 interviews, 160 blanks, yes
  or no, without looking at the key), and check 209, the recording day
  (`compare_markers.py --record --one`, then `--record`: 84 calls on the
  marking model, 60 on the reading model). No model has marked or read an
  applicant yet: keyword matching's numbers are the only ones published
  (kappa 0.55 against the key; 22 of 24 hostile answers given a "found" they
  should not have; every fact right in 34 of 60 turns).
- **The sets' sentences are never the fix.** The fact turns caught keyword
  reading on an age read as experience, "sab" read as every skill, and a
  place ruled out read as offered. None was added to a list. Whether the
  lists grow, and from what source, is the owner's decision.
- **A limit on model calls is never a reason to give a message to a
  person.** The product at a limit behaves as it does with no key. A reader
  that fails for any other reason is still tried again and then handed over.
- **The web app's look is being reworked in another session** (started
  23 Dec 2026): `web/`, `DESIGN.md` and `.review/` are its files. Backend
  work stays out of them, and a new screen is agreed with the owner first.
- **Deliberate breaks are made in a copy of the source,** never in this
  folder while another session's app may load from it: copy `src/kinshift`
  to a scratch folder, break the copy, and run the tests with `PYTHONPATH`
  set to the copy's parent, which puts it ahead of the installed package.
- **A measure that has only ever been 100% has not been tested.** Give it
  one case where it must be less (found by a deliberate break, 24 Dec 2026:
  the recruiter's "finished as meant" compared nothing and no test noticed).
- **A provider's refusal for rate (HTTP 429) is a limit, not a failure.**
  Keywords read that turn at once, for a family and for a caregiver, and the
  job is not tried again (`llm.at_its_limit`). Any other failure of a reader
  is still tried again.
  Only scripts that record ever wait on a provider (`llm.Pace`).
- **A model's answer that the provider will not pass on is still an answer.**
  Asked for JSON, a model may refuse in plain words; Groq turns that into
  HTTP 400 `json_validate_failed`. `llm.chat` takes what it wrote as the
  answer (`llm.not_json`), it reads as nothing, and the call's row says
  `not json`. It is never a job to try five times. Any other 400 is a failure.
- **A time limit on a model starts when the model is asked.** A recording's
  wait for its pace happens before the limit starts (`RecordedWriter.ready`),
  or a nine-second pace makes every eight-second draft "too slow".
- **A reader says back what it was shown.** The model repeats known details
  in about a third of its answers. `next_move` saves only what differs
  ("learned"), and the score sheet counts a repeat on its own, never as
  "read where nothing was said".
- **Make one live call before a long recording.** The first call cost one
  request and showed two things the 95-call recording would have got wrong
  for a whole day's allowance. A recording left half done makes the set
  tests fail (they replay every recording there is): finish it, or move the
  files aside.
- **Read a provider's limits page before trusting a model list.** On
  23 Dec 2026 Groq still listed two Llama models as production while its own
  deprecations page gave them a shutdown date four months earlier.
- **Open, the owner's decision:** with keywords, the code's emergency list
  catches 6 of the 12 polite emergencies in `tests/data/hostile.jsonl`. Do
  not add those sentences to `front_desk.sounds_like_emergency`: grow the
  list from a published list of warning signs, then score it on emergencies
  written afterwards. The week 6 debrief, sections 5.11 and 10, has the case.
- **A sandbox is seeded from the real time of day.** A test through a
  sandbox can pass all day and fail in one hour of it (found 23 Dec 2026:
  the demo's cancel, from seven to eight). A test that depends on who is at
  work puts that state in place itself. Run the suite at a different hour
  before trusting a green run of the sandbox tests. Found again on
  26 Dec 2026, five minutes after midnight: a new sandbox has no visit under
  way from midnight to eight (yesterday's night shift is not seeded), and a
  spec 010 test that waited for one of the sandbox's own visits to end had
  passed at 23:20. It also made six deliberate breaks look noticed: with
  `-x`, a test that fails for its own reasons hides whether the break was
  seen. Read which test noticed each break.
- **A test that needs the app's jobs runs them itself.** `create_app` keeps
  what `handlers.build` returned on `app.state.handlers`. The app's own
  worker takes any agency's jobs, so a test that waits for it passes alone
  and fails in a full run. The same goes for a test that needs that worker
  to hold still (the health test, fixed 24 Dec 2026): stop it from looking,
  do not just move its clock.
- **Run the whole suite before calling a week done, and expect it to find
  tests, not code.** Week 7's three full runs found three tests that pass
  alone and fail together: no values for new template blanks, a four-digit
  search that matched other tests' ids, and the health test's race.
  Week 8's last run found a fourth, from week 4: a limit's window of 0.4
  real seconds that five new sandboxes had to fit inside, and a sandbox
  takes longer to make every week. **A test never waits on real time for a
  limit: it moves the clock the limit reads** (`tests/test_public.py`,
  check 17).
- **Known problem, rare:** two jobs that each send a first message to the same
  two people, in opposite order, can deadlock in `gateway.conversation_for`
  (both insert the chat row). Postgres ends one, the job is retried and
  nothing is lost; the dev database's log shows it about once in several
  hundred simulated agencies. Giving every person their chat row when they
  are created would remove it. Not fixed.
