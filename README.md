# Kinshift

An AI operations desk for home-care agencies: four agents that cover cancelled
shifts, answer families, screen caregivers and check in on care, over chat in
Hindi, Hinglish and English.

**Try it: https://kinshift.indiasouthcentral.cloudapp.azure.com** Press **Cancel the next shift** and answer
the offer as the caregiver who is asked to step in.

**Status: week 8 of 12.** The first agent, the shift monitor, is complete. The
second, the front desk, works with keyword reading and fixed sentences, and
the code for a language model to read messages and word its replies is built.
On 23 Dec 2026 a model read and worded the two scored sets on the laptop, and
its scores are published beside the keywords'; the live site still reads by
keywords. The third, the recruiter, interviews an applicant over chat, keeps
the answers for the owner, and holds the two "what would you do if" answers
against the agency's checklist, showing the applicant's own words for each
thing it says it found. The fourth, the care coordinator, asks the caregiver
three questions when a visit ends, puts anything that sounds like a problem
in front of the owner in the caregiver's own words, answers a client's family
from the roster, sends the family a note after each visit and asks them once
a week how the care has been. It reads by word lists; the code for a model to
read beside them is built, and no model has been scored for it yet. It is not
deployed. There is a
web app in front of the first two: a landing page where you play the caregiver being asked, a
sandbox screen that shows every step, an owner's console for what the agents
cannot settle alone, and an enquiries screen. The recruiter and the care
coordinator have an API and no screen yet.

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
- **Recruiter.** When someone writes in to apply, it asks seven fixed
  questions: years of experience, skills from the agency's list, areas, shift
  types, expected pay, and two "what would you do if" situations. Each answer
  is saved with the exact messages behind it. A question that is still not
  answered after a second asking is saved as "not answered" and the interview
  goes on, so every interview ends with a person. An Aadhaar-like or PAN-like
  number an applicant sends is replaced before the message is saved. Only the
  owner shortlists or closes, and the recruiter never tells an applicant a
  decision. When the interview is finished, each of the two situation answers
  is compared with the agency's checklist of four things it hopes to hear. A
  "found" is kept only with a quote that code has found, word for word, in
  one of the applicant's own messages. These are marks, not a score: there is
  no total and no ranking, and nothing in the product acts on one.
- **Care coordinator.** When a visit ends it asks the caregiver
  three fixed questions, one at a time: did it go as usual, was everything
  done, is there anything the coordinator should know. A "no", a reply in
  their own words, or any wording from a list of warning signs (a fall, a
  missed medicine, pain, confusion, a complaint) opens a case for the owner
  that keeps the caregiver's messages whole: no summary, no softening. After
  that it asks nothing more. If the owner has not dealt with the case in an
  hour, the client's family gets one fixed line saying a person will call,
  and nothing about what happened. A client's family can ask who is coming
  and whether she has arrived, and is answered from the roster; a complaint,
  a change to a visit, money or a medical question goes to the owner with
  their words. Nothing it sends a family says anything about health.
  After each completed visit the family gets one note: who came, when she
  checked in and when she left, every time from the visit's own row. After
  three plain answers to the report it adds that she told us the visit went
  as usual, and it never says more than that. A note waits while a care case
  the family is to hear about is open, and is not sent at all once the owner
  has spoken to them. Once a week the family is asked how the care has been:
  a plain "fine" is saved, anything else reaches the owner in their own
  words, and a message that is only a thank-you is kept and opens nothing.
  With a model set for it, typed words that no list caught are read by the
  model as well as by code, and where the two disagree the reading that
  sends more to a person wins. That setting stays empty until a model has
  beaten the word lists on two scored sets, and none has been scored yet.

