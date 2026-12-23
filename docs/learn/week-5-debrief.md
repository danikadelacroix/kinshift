# Week 5 debrief: the owner gets a desk

Read this with `docs/specs/004-owners-console.md` open (section 6 lists
everything that changed while building), and `DESIGN.md` for the screen.

## 1. Where things stand

| Piece | State |
|---|---|
| Cases: one thing waiting for the owner | Built test-first (`cases.py`, migration 0005) |
| The owner's actions: assign, search again, close unfilled, accept or turn down a "yes, but" | Built test-first (`owner.py`) |
| Taking over a chat and handing it back | Built test-first |
| Asking again the people who never got to answer | Built test-first (migration 0004) |
| The "fillable" measure | Fixed: only a shift's last search counts |
| A simulated owner, and two new rules checked after every run | Built; it found three real bugs (spec 004, section 6) |
| The `/console` screen | Built, checked in a browser, screenshots read at three widths, light and dark |
| Committed | **Yes, on 23 Dec 2026,** together with week 6 |
| Pushed, deployed | **No.** Migrations 0004 to 0006 have not run on the live database |

Tests: 292 backend (186 last week), 193 web unit (97), 9 browser (5). Lint is
clean on both sides. Each browser test was run on its own, because of the
Chrome problem from week 4, which is still there.

Simulation, with the app stopped (section 6 says why that matters):

- With a simulated owner and three workers: 300 agencies, 0 broke a rule.
  1,600 cases opened, 2,025 owner actions, 564 of them refused as out of date
  or not allowed. 87.6% of the shifts that needed cover ended with a
  caregiver.
- The agent alone: 2,000 agencies, 24,000 shifts, 0 broke a rule. 75.1% of the
  shifts that needed cover ended with a caregiver (73.9% on the same seeds
  before this week). Of the 8,352 that were fillable by the new measure,
  96.3% were covered.

Week 4 ended with "an escalated shift has nowhere to go". Now it has: a case
opens, the owner sees why, and every button on the case is an action the code
has already checked is possible.

## 2. What changed in the numbers, and why

Week 4 explained the 7.3% of fillable shifts that went uncovered as three
causes. Two of them were fixed this week, and they move the numbers in
different ways, so do not read the new figure as "the agent got better by X".

| Cause last week | What was done | Effect on the figure |
|---|---|---|
| 24%: the only willing person was the replacement who then failed | The measure was wrong. A shift is now "fillable" only if someone who could be asked in its **last** search would have said yes | The denominator shrinks. Nothing about the agent changed |
| 36%: willing people from the first search were never asked again | They are asked again, in different words, if their earlier offer ended without an answer from them | The agent really does cover more shifts |
| 40%: the willing person's yes arrived after the search had ended | Not fixed by the agent. This is what the owner's console is for: the shift is a case, and a late yes can still be used by assigning that person | No change in the agent-only figure |

The only figure whose meaning did not change is "ended with a caregiver". On
the same 2,000 seeds, with the same 10,778 shifts needing cover, it went from
7,965 to 8,098: **133 more shifts covered, 1.2 points.** That is the honest
size of "asking again". The other headline, 92.7% of fillable shifts covered
becoming 96.3%, is mostly the ruler: 305 fillable shifts still went uncovered.

The 87.6% with a simulated owner is not a result to quote. That owner assigns
people at moments drawn from dice. It shows the locks hold under pressure
(564 refusals, no broken rule), not how many shifts a real owner would save.

The old figure is kept in `docs/results/simulation.md` under "Earlier runs"
with its date, so the two rulers are never compared as if they were one.

## 3. How it was built

