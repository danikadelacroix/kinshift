# Week 3 debrief: finishing the shift monitor, and letting a simulator attack it

Read this with [spec 002](../specs/002-reminders-check-in-and-simulation.md),
section 6 of [spec 001](../specs/001-shift-monitor-refill.md), and the code open.
Week 2 built the refill flow. This week did three things: fixed six holes found
by reviewing week 2, added everything that happens between "booked" and "shift
finished", and built a simulator that plays out whole agencies and checks rules
that must never break. The simulator then found six more bugs.

## 1. Where things stand

The shift monitor now covers a shift from booking to the end:

| When | What happens |
|---|---|
| 2 hours before | The caregiver gets a reminder and is asked to confirm |
| 1 hour before | No answer: the shift opens and a search starts, as if they had cancelled |
| From 30 minutes before | "Pahunch gayi" checks them in |
| 15 minutes after the start | Nobody checked in: a search starts with a 30-minute limit, and the family is told at once |
| End time, or "Nikal rahi hoon" | The shift is completed |

| Piece | File |
|---|---|
| Reminders, confirmation, check-in, no-show, check-out | [shift_monitor.py](../../src/kinshift/shift_monitor.py) (`schedule_shift_timers`, `shift_timer`, `attend`) |
| Simulated caregivers with fixed habits | [sim.py](../../src/kinshift/sim.py) |
| The scenario runner and the eight rules | [simulator.py](../../src/kinshift/simulator.py) |
| Running many scenarios | [run_simulation.py](../../scripts/run_simulation.py), results in [simulation.md](../results/simulation.md) |
| New columns | [0003_week3.py](../../migrations/versions/0003_week3.py) |
| Tests for the holes | [test_holes.py](../../tests/test_holes.py) |
| Tests for this week's behaviour | [test_check_in.py](../../tests/test_check_in.py), [test_invariants.py](../../tests/test_invariants.py) |

Numbers: 119 tests (75 at the end of week 2), about 6,500 lines including tests.

**Moved to week 4:** the Next.js front end and the first deployment. You chose
to finish the agent first.

**Still not done:** no real model has read a message. There is still no API key
in the project.

## 2. The simulation results, and what they do and do not show

The final run, with all fixes in: 2,000 simulated agencies (seeds 1000 to 2999),
24,000 shifts, about 631,000 timeline events, in 524 seconds.

| Measure | Result |
|---|---|
| Runs that broke any of the eight rules | 0 of 2,000 |
| Shifts that needed cover | 10,778 |
| ... that ended with a caregiver | 7,965 (73.9%) |
| ... where someone who could be asked would have said yes | 8,534 |
| ... and of those, covered | 7,913 (92.7%) |
| Search start to confirmation, median | 7 minutes |
| Search start to confirmation, 90th percentile | 14 minutes |
| Duplicate deliveries injected and ignored | 15,786 |

Earlier runs on the way there: 300 runs found 3 breaks, 2,000 runs found 1, each
fixed (section 6).

What this shows: under duplicate deliveries, replies landing together, late
replies, silent caregivers and no-shows, the system's own rules held in every
run of the final code. What it does not show:

- **Nothing about real caregivers.** Every probability (how often someone says
  yes, stays silent, fails to turn up) is a number I chose. The fill rate is a
  property of those numbers and of a small agency (14 caregivers, 6 clients).
- **Nothing about reading messages.** Simulated messages carry their meaning
  with them and skip the reader, so the simulation tests decisions, not
  understanding.
- **Not every kind of fault.** It injects duplicates, simultaneous replies and
  late replies. It does not crash workers mid-job or make the reader fail; those
  are covered only by individual tests.
- **The plan said 10,000 runs. The final run was 2,000**, because each takes
  about a quarter of a second and the session had a ten-minute limit per
  command. `--runs 10000` works; it takes about 45 minutes.
- **621 shifts (7.3%) that someone would have taken still went uncovered.** I
  have not investigated why. The likely causes are the
  willing person being in a later wave than the deadline allows, or answering
  after it. That is the first thing to look at next.

## 3. How it was built

Same order as week 2, with one addition.

1. **Review before planning.** Before writing anything new I re-read week 2 as
   if someone else had written it and listed what was wrong. Six holes; three
   were real bugs that could be triggered from the test page.
