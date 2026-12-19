# Week 4 debrief: a front end, a container, and a public link that is not public yet

Read this with `docs/specs/003-web-app-and-deployment.md`, `DESIGN.md` and
`docs/results/uncovered-shifts.md` open.

## 1. Where things stand

| Piece | State |
|---|---|
| Why 7.3% of fillable shifts went uncovered | Explained, no bug found (section 2) |
| Landing page: a live chat inside a drawn phone | Built, checked in a browser |
| Sandbox screen: board, timeline, chat, two demo buttons | Built, checked in a browser |
| API changes for strangers: limits, reuse, health, stream lifetime | Built test-first |
| Container image | Builds; ran against the dev database with the browser tests passing |
| CI workflow | Written; **has never run on GitHub** |
| Deployment to Fly.io and Supabase | Config and steps written; **nothing is deployed** |
| The 60-second target | **Not measured at a public link.** Locally, press to confirmed took about 8 seconds |

Tests: 132 backend, 97 web unit, 5 browser. Lint is clean on both sides.

The honest headline: week 4's goal was "a stranger opens a link". There is no
link yet. Everything up to the deploy command exists; the accounts, the card
and the passwords are the owner's to create, and that was put off.

## 2. The 7.3% gap

In 300 simulated agencies, 83 shifts had someone who would have said yes and
still ended uncovered. `scripts/explain_misses.py` replays the seeds and sorts
each miss by what happened to the willing person.

| Share | What happened |
|---|---|
| 40% | The willing person was asked, but their yes arrived after the search had ended |
| 36% | The shift was filled once, the replacement was lost, and willing people from the first search were never asked again |
| 24% | The only willing person was the replacement who then failed; the measure counted them as available |

None of these is a bug. The second is a design limit (people whose offers were
withdrawn are not re-asked). The third means the "fillable" measure over-counts,
so the true gap is smaller than 7.3%. Both are proposed for week 5 and not done.

The lesson: before tuning a number, find out what it is made of. A quarter of
this one was the ruler being wrong.

## 3. How it was built

Spec first again: `003` was written and approved before code. The owner then
supplied a design guide, which became `DESIGN.md`: one file of tokens, scales,
real copy and a ban list, read before any screen is touched.

Order of work: gap analysis, spec, API changes (each from a failing test), the
web scaffold, the landing page, a review, the sandbox screen, a review,
accessibility, browser tests, container, CI, hosting research.

Where test-first held and where it did not:

- **Held:** every API change in `tests/test_public.py`; the two fixes that came
  from reading the hosts' docs; the long-message overflow (a browser test
  written, seen failing, then fixed).
- **Did not hold:** the page components. The wording tests were written beside
  the code and proved afterwards by deleting a title. The first four browser
  tests were written after the pages they cover.
- **Passed first time, so proved by sabotage:** the token and contrast test. A
  raw colour, an off-scale size and a weak grey were planted to see it fail.

A test that has never failed has not shown it can. When a test passes on first
run, break the code on purpose before trusting it.

## 4. Follow one press through the code

The visitor presses "Cancel the next shift" on the landing page.