Spec first: `004` was written and approved with three defaults you chose (the
owner may assign anyone who does not clash; accepting a "yes, but" does not
change the shift's times; only people who never answered are asked again).

Then five slices, each from failing tests: cases, owner actions, chat
takeover, asking again and the measure, the simulated owner. Then the API, the
demo button, and the screen.

Where test-first held and where it did not:

- **Held:** every backend behaviour. Every bug the simulator found became a
  `test_found_by_the_simulator_...` before the fix. Every bug the browser
  found became a test first too: ten of them, listed in the spec.
- **Held better than last week:** the page components. Last week they had no
  tests of their own. This week they are rendered to a string and the string
  is checked (section 5.11), so "the trail names who each step is about" is a
  unit test, not something you have to open a browser to see.
- **Did not hold:** the first version of each screen component was written
  with its test beside it, not before it. And one of my new tests was simply
  wrong the first time (it looked for a class the loading rows never had). It
  failed for the wrong reason, which I only saw by reading the failure rather
  than counting it as "red, good".

The lesson this week: **a red test is only evidence if it is red for the
reason you think.** Read the failure message every time.

## 4. Follow one press through the code

Jyoti was asked to cover a shift and wrote "Haan par 9 baje ke baad" (yes, but
after 9). The owner opens the case and presses **Accept the condition**.

1. *How the case got there.* The reader filled in its form: intent "yes",
   with a condition. The shift monitor does not book on a conditional yes. In
   the same transaction that marked the offer `conditional`, it opened a case
   (`cases.open_for_condition`) and recorded `case.opened`. Rule 18: a case is opened
   with the decision that caused it, so there is never a decision with no case
   or a case with no decision.
2. *What the screen shows.* `GET /api/cases/{id}` returns the case with a list
   called `actions`: `["accept", "turn-down"]`. That list comes from
   `owner.allowed`. `CaseView.tsx` draws one button per entry and decides
   nothing: if the list were empty there would be no buttons.
3. *The press.* `POST /api/cases/{id}/accept` reaches `owner_does` in
   `api/app.py`, which opens one transaction and calls `owner.accept`.
4. *Read without a lock.* `owner.accept` reads the case only to learn which
   person and which shift it is about.
5. *Lock in the one order.* `lock_person(Jyoti)`, then `lock_shift`, then
   `cases.must_be_open`, which locks the case row and looks at it again.
   Anything else that could have closed this case has either finished by now
   or is waiting behind these locks.
6. *Decide, under the locks.* `shift_monitor.put_on_shift` checks the shift is
   still searching or escalated and that Jyoti holds no shift that overlaps
   this one or sits within 8 hours of it. If either fails it raises `Refused`
   with a sentence, the transaction rolls back, and the API answers 409 with
   that sentence. The page shows it and reloads the case.
7. *Change, record, queue.* Still in the same transaction: the offer becomes
   `accepted`, the shift becomes `confirmed` with its booking number raised by
   one, `owner.accepted_condition` and `shift.confirmed` are recorded, the
   other open offers are withdrawn, and messages to Jyoti and to the family
   are queued. The family is told the coordinator will confirm the details,
   because the shift's times did not change.
8. *Close the cases.* This case closes as "The owner accepted it". If the
   search had already ended, the shift had an "uncovered" case too, and that
   closes as "Covered: the owner accepted Jyoti X.'s yes with a condition".
9. *Commit.* One commit makes all of it true at once. The send jobs run after.
10. *The page.* The API returns the case as the action left it. The list moves
    it from "Waiting for you" to "Settled", and the timeline stream brings the
    family's message into the case's trail.

Nine of those ten steps are the same for every button. That is the point of
section 5.2.

## 5. Decisions, and why

### 5.1 A case is its own row, not a view of a shift

`cases` is a table: kind (uncovered shift, condition, chat), what it is about,
why it opened, how it ended.

*Why not just list escalated shifts?* Three reasons. A "yes, but" is not a
shift state: the shift is still being searched while one person's answer waits
for the owner. A chat that needs a person has no shift at all. And "settled"
needs a memory: how it ended and when.
*What keeps it honest:* three partial unique indexes, so there can be at most
one open case per shift, per offer and per chat. The database refuses a
duplicate even if two transactions try at once.
*Cost:* a case can go stale (open, but about something already settled). That
became rule I9, checked after every simulated day.

### 5.2 Every owner action has the same four steps

Read the case without a lock; take the locks in the one order; lock the case
and look again; hand over to the shift monitor, which checks the shift as it
is now and then changes it (`owner.py`, top of file).

*Why:* the owner is one more actor racing the caregivers. If the owner's
actions had their own path, every race would need solving twice. This way an
owner and a caregiver acting at the same instant are settled by the same locks
as two caregivers.
*Alternative:* optimistic versions (the page sends "I saw version 7", the
server refuses if it is now 8). That works for one row. Here an action touches
a person, a shift, offers and a case, and a caregiver's reply never carries a
version at all. Locks cover both kinds of actor.

### 5.3 One lock order: the person, then the shift, then the case

Two transactions deadlock when each holds what the other wants. If every path
takes locks in the same order, that cannot happen. `locks.py` states the order
and every path follows it.

*The case comes last* because nothing ever waits for a case while holding
nothing else: a shift's cases are only touched while that shift is locked, and
a chat's case only while its person is locked.

### 5.4 `FOR NO KEY UPDATE`, not `FOR UPDATE`

This one is subtle and worth knowing for interviews. `SELECT ... FOR UPDATE`
on a person also blocks anyone *inserting a row that points at that person*
(an offer, a message, a case), because the insert must check the foreign key.
So a transaction holding a shift, inserting an offer for Jyoti, would wait for
Jyoti's lock: a lock taken in the wrong order by accident, which is a
deadlock waiting to happen.

`FOR NO KEY UPDATE` still makes two people-lockers wait for each other, but
lets foreign-key checks through. It says "I may change this row, but not its
key".

### 5.5 The list of allowed actions is a courtesy, not the guard

`owner.allowed` tells the screen which buttons to draw. The screen can be out
of date the moment it is drawn, so each action checks again under the locks
and refuses in a sentence if things have moved on (rule 16).

*Why have the list at all?* So the page decides nothing. Without it the page
would need to know "accept is possible while the shift is searching or
escalated and has not ended", which is a business rule living in TypeScript.
*Why not trust the list?* Because the list is a photograph.

### 5.6 Taking over a chat holds one person, not the agent

While the owner holds Jyoti's chat, the agent sends her nothing and decides
nothing from what she writes (rule 17). Everyone else is served as usual.
Messages that arrive are stored as `held`, shown to the owner as "Waiting for
you".

*Alternative:* the owner and the agent both able to reply. That is how a
caregiver gets two different answers a minute apart.
*Cost, stated plainly:* after the owner hands the chat back, a message that
arrived while it was held is never answered by the agent. The screen says so
("Kinshift did not answer this") but nothing acts on it. See weakness 7.

### 5.7 Asking again: an offer belongs to one search

Before, `offers` was unique on (shift, caregiver): one ask per person per
shift, ever. Now it carries a `round` and is unique on (shift, caregiver,
round).

*Who is asked again:* only people whose earlier offer ended without an answer
from them (it was withdrawn when someone else was confirmed, or ran out when
the search ended). They hear "this shift is open again", not the first
message repeated.
*Who never is (rule 19):* anyone who said no, gave the shift up, or did not
turn up. *Why so strict:* a caregiver who said no and is asked again learns
that saying no does nothing. That costs more than one uncovered shift.

### 5.8 A timer belongs to one booking

The simulated owner found this. The owner put a caregiver back on her own
shift; the reminder and no-show timers from her *first* booking were still in
the queue, so she was reminded twice and marked a no-show while travelling.

*Fix:* the shift counts its bookings, and each timer carries the number of the
booking that set it. A timer whose number is old does nothing.
*Alternative:* delete a shift's timers when it is rebooked. That needs every
path that rebooks to remember to do it, and a timer already claimed by a
worker cannot be deleted. A stale timer that checks for itself cannot be
forgotten.
*General idea:* this is a **fencing token**. Anything delayed should carry
proof of which version of the world it was meant for.

### 5.9 "Say it once" is decided where one person's sends are in a line

Two workers closed two shifts in the same moment and each told the same
caregiver "that shift no longer needs cover", in the same words. The check
"did we just say this?" ran while deciding, and neither transaction could see
the other's unsaved message.

*Fix:* the send job checks again. One person's messages go out one at a time,
so by then the first is visible and the second is cancelled, with the reason
on the timeline.
*Lesson:* a check-then-act is only safe at a point where the things being
checked are forced into a single line. Find that point; do not add a lock.

### 5.10 The simulated owner calls the same code as the buttons

`sim_owner.py` changes no row. It calls `owner.accept`, `owner.assign` and
the rest, one action per job, sometimes twice, sometimes two different
actions at the same moment, to act like an out-of-date screen.

Each action runs inside a **savepoint**. A refusal must undo whatever the
action had begun, but the job's own bookkeeping (recording "the simulated
owner was refused") must survive. A savepoint is a transaction inside a
transaction: roll back the inner part, keep the outer.

The published figures stay agent-only. A simulated owner who assigns people
would make the agent's numbers look better than the agent is.

### 5.11 Page components are tested by rendering them to a string

`renderToStaticMarkup(<CaseView ... />)` gives the HTML as text; the test
checks the words and attributes in it. No browser, no fake DOM, milliseconds
each.

*What it catches:* wrong words, a missing button, a note under the wrong
message. *What it cannot:* anything that needs layout, focus or scrolling.
Three of this week's ten browser-found bugs were of that second kind (the page
scrolling, the jump on a phone, the lost focus), which is why the browser
tests and the screenshots still exist.