2. **Spec.** Spec 001 was amended (section 6) and spec 002 written. You approved both.
3. **A failing test per check**, seen failing, then the code. The hole tests
   went from 8 failed to 83 passed overall; the check-in tests from 1 failed and
   13 errors to 97 passed.
4. **New this week: the simulator as a second kind of test.** A normal test says
   "in this situation, this must happen". An invariant says "whatever happens,
   this must never be true". You cannot list every situation, so you generate
   thousands and check the invariants after each.
5. **Every bug the simulator found became an ordinary failing test first**
   (`test_found_by_the_simulator_...`), then a fix, then a row in spec 002
   section 6. The simulator finds bugs; plain tests keep them fixed.

## 4. Follow one no-show through the code

1. When a shift is booked, `schedule_shift_timers` puts four jobs in the queue:
   reminder, confirm deadline, no-show, end. Each is due at a time on the tenant
   clock and carries the id of whoever was booked.
2. Two hours before, `shift_timer` runs the reminder: it sets `reminded_at`,
   records `shift.reminder_sent`, and queues the message.
3. The caregiver answers "Haan aa rahi hoon". The reader fills in the form
   `intent = confirm, about = own shift`. `attend` locks the person, then the
   shift, and marks it confirmed.
4. One hour before, the confirm-deadline timer runs, sees the shift is
   confirmed, and does nothing.
5. Fifteen minutes after the start, the no-show timer runs. The shift is still
   `confirmed`, not `checked_in`, so `_open_unattended` opens it with
   `opened_because = 'no_show'`, tells the family, and calls the same
   `start_search` as a cancellation, with a 30-minute limit instead of 45.
6. From here it is week 2's flow: rank, ask in waves, confirm the first yes.
7. If the original caregiver now says "Pahunch gayi" and nobody else has been
   confirmed, `attend` gives the shift back and withdraws the open offers. If a
   replacement was already confirmed, the replacement keeps it and the owner is told.

## 5. Decisions, and why

### 5.1 Timers are jobs that look again when they fire

Each timer is a row in the jobs table, due at a time. When it fires it does not
trust what was true when it was set: it locks the shift and checks the state and
who is booked. If the shift has passed to someone else, the timer does nothing.

*Alternative:* cancel the timers whenever a shift changes. That means every code
path that changes a shift must remember to cancel the right jobs, and one
forgotten path sends a reminder to the wrong person. "Let stale timers fire and
do nothing" has no such list to keep correct.

### 5.2 Silence before a shift is treated as a cancellation

Not answering a reminder is not proof of anything, but waiting until the start
to find out leaves no time to find a replacement. So silence one hour before
starts a search, and the caregiver can still take the shift back by confirming
or arriving while the search is running.

*Alternative:* only act on a no-show. Safer for the caregiver, worse for the
client. The reclaim rule is what makes the earlier search tolerable.

### 5.3 The family hears early in exactly one case

Week 2's rule was that the family hears only when something is definite. A
no-show breaks that on purpose: the shift has started, the family is already
looking at the door, and silence is worse than "we are finding someone".

### 5.4 One lock order: the person, then the shift

Hole H2 was a caregiver accepting two clashing offers at the same moment. Each
accept locked its own shift, checked "is this person busy?", saw no, and
confirmed. The fix is to lock the person's row first, so two actions by one
person run one after the other, then re-check for a clash.

Two locks create a new risk: if one piece of code takes shift-then-person and
another person-then-shift, each can hold what the other is waiting for, and
both wait for ever (a deadlock). The defence is a rule with no exceptions:
person first, then shift. It is written in `CLAUDE.md` so it survives.

### 5.5 A failed job must be loud

Hole H3: if reading a message failed five times, the job was marked failed and
nothing else happened. Now each kind of job can have an `on_failure` hook. A
message that cannot be read gets a holding reply and the owner is told; a search
timer that fails escalates the shift. And every failure records `job.failed`.

The general point: in a system built on background jobs, "the job failed" is an
event in the product, not a line in a log.

### 5.6 Say exactly what the privacy rule guarantees

Hole H5: the spec said the model never sees a name or phone number, but a
person can type a phone number into their own message. The fix has two halves:
mask runs of seven or more digits before the reader sees the text, and reword
the rule to say what is actually true (labels carry no names or numbers; digits
are masked; other free text goes as typed). A rule that claims more than the
code does is worse than a modest one, because someone will rely on it.