1. `Hero.tsx` calls `POST /api/sandbox` (a copy of the demo agency, or the
   visitor's live one), then `POST /api/demo/play`.
2. `demo/play` sends "I can't come" **as the booked caregiver, through the
   gateway**, like any other message, and writes the tenant setting
   `visitor_shift`. It changes no shift itself.
3. The worker reads the message, opens the shift, ranks replacements and sends
   wave one.
4. `sim.on_offer_sent` sees the shift is the visitor's. For the first offer it
   records `demo.visitor_plays` (who the visitor is, and two one-tap replies)
   and queues no simulated reply. Every other simulated reply to that shift is
   held back 30 sandbox minutes.
5. The page is listening on `/api/timeline/stream`. It sees `demo.visitor_plays`,
   then loads that person's real chat and shows it in the phone.
6. The visitor taps "Haan". That is `POST /api/chat/messages`: the same path a
   real caregiver's message takes. The shift monitor confirms exactly one.
7. The page sees `shift.confirmed`, reloads the board to learn who has the
   shift, and shows the real message the family was sent.

The page decides nothing. It never works out who won; it asks the board.

## 5. Decisions, and why

### 5.1 The web app is a folder of static files served by the API

Next.js is built with `output: "export"` and FastAPI serves the result.

*Why:* one address. The sandbox cookie is first-party, the live stream reaches
the API with no proxy in between, and one machine fits the budget.
*Alternative:* the web app on one host and the API on another. That needs a
cross-site cookie and a proxy in front of a long-lived stream: two problems
this size of product does not need. *Cost:* no server-side rendering, and two
Next.js features had to be switched off for static export.

### 5.2 The landing page is the product, not a picture of it

The first design was a wireframe with example bubbles. The owner rejected it:
it read as a presentation. The page became a real thread in which the visitor
plays the caregiver being asked.

*Why it matters:* every bubble is a message the system really sent or
received. Nothing on the page can drift from what the product does.
*What it needed:* one new endpoint and the 30-minute head start, both
test-first. *Risk:* a slow visitor loses the shift to a simulated caregiver.
That is shown honestly ("Neelam W. answered first") rather than hidden.

### 5.3 The simulator still only sends messages

Giving the visitor the first offer could have been done by reaching into the
offers table. Instead the simulator just stays silent for that person and
slower for the rest. The rule from week 3 survived a feature that tempted it.

### 5.4 A design file with tokens, and a test that enforces it

Every colour is a token in one file; Tailwind's own palette is switched off, so
`bg-zinc-100` does not exist. A test fails on any raw colour or off-scale size
outside that file, and on any text colour under 4.5 to 1 contrast.

*Why a test and not a rule in a document:* rules in documents are obeyed until
the first deadline. *Honest limit:* the test allows a short list of
square-bracket values (page widths, column templates); each is a decision, but
the list can grow quietly.

### 5.5 Screenshots are read, not just taken

Each screen was captured at 390 and 1440 wide, light and dark, and the images
were looked at before going on. What that caught, none of which a unit test
would have:

- "tonight" on a button when the next shift was at 8 am;
- a gendered one-tap yes offered to a man;
- "Reply sent" rows burying every decision in the timeline;
- columns that did not line up, and a cut-off name;
- a long unbroken message stretching the whole page sideways;
- one-tap replies still offered after the shift was gone.

### 5.6 Limits on strangers live in memory

Five new sandboxes per address per ten minutes, 200 live in total, kept in a
dictionary in the process.

*Why:* one process, so a dictionary is correct, and Redis would be a second
service to run and pay for. *Cost:* the counts reset on every deploy and are
wrong the day there are two machines. This is written in the config and the
deploy notes so it is not rediscovered the hard way.

### 5.7 Which header names the visitor depends on the host

The first version trusted the last entry of `X-Forwarded-For`. Fly puts the
visitor first and the app's own address last. On Fly that rule would have seen
every visitor as one address and refused everyone after five sandboxes.

*Fix:* a setting naming the host's own header (`Fly-Client-IP`).
*Lesson:* "behind a proxy" is not one thing. Read the host's documentation for
the header order before trusting any of it. This was found by reading docs,
not by a test, and would have been found in production otherwise.

### 5.8 The timeline hides delivery rows by default

The spec said every event. In practice "Reply sent" and "Messages read" were
half the rows. They are now behind a tick-box, and the spec was amended.

*Alternative:* keep the spec's wording. A spec is a record of intent; when a
screenshot shows the intent was wrong, change the spec in the open rather than
quietly diverge from it.

### 5.9 One machine, worker inside the API

The plan had the worker as its own process. At ₹500 a month there is one
machine, so the worker runs inside the API and the health check answers 503 if
the worker stops looking for work.

*Cost:* a deploy restarts both. The job queue already tolerates several
workers, so splitting them later is a config change.

### 5.10 Hosting: Fly.io and Supabase

Fly's 512 MB machine is $3.69 a month. Supabase's free Postgres stays awake.
Neon's free Postgres sleeps after five idle minutes and allows about 400
running hours a month; a worker that polls constantly would exhaust it.
Railway and Render came out over budget.

The interesting part: **the worker's polling decided the database.** A design
choice from week 1 (poll a jobs table) ruled out a host in week 4.

## 6. What went wrong

- **A replace hit two places.** A scripted edit matched a constant name twice
  and broke `sim.py`. Caught by lint in seconds. Edits now assert how many
  places they match.
- **A test waited on the wrong list.** The accessibility script waited for
  `ol li`, which matched the "how it works" list, so it tabbed through a page
  that had not loaded its chat. The result looked like a keyboard trap.
- **A test assumed event ids were per sandbox.** They are global. The test was
  wrong, not the code.
- **Chrome kept closing.** One browser test failed twice with "browser closed".
  It was first reported as unexplained. Later it became repeatable: on this
  machine the installed Chrome, started by the test tool, quits 30 seconds
  after launch even on a blank page. Why is still unknown. The tests use the
  installed Chrome locally; the fix is to use the test tool's own browser, as
  CI does, which needs a download that has not been approved yet.
- **The dev database was found stopped** partway through. The cause was not
  found. It surfaced as a timeout in a screenshot script, not as a clear error.
- **Deployment did not happen.**

## 7. Honest weaknesses

1. Nothing is deployed, CI has never run, and the 60-second target is unmeasured.
2. Local browser tests are unreliable until the Chrome problem is fixed: any
   run over 30 seconds dies.
3. No model has read a message. The landing page says so in plain words.
4. Whether a visitor can forge `Fly-Client-IP` is not stated in Fly's docs.
5. The Supabase steps are from documentation, not from a run. Whether the
   migrations work as its `postgres` role is unknown.
6. The health check returns a bare 500 when the database is down, not a
   structured 503.
7. Error states in the screenshots were faked in the browser with the API's
   real wording; only "answered too late" was reached for real.
8. The page components have no unit tests of their own; they are covered by
   five browser tests and by reading screenshots.
9. No owner's console. An escalated shift still has nowhere to go.

## 8. Interview questions

1. *Why serve the front end from the API instead of a separate host?* Section 5.1.
   Be ready for the follow-up: when would you split them?
2. *How does the browser get live updates, and what happens when the
   connection drops?* Server-sent events over one long response. The log is in
   the database, so the page reconnects asking for "everything after id N".
   Why is that simpler than a websocket here?
3. *Your stream ends itself after ten minutes. Why?* So idle tabs do not hold
   connections for ever. Why does the page also close it when the tab is hidden?
4. *How do you rate-limit without Redis, and when does that stop working?*
   Section 5.6.
5. *How do you find a visitor's address behind a proxy?* Section 5.7. Why is
   the leftmost `X-Forwarded-For` entry never safe on its own?
6. *Your demo lets a stranger play a caregiver. How did you do that without
   special-casing the product?* Sections 4 and 5.3.
7. *How do you stop a design system from eroding?* Section 5.4.
8. *A test passed the first time you ran it. Is that good?* Section 3.
9. *Why did your choice of job queue affect your choice of database host?*
   Section 5.10.
10. *The app connects to Postgres as two roles. Why?* Migrations as the owner,
    the app as a role that owns nothing, so row-level security cannot be
    bypassed by the application.
11. *What in this project have you not verified?* Have section 7 ready. Saying
    it plainly is the answer.

## 9. Try it yourself

1. Start the app and press the landing page button. Match each thing you see to
   a step in section 4, using the sandbox screen's timeline.
2. Wait 40 seconds before answering. Who gets the shift, and where in `sim.py`
   is that decided?
3. In `web/src/components/Panel.tsx`, add `text-[#ff0000]` to a class name. Run
   `npm test` in `web/`. Which test fails, and what does it say?
4. In `globals.css`, change the light `--muted-foreground` to `#9a9a9a`. Which
   tests fail? Work out the contrast ratio by hand for one of them.
5. In `timeline.ts`, delete one title. Which test notices, and how does it know
   the full list of event types?
6. Start six sandboxes in a row from a private window. What does the sixth say?
   Restart the server and try again: why does it work now, and is that a bug?
7. Read `visitor_address` in `api/app.py`. Send a request with a made-up
   `X-Forwarded-For` with and without `KINSHIFT_TRUST_PROXY`. What changes?
8. `docker build -t kinshift:local .` and run it against the dev database using
   the command in `docs/deploy.md`. Which user does the process run as?

## 10. What comes next

1. Deploy (the owner creates the accounts; steps in `docs/deploy.md`), let CI
   run for the first time, and time the 60-second target at the public link.
2. Fix local browser tests by installing the test tool's own browser.
3. Week 5: the owner's console for escalations and conditional yeses; fix the
   "fillable" measure; re-ask people whose offers were withdrawn.
4. Still open from week 2: a first live model call, with a personal key.