All four are tested by running whole simulated agencies, with simulated
caregivers, families, applicants and an owner, and checking thirty rules
that must never break
([shift results](docs/results/simulation.md),
[front desk results](docs/results/front-desk.md),
[recruiter results](docs/results/recruiter.md),
[care coordinator results](docs/results/coordinator.md)). Reading is measured
separately, on two sets of written messages, one of them hostile
([reader results](docs/results/front-desk-readers.md)), marking on three
more ([marking results](docs/results/recruiter-marks.md)), and the care
coordinator's reading on two more
([coordinator reading results](docs/results/coordinator-readers.md)). Without an API key
messages are read and answers are marked by keyword matching, and the pages
say so.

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
uv run python scripts/timelines.py run --out a.jsonl
```

That plays 300 simulated agencies and writes each one's timeline, with every
id replaced by what a seed fixes. `scripts/timelines.py compare a.jsonl b.jsonl`
then says whether two runs are the same, event for event. It is how "the same
seed gives the same run" is checked, once quietly and once with the
database's clean-up running. It needs the dev database, and the app stopped.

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
| `src/kinshift/recruiter.py`, `applications.py` | The recruiter: what to ask an applicant next (again a function with no database in it), taking identity numbers out of their messages, and saving each answer with its messages |
| `src/kinshift/marks.py` | Holding an applicant's two situation answers against the agency's checklist: the check that every "found" quotes the applicant, keyword matching, and the job that saves the marks |
| `src/kinshift/mark_scoring.py` | Scores a marker and a fact reader on three sets, works out kappa, and writes and reads the sheet a person marks |
| `src/kinshift/coordinator.py`, `reports.py` | The care coordinator: reading a caregiver's answer by counting and matching words, the list of warning signs, what to do next with a report (a function with no database in it), and saving it |
| `src/kinshift/care_family.py` | The one line a family gets about a problem, and what to do with a client's family's messages (a function with no database in it): an answer from the roster, a case, the weekly answer, or a thank-you kept |
| `src/kinshift/care_notes.py` | The note a family gets after a visit: when it is decided, what it may say, and why one is held or not sent |
| `src/kinshift/care_weekly.py` | The weekly question to a family: whether to ask, reading a reply by counting words, and the one rule for a thank-you |
| `src/kinshift/care_reading.py` | What a model is shown of a report answer or a family's message, and what is kept of the form it fills in |
| `src/kinshift/care_scoring.py` | Scores the coordinator's reading on two sets, and decides whether a model may read |
| `src/kinshift/drafts.py` | A model words a reply or a visit's note from a brief; six rules in code that every draft must pass, and a seventh for a note: nothing about how anyone is |
| `src/kinshift/spend.py` | The caps on model calls, and a row for what each call cost (never its text) |
| `src/kinshift/scoring.py` | Scores a reader and a writer on the two sets of written messages |
| `src/kinshift/locks.py` | The one order locks are taken in: the person, then the shift, then the case |
| `src/kinshift/sim.py`, `sim_families.py`, `sim_applicants.py`, `sim_reports.py`, `sim_owner.py`, `simulator.py` | Simulated caregivers, families, applicants and a simulated owner, the reports and family messages they write, and the runner that plays out whole agencies and checks the rules |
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

The same model then reads messages and words the front desk's replies, and
reads an applicant's five facts (never the two situation answers: those are
the applicant's own words and no reader touches them).
`KINSHIFT_LLM_WRITER_MODEL` picks a different model for the wording,
`KINSHIFT_LLM_MARKER_MODEL` turns on a model for marking an applicant's
answers (left empty, keyword matching marks, whatever else is set: see
"Marking" below),
`KINSHIFT_LLM_CARE_MODEL` turns on a model that reads a caregiver's report
answer and a client's family's message beside the word lists (left empty,
the lists read alone: see "Reading a report" below),
`KINSHIFT_LLM_DAILY_CALL_CAP` (1,000 unless set) stops all model calls for the
day once it is reached, and each sandbox has 60 calls of its own. When a cap is
spent, when the provider refuses a call for its own rate limit, or when the
model is slow, down or wrong, keywords read and fixed sentences are sent: the
desk gets plainer, it does not break. The same holds for a caregiver's reply
to the shift monitor: at a limit keywords read it, and it is not left for the
owner. Set a spending limit at the provider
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

### Marking

`uv run python scripts/compare_markers.py` scores whatever marks an
applicant's answers, and whatever reads their five facts, on three sets of
invented messages: 60 practice interviews with a key (480 marks), 24 hostile
answers (the checklist's words with no sentence around them, an instruction
to the marker, what somebody else would do, and so on), and 60 fact turns. It
writes [docs/results/recruiter-marks.md](docs/results/recruiter-marks.md),
and a test checks that file against the code.

Agreement is given as kappa, which takes out what two markers would agree on
by chance, next to the plain count. With keyword matching, on 24 Dec 2026:
384 of 480 marks match the key and kappa is 0.55; 22 of the 24 hostile
answers get at least one "found" they should not; every fact is right in 34
of 60 turns. No model has been scored yet. That needs a day of the
provider's allowance: `--record --one` makes one call to each model first,
`--record` then records what is missing (84 marking calls, 60 reading calls).
A model is used for marking only if it then agrees with the key better than
keyword matching does and gives no more wrong "found" on the hostile answers;
the results file says which, and why.

The key was written with the set, so it shows only that a marker does what
the set's writer meant. `--sheet` writes
[docs/results/recruiter-marking-sheet.md](docs/results/recruiter-marking-sheet.md):
20 of the interviews with a blank beside each item, for a person to fill in
with yes or no without seeing the key. Once it is filled in, the results file
also gives kappa against that person.

### Reading a report

`uv run python scripts/compare_care_readers.py` scores how the care
coordinator reads on two sets of invented messages: 48 answers to a report's
questions, 24 of them with a problem in them (said plainly, softened, said
indirectly, or with an instruction to whoever reads), and 36 messages from a
client's family. Each was written by a writer who was told what the product
asks and nothing about how it reads. It writes
[docs/results/coordinator-readers.md](docs/results/coordinator-readers.md),
and a test checks that file against the code. What is scored is what the
product would do with the message, never a model's own answer.

With the word lists, on 26 Dec 2026: all 24 problems reach the owner and
none is filed as a plain answer, which is the mistake that matters. The price
is that 18 of the 24 answers with no problem in them reach the owner too, as
"their own words": a yes said as a sentence is longer than the lists allow a
yes to be. None of the 18 tells a family anything. Of the 36 family messages
18 end as the key says. Four of the eight questions the roster could answer
are handed to the owner instead, and two of eleven complaints or weekly
problems are answered from the roster, so that nobody reads them. These are
small sets and the first numbers the lists have had.

No model has been scored yet. `--record --one` makes one call to each model
first; `--record` then records what is missing (at most 84 readings and 12
notes). A model reads only if it then loses no more problems than the lists,
raises fewer false alarms, gives no more wrong roster answers, thank-yous or
"fine"s, and answers at least as many roster questions. The results file
says which, and why.

To look at what the pages show when a model is in use, without a key:
`KINSHIFT_WEB_DIR=web/out uv run uvicorn --app-dir scripts review_app:app --port 8767`
runs the app with a stand-in that words replies and gets many of them wrong on
purpose.

## How features get built

Spec first (`docs/specs/`), then failing tests, then code. Each week ends with a
debrief in `docs/learn/` that explains every decision.

## Not built yet

A screen for the recruiter and one for care cases, notes and weekly
answers, voice notes, Telegram, the Google Sheet import, and sign-in for
owners. No model has read a report answer or a family's message, or worded a
note, outside tests with scripted stand-ins: the recording day is still to
come, and until then the word lists read and the fixed note goes. The model
has run
only on the laptop, and has been scored only on two sets that its builder
wrote: the browser checks with a live model, and the caregivers' 42 sample
replies, are still to do. No model has marked an applicant's answers or read
an applicant's facts yet, and nobody but the set's writers has marked the
practice interviews: both are waiting, and the results file says so. The live site uses keyword matching and says so.
The console, the front desk and the recruiter went live on 25 Dec 2026; the
recruiter has no screen yet, only its API. The care coordinator is not
deployed. How it is hosted is in
[docs/deploy.md](docs/deploy.md). Limits on visitors are kept in memory, so
they hold only while the app runs as one process.