### 5.7 Simulated people have fixed habits drawn from a seed

Each simulated caregiver has a persona: how fast they reply, how likely they are
to say yes, to confirm, to turn up. All of it comes from a hash of the seed and
stable facts (phone number, client, shift time). Same seed, same run.

That repeatability is the whole value. A failure that says "seed 25 broke rule
I2" can be replayed and traced. A failure from real randomness can only be
described.

It also gives an honest measure. Because each persona's answer to each shift is
fixed, the runner knows whether anyone who could be asked *would* have said yes.
A shift nobody would take is not the system's failure; a shift someone would
have taken and that still went uncovered is.

### 5.8 The simulator may only send messages

It would be easy to have the simulator set a shift to "cancelled" directly. Then
it would be testing a path no real user takes. Everything it does goes through
the same gateway as a real message; it has no other access. That is also why
its findings are believable.

### 5.9 Invariants are checked with SQL after the run, not inside the code

The eight rules are queries over the final database: two accepted offers for one
shift, one caregiver on two shifts without rest, a shift left open, an offer to
someone a hard rule excludes, a confirmation without a family message, an
unfinished job, a message into a chat a person has taken over, the same message
twice within a minute.

*Alternative:* assertions inside the application. Those only check the paths you
thought of. A query over the end state does not care how the state was reached.

### 5.10 "Do not repeat yourself within a minute" lives in the gateway

Three of the simulator's findings were the same shape: two parts of the system
each had a good reason to tell someone the same thing seconds apart. Rather than
make each part aware of the others, `queue_reply` takes `not_if_just_said`, and
drops a message identical to one sent to that chat in the last minute.

This is a blunt tool, used for three specific messages only. See weaknesses.

### 5.11 The no-show button adds a shift instead of jumping the clock

The first idea was to jump the sandbox clock past a shift's start. But the clock
is shared by the whole agency: jumping it makes every reminder and deadline for
every shift in between due at once, and they would all be treated as ignored.
The button instead adds one short shift starting in 20 sandbox minutes, booked
to a free caregiver, and removes only that person's simulated arrival. The
ordinary no-show timer does the rest about 35 seconds later.

## 6. What went wrong

**The same seed gave two different days.** The first simulator test failed
immediately. Two causes, both the same mistake: the dice were keyed on database
ids, which are random each run, and ranking broke ties by id. Fixed by keying
on phone numbers and shift times and adding a stable tie-break to ranking.
*Lesson: anything that must be repeatable cannot depend on a generated id.*

**Six bugs I had not thought of**, all in code whose tests were passing:

| What the simulator found | Why no test caught it |
|---|---|
| A caregiver whose shift was being covered accepted another shift, then turned up for the first and got it back: two shifts at once | I had flagged this one as a suspicion before the simulator existed, but had no test. It needs three steps in a particular order |
| The 8-hour rest rule ignored shifts that had already finished, so someone ending a day shift could be given the following night | The week 2 test for rest used two future shifts |
| A replacement confirmed after the shift had started was declared a no-show within the same minute | Found by reading the trace of the bug above, not by a rule. The no-show timer was "15 minutes after the start", which had already passed |
| A caregiver was told "filled" twice within seconds | Two code paths, each correct alone |
| Two shifts at the same hour and area produced two identical offer messages | 3 runs in 300. Needs a coincidence in the data |
| The holding reply was sent twice within a minute | 1 run in 2,000 |

The last two are the argument for running thousands: at 3 in 300 and 1 in 2,000
they would never show up by hand.

**The demo agency turned out to be too tight.** In the browser, every cancelled
night shift ended with the owner being told. Only three people could be asked:
with 25 clients each keeping one caregiver busy every day, few of the remaining
15 passed the gender, shift-type and rest rules. Week 2 hid this because its
simulated caregivers always said yes. The sandbox now uses 16 clients, which
left 15 people to ask in the check I ran. This was a data problem, not a code
problem, but it would have made a bad demo.

**One simulation run was spoiled by my own app server.** A 1,500-run pass
reported three runs with jobs left in the queue. Replaying those seeds gave
clean results nine times out of nine. The cause: the app I had started for the
browser checks was using the same database, and its worker takes jobs for every
tenant, so it was picking up the simulator's jobs mid-run. With the app stopped,
2,000 runs were clean. I inferred this from the replays and the timing; I did
not catch the app's worker in the act. *Lesson: run the simulation against a
database nothing else is serving.* It is also a real limit of the design: a
worker has no way to say "these tenants are not mine".