### 5.12 Dialogs are Radix primitives wrapped in this app's tokens

A dialog needs a focus trap, Escape, and the page behind made inert. Those are
easy to get wrong by hand. Radix supplies them unstyled; `Dialog.tsx` adds the
tokens.

*Why not the shadcn installer:* it writes its own palette and CSS variables,
which `DESIGN.md` forbids.
*What I got wrong:* I wrote in `DESIGN.md` that Radix returns focus to the
button that opened the dialog. It returns focus to its own `Trigger` part,
and these dialogs have none (they open from the case's action buttons). The
keyboard pass showed focus landing on nothing. `Dialog.tsx` now remembers the
opener itself, with a browser test.

### 5.13 A chat scrolls its own box, never the page

`element.scrollIntoView()` scrolls *every* scrollable ancestor, including the
page. On a phone the console jumped about 4,000 pixels down to the chat as
soon as it loaded. `useNewestInView` sets `scrollTop` on the chat's own box
and touches nothing else.

A second scrolling lesson: text hidden for screen readers (`sr-only`) is
absolutely positioned. Inside a scrolling box that is not itself positioned,
it is placed relative to the *page* and makes the page taller. Every scrolling
box is now `relative`, and a test scans the source to keep it so.

### 5.14 A page is checked every visit; a build's files are kept for good

A static export names its script files by their content. The page that names
them had no cache header, so a browser kept yesterday's page, which asked for
files the new build no longer had. Now pages are `no-cache` (ask the server
each time; it is a cheap "not changed") and files under `_next/static` are
`immutable` for a year (their name changes when they do).

### 5.15 Screenshots are prepared through the API, and one thing is faked

`web/console.mjs` builds each state by doing what a person would: start a
sandbox, press the demo button, wait for the case, press an action. Nine
states, three widths, light and dark: 54 pictures.

Two states are faked in the browser with the API's real wording: a refusal
(409) and a failed list (500). Reaching a real refusal needs two people
pressing at the same instant, which the Python tests do and a screenshot
script cannot do reliably.

### 5.16 The screen was read three times before it was called done

`DESIGN.md` asks for three written passes over the screenshots (54 of them:
nine states, three widths, light and dark). What each pass found:

1. **Structure and hierarchy.** Three panels in reading order: what is
   waiting, the case, the chat. One filled button, the first action of the
   selected case; a dialog has its own. A settled case is headed by how it
   ended, not by what it was. *Found and fixed:* the header marked the wrong
   screen; a failed list had no way to retry; the trail had no names; a shift
   that had ended offered one button with no reason. *Left:* on a phone the
   chat panel keeps its height when nobody is chosen, so there is a blank
   stretch above the Settled list.
2. **Type and spacing.** Sizes and gaps are on the scale because a test fails
   otherwise, so this pass is mostly about wrapping. A long Hindi message and
   a long unbroken link both wrap inside their bubble at 390 wide. *Found and
   fixed:* a stray hairline under the failed-list message; one outcome
   sentence used a straight apostrophe where every other used a curly one.
3. **The ban list** (placeholder words, invented numbers, decoration). Every
   picture shows a state reached through the API, except the two faked ones
   in section 5.15. *Found and fixed:* the screenshot script's sample message
   greeted the wrong person.

The other checks: keyboard only (every control reachable, focus ring visible,
the dialog holds focus, Escape closes it and focus goes back to its button);
no sideways scroll in any of the 54 pictures; the browser console clean apart
from the three expected errors (no sandbox yet, the faked refusal, the faked
failure).

## 6. What went wrong

- **Some simulated days stalled, and it was not a bug in the product.**
  Under load, some runs ended early with shifts still mid-search. It looked
  like a lost job. The cause: the app was running in the preview pane against
  the same database, and its worker takes *any* agency's jobs, so it was
  picking up the simulation's. With the app stopped, 300 loaded runs broke
  nothing. It is now a rule in `CLAUDE.md`, but it is also a real weakness
  (number 1 below).
- **Two first messages to one person raced to open that person's chat.** The
  second hit the unique rule, the job failed and was retried. Nothing was
  lost, but a failed job is a broken rule (I6). Opening a chat is now one
  statement that either makes the chat or finds the one just made.
- **A false alarm from my own rule.** I5 looked for the family's message
  "within forty steps" of the confirmation. Steps are numbered across all
  agencies, so ten at once pushed it past forty. The rule was wrong, not the
  product. It now matches by shift.
- **A case would not open.** A sandbox that had run for a while had a shift
  whose replacement said yes and then dropped out. The screen had no words for that
  answer and the API returned a 500. No test had built that history. There is
  now a test that reads the list of answers the database allows and fails if
  any has no words, so the next new status cannot be forgotten.
- **The page showed an old build** and I briefly debugged code that was not
  running. Section 5.14.
- **The first trail was unreadable:** "Caregiver said no" eight times, no
  names. It passed every test, because tests check what happened, not whether
  a person can follow it. Found by reading a screenshot.
- **The whole page scrolled** by the length of a long chat, and **the page
  jumped to the chat on a phone.** Section 5.13.
- **"Waiting for you" stayed under a message** after the owner had answered
  it and after the chat was handed back.
- **The header read backwards:** the link to the other screen was underlined
  in the accent colour, and the current screen was plain.
- **A failed list said "Try again" twice with no button,** and the Settled
  list looked as if it were loading for ever.
- **Focus was lost after closing a dialog.** Section 5.12.
- **A screenshot lied.** The "refused" picture showed "Starting…" because my
  script waited for "any alert", and the framework's own page announcer is
  always an alert. It now waits for the sentence itself. Same mistake as week
  4's "waited on the wrong list": wait for the thing, not for a kind of thing.
- **Sample data in the screenshot script addressed the wrong person** ("Umesh
  ji" in Sangeeta's chat). Harmless, but it is the kind of thing a reviewer
  notices first.

## 7. Honest weaknesses

1. **The app's worker takes any agency's jobs.** Fine with one app and one
   database. But it means a second app pointed at the same database (or a
   simulation beside a running app) interferes. Not fixed; worked around by
   stopping the app.
2. **A sandbox's clock keeps running while the app is down.** Found on the
   last evening, by accident. The app was stopped for 13 minutes for the
   simulations while 31 sandboxes were alive. Their clocks run 60 times fast,
   so each came back with about 13 hours of overdue timers.
   The one worker needed about five minutes to catch up (about 24 jobs a
   second, 1,250 waiting at the worst I measured), and in that window a new
   visitor's first message was read after 98 seconds instead of 3. A deploy
   restarts in seconds, so an ordinary deploy would not cause it, but a
   longer outage would. Nothing puts a new visitor ahead of other sandboxes'
   backlog, and a sandbox nobody is watching still costs the worker. Not
   fixed: it is older than this week and needs a decision (section 10).
3. **Nothing is committed or deployed.** The live site is still week 4. The
   deploy will run three migrations on the live database for the first time.
   No container was built this week.
4. **No sign-in.** In a sandbox the visitor is the owner. A real agency needs
   owners, more than one, and a record of who did what.
5. **The condition is recorded nowhere but the chat.** Accepting "after 9"
   does not change the shift's times. The family is told the coordinator will
   confirm details, and then a person has to.
6. **Some paths were not walked in a browser.** "Search again" on a live
   shift and a full assignment were tested through the API and in Python, and
   the assign dialog was opened and tabbed through, but neither was pressed
   to the end in the browser. A real 409 was never produced in the browser.
7. **A message held during a takeover is never answered by the agent** after
   the chat is handed back. The owner is told; nothing reminds them.
8. **"Filled" and "no longer needed" name a shift by its time only.** When
   two shifts at the same hour close within a minute, the caregiver hears it
   once and cannot tell both are gone.
9. **The sandbox's limit on owner actions counts only actions that
   succeeded.** Refused presses are not counted, so they are not limited.
10. **The lists reload only when a timeline step arrives or "Try again" is
   pressed,** and the console's clock is asked for every five seconds rather
   than pushed.
11. **On a wide screen the Tab key reaches the Settled list after the chat,**
    because the page is written in the order a phone shows it.
12. **Local browser tests still die after 30 seconds.** Every run this week
    was one test at a time. The fix (the test tool's own browser) still needs
    your yes to a download.
13. **No model has read a message.** Still the keyword reader. The console
    makes this more visible: "a reply was still unclear" cases are partly the
    keyword reader's limits, not the caregivers'.
14. **The simulated owner is not a person.** It presses at random moments. It
    proves the locks hold; it says nothing about whether the screen is clear.

## 8. Interview questions

1. *Two people act on the same shift at the same instant. Walk me through
   what happens.* Section 4, steps 4 to 9, and section 5.2.
2. *How do you avoid deadlocks?* Section 5.3. Follow-up: how would you find
   one if the order were broken? (Postgres reports it and aborts one side;
   the job is retried. The simulator with three workers is how it would show.)
3. *Why `FOR NO KEY UPDATE`?* Section 5.4. Few candidates know this one.
4. *Your API tells the page which buttons to show. Why does the server check
   again?* Section 5.5. The phrase to use: the list is a courtesy, not the
   guard.
5. *A delayed job fires after the thing it was about has changed. How do you
   make that safe?* Section 5.8. Name the idea: a fencing token.
6. *You had a duplicate message under concurrency. Why did your check not
   catch it, and where did you move it?* Section 5.9.
7. *What is a savepoint and when did you need one?* Section 5.10.
8. *How do you know your concurrency code works?* Tests that start two
   transactions and release them together; a simulator with three workers and
   an owner pressing stale buttons; nine rules checked after every simulated
   day. Then say what it does not prove (weakness 14).
9. *Your metric improved this week. How much of that is real?* Section 2.
   Being able to split "the ruler changed" from "the thing changed" is the
   answer.
10. *When a human takes over from an agent, what are the failure modes?*
    Section 5.6: two voices, the agent acting on words meant for the human,
    and the gap after hand-back.
11. *Why does the agent never ask someone twice after a no, even if it would
    fill the shift?* Section 5.7.
12. *How do you test a React component without a browser, and what does that
    miss?* Section 5.11.
13. *A user saw yesterday's version of your site after a deploy. Why?*
    Section 5.14.
14. *You spent hours on a bug that was not in your code. What was it and what
    did you change?* Section 6, first item. The honest version includes that
    the design flaw behind it is still there.
15. *What is not done?* Section 7. Lead with number 3.

## 9. Try it yourself

1. Start the app, open `/console`, start a sandbox and press "Cancel a
   hard-to-fill shift". Two cases arrive. For each, match what you see to a
   step in section 4.
2. Open the same case in two tabs and accept the condition in one. Watch the
   other: it settles by itself within a moment, so you cannot press its stale
   button by hand. That is why the stale press is tested in Python instead.
   Run `uv run pytest tests/test_owner_actions.py -k "closed_case"`, then make
   `cases.must_be_open` return without checking and run it again. What
   breaks, and what would a real owner have seen?
3. In `locks.py`, change `FOR NO KEY UPDATE` to `FOR UPDATE` and run
   `uv run pytest tests/test_owner_rules.py tests/test_invariants.py`. Does
   anything fail? If not, why might that be, and what would it take to see
   the problem? (Think about what a test with one worker can show.)
4. In `shift_monitor.py`, find where a timer compares its booking number and
   make it always pass. Which `test_found_by_the_simulator_...` fails?
5. In `console.py`, delete `"cancelled"` from `SAID`. Which test fails, and
   how does it know the full list of answers without you telling it?
6. In `web/src/components/OwnerChat.tsx`, remove `relative` from the
   scrolling box. Run `npm test` in `web/`. Then read the test: how does it
   find scrolling boxes?
7. Take over a chat, write as the caregiver from the sandbox screen, then
   hand the chat back. What does the note under their message say at each
   stage, and where is that decided? (`web/src/lib/thread.ts`. Is that a
   decision the page should be making? Argue both sides.)
8. Stop the app, run `uv run python scripts/run_simulation.py --runs 40
   --owner`, and read the counts. Then start the app and run it again. Do the
   numbers change? Section 6 says why they might.

## 10. What comes next

1. Commit, push and deploy week 5, when you say so. The deploy runs
   migrations 0004 to 0006; check the console at the public link afterwards.
2. Still open: the Azure cost view; the test tool's own browser; a first live
   model call with a personal key.
3. Week 6: the front desk. A family or a new client writes in, and the agent
   answers what it safely can and opens a case for the rest. The case table
   and the takeover built this week are what it will stand on.
4. Worth doing before the link is shared widely, and it needs your decision
   because it changes how a sandbox behaves: weaknesses 1 and 2 together.
   Give each app's worker only its own agencies; pause a sandbox's clock
   while nobody is watching it; and serve a new visitor's jobs ahead of an
   old backlog.