**I changed the board and broke an older test's assumption.** The board now
shows shifts under way, so "every shift on the board is scheduled" was no longer
true. The test was updated; the behaviour change was intended.

## 7. Honest weaknesses

- **No real model, still.** Everything about understanding messages rests on a
  keyword reader that scored 38 of 42 on the samples.
- **The fill rate is not a result about the world** (section 2).
- **The gap on fillable shifts is unexplained** (section 2).
- **"Not twice in a minute" compares exact text.** It will not catch two
  differently worded messages that mean the same, and it would wrongly drop a
  legitimate identical message within the minute. Used for three messages only.
- **The clash refusal was not seen in the browser.** I cancelled three shifts at
  once and nobody ended up on two, but no simulated person happened to say yes
  to two, so the refusal itself only ran in tests and in the simulation.
- **The owner still has no console.** Escalations and conditional yeses produce
  an `owner.notified` event and nothing an owner can act on.
- **Reclaim can be unfair to the replacement** who was asked, was about to say
  yes, and is told the shift is no longer needed.
- **A late replacement gets a flat 45 minutes** to arrive, whatever the distance.
- **One process.** Three workers in one test is not the same as several
  machines; nothing has run outside this laptop.
- **A no-show search has 30 minutes and the same waves as a cancellation.** A
  real agency would probably ask more people at once when the family is waiting.

## 8. Interview questions

1. *How do you test a system where the bugs come from timing?* Make time a
   value the test controls (the tenant clock), make randomness come from a seed,
   then generate many scenarios and check invariants over the end state.
2. *What is an invariant, and how is it different from a test?* A test fixes the
   situation and checks the outcome. An invariant fixes a property and checks it
   in every situation. Give one from this project.
3. *Your simulator found a bug in 1 of 2,000 runs. What do you do?* Replay the
   seed, trace it, write the smallest ordinary test that reproduces it, see it
   fail, fix it, keep the test.
4. *Two requests from the same user arrive at once and both pass a check. How do
   you stop both succeeding?* Serialise on something they share (lock the
   person's row), then re-check inside the lock. Why is re-checking needed?
5. *What is a deadlock and how did you avoid one?* Section 5.4.
6. *Why let stale timers fire instead of cancelling them?* Section 5.1.
7. *Your duplicate-delivery handling: how do you know it works?* The gateway
   saves each message once by its external id and records `message.duplicate`;
   the simulation injected thousands and the "same message twice" rule held.
8. *What does your fill rate number mean?* Be ready to say what it does not
   mean. An interviewer will respect "this measures my rules against behaviour I
   made up" far more than a confident 93%.
9. *Why did the same seed give different results at first?* Section 6.
10. *Where would this break with ten times the load?* One Postgres, one process;
    the person lock makes one caregiver's actions serial, which is fine, but the
    board query and the per-tenant clock function are called constantly.

## 9. Try it yourself

1. Run `uv run python scripts/run_simulation.py --runs 50 --first-seed 1` and
   read `docs/results/simulation.md`.
2. In `shift_monitor.py`, remove `'completed'` from the `CLASH` rule. Run
   `uv run pytest tests/test_invariants.py`. Does any seed catch it, and under
   which rule? If none does, try more seeds with the script. Put it back.
3. In `attend`, swap the two lock lines so the shift is locked before the
   person. Do the tests still pass? (They may. That is the uncomfortable thing
   about deadlocks: explain why a passing test proves little here.)
4. Add a ninth rule to `simulator.check`: no offer is ever sent for a shift that
   has already started more than 30 minutes ago. Does it hold?
5. Start the app, press "A caregiver does not turn up", and match each line on
   the timeline to a step in section 4.
6. Find out why some fillable shifts go uncovered (section 2). Start by printing,
   for one such shift, each person asked, when, and what they would have said.

## 10. What comes next

Week 4: the Next.js front end and the first deployment. Before or alongside it:
the owner's console (the system now hands several kinds of problem to the owner
and nobody can act on any of them), and the first live model call, which needs your
personal API key in `.env`.
