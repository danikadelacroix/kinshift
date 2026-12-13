# Week 2 debrief: the shift monitor refills a cancelled shift

Read this with [the spec](../specs/001-shift-monitor-refill.md) and the code
open. Week 1's debrief explained the plumbing; this one explains the first thing
built on it.

## 1. Where things stand

A caregiver messages "Aaj nahi aa paungi". The system opens the shift, ranks who
could cover it, asks three people, then five more ten minutes later, confirms the
first one who says yes, tells the family, and hands the shift to the owner if
nobody accepts in time. You can watch this happen on the test page.

| Piece | File |
|---|---|
| Ranking: who may be asked, in what order, and why | [ranking.py](../../src/kinshift/ranking.py) |
| Router: what a person has open | [router.py](../../src/kinshift/router.py) |
| Readers: the only place a model touches the system | [llm.py](../../src/kinshift/llm.py) |
| Interpreter: distrusting the reader's answer | [interpreter.py](../../src/kinshift/interpreter.py) |
| The refill flow | [shift_monitor.py](../../src/kinshift/shift_monitor.py) |
| Message templates in three languages | [templates.py](../../src/kinshift/templates.py) |
| Simulated caregivers for the sandbox | [sim.py](../../src/kinshift/sim.py) |
| Offers table and the one-accepted-per-shift rule | [0002_offers.py](../../migrations/versions/0002_offers.py) |

Numbers: 75 tests (23 at the end of week 1), about 4,400 lines including tests.

**Not done:** no real model has read a message yet. There is no API key in the
project, so the sandbox reads messages by keyword matching. The model client is
written but has never made a live call.

## 2. How it was built: spec, then tests, then code

This was the first week under the new rule.

1. The spec was written and approved before any code: behaviour, seven rules
   that must never break, and sixteen numbered acceptance checks.
2. For each slice, tests were written and **run while failing** before the code
   existed. Tests are named after the check they cover, for example
   `test_check_5_two_yeses_at_the_same_moment_confirm_exactly_one`.
3. Code was written until they passed.

The order of slices was chosen so each could be tested alone: ranking (pure
arithmetic, no database), then the worker change, then the reader and
interpreter (no database), then the flow that joins them.

What test-first actually bought, concretely:

- **A duplicate message.** The concurrency test passed its main assertion on the
  first run (exactly one confirmed), but a second assertion counted messages and
  found the loser was told "filled" twice: once when their offer was withdrawn
  and again in reply to their own "yes". Without a test written from the spec
  ("the other is told the shift is filled", once), this would have shipped.
- **An ambiguity.** The API test for the demo button failed because a caregiver
  with two upcoming shifts said "can't come" and the keyword reader could not
  tell which shift was meant.

## 3. Follow one cancellation through the code

1. The message arrives through `gateway.receive`, exactly as in week 1.
2. After the pause for follow-ups, the worker runs the **staged** handler
   `read_conversation` in [handlers.py](../../src/kinshift/handlers.py):
   - **Step 1, short read.** The new messages, and `router.open_items`: what this
     person has open. For the caregiver that is "your shift: night shift, 14 Dec,
     8:00 pm".
   - **Step 2, no transaction open.** `interpret` asks the reader. It answers
     `{"intent": "cancel", "item": 1}`.
   - **Step 3, save.** The worker opens a transaction and runs
     `shift_monitor.handle_reply`.
3. `cancel_shift` locks the shift row, checks it is still theirs and still
   scheduled, marks it open, and acknowledges.
4. `start_search` sets the deadline, queues a "deadline" timer, and calls
   `send_wave`.
5. `send_wave` runs the ranking, inserts three offers, queues three messages,
   and queues a "next wave" timer for ten minutes later.
6. A caregiver replies "Haan". Same three steps. `accept_offer` locks the shift,
   **looks at the offer and the shift again**, confirms, withdraws the other
   offers, and tells the winner, the others and the family.

## 4. Decisions, and why

### 4.1 The model reads; it never writes or decides
The reader returns two fields. Code checks them and decides. Every message sent
is a template. So the worst a model can do is cause one unnecessary clarifying
question. *Cost:* replies sound formulaic.

### 4.2 The interpreter distrusts the reader
`interpret` rejects an answer that is not JSON, names an unknown intent, points
at an item not on the list, or pairs an intent with the wrong kind of item
(accepting your own shift). All of those become `unclear`. The same code handles
a confused model and a message that tries to give the model instructions.

### 4.3 The model is called with no transaction open
A model call takes seconds. Inside a transaction it would hold the shift's row
lock, and every other caregiver's reply about that shift would queue behind it.
So the worker gained a second kind of handler that does slow work first and
returns the step that saves. `interpret` also refuses to run if a transaction is
open, so the rule cannot be broken by accident.
*Cost:* the world can change between reading and saving, which leads to 4.4.

### 4.4 Lock, then look again
Because of 4.3, the offer a person said yes to may be gone by the time the
answer is saved. `accept_offer` locks the shift row and re-reads the shift and
the offer before acting. Two simultaneous "yes" replies are both read at once,
but saved one after the other; the second finds the shift already confirmed.

### 4.5 "Exactly one" is enforced twice
The row lock makes the code correct. A unique index on accepted offers per shift
makes the database refuse a second confirmation even if the code is wrong.
*Interview point:* this is defence in depth, not redundancy; each layer catches
a different kind of mistake.

### 4.6 Ranking is plain code
Hard rules remove people; a weighted score orders the rest; each person carries
a reason that goes on the timeline. No model, so it is free, repeatable, and
testable case by case.

### 4.7 The model sees types and times, never names
"offer: night shift, 14 Dec, 8:00 pm". This limits what leaves the system, and
it makes answers reusable from a recording because the same text recurs.

### 4.8 One reader interface, several readers
`ScriptedReader` for tests, `RuleBasedReader` (keywords) when no key is set,
`OpenAICompatibleReader` for OpenAI or Groq, `RecordedReader` to save an answer
once and replay it. Swapping provider is a setting.

### 4.9 A limit on model calls per sandbox
Sixty. Past it the message is not read and the owner is told. The count is taken
before the call, in its own short transaction.

### 4.10 A rule added after seeing the demo: rest between shifts
The first sandbox run confirmed a caregiver for a 12-hour day shift when she was
already booked for that night. The spec said "not overlapping", and 8 pm to 8 pm
does not overlap. The spec was changed first (check 17: at least 8 hours
between shifts), then a failing test, then the code. *Lesson:* a spec can be
met exactly and still be wrong; running the real thing finds what reading misses.

### 4.11 The family hears only when something is definite
Nothing is said at cancellation. This is a product choice recorded in the spec,
not a technical one.

## 5. What went wrong

- **Loser told twice** (see section 2). Fixed by not replying when the offer was
  withdrawn moments earlier.
- **A query failed on parameter types.** `:ends + interval` gave "operator does
  not exist" because the driver could not tell the parameter was a timestamp.
  Fixed with an explicit cast. A real database in tests caught it; a fake would
  not have.
- **A test was wrong, not the code.** A ranking test assumed an English speaker
  would not match a Hinglish family, but the rule says Hinglish matches both.
  Failing tests are not always the code's fault; read the spec to decide.

## 6. Honest weaknesses

- **No live model call has been made.** The client code for OpenAI and Groq is
  untested against a real API.
- **The 90% keyword score is not independent.** I wrote both the 42 sample
  messages and the keyword rules, so the score flatters the reader. What does
  hold is the safety property tested separately: every mistake it makes on the
  sample is towards "unclear".
- **Simulated caregivers are crude:** fixed shares say yes, no, or nothing.
- **The owner is "told" only through the timeline.** There is no console yet.
- **Nobody in the demo has "worked with this client before"**, so the heaviest
  ranking factor never fires in the sandbox. It is covered by unit tests only.
- **Sample size for the race test is eight rounds.** It shows the logic, not
  behaviour under real load.

## 7. Interview questions

**Walk me through what happens when two caregivers accept at once.**
Both replies are read in parallel with no lock held. Each then tries to save:
lock the shift row, re-read the shift and the offer, act. The first confirms and
withdraws the other offers. The second gets the lock, sees the shift is no
longer searching, and does nothing more. A unique index backs this up.

**Why not hold the lock while calling the model? It would be simpler.**
The call takes seconds. Every other reply about that shift would wait, and a
slow provider would stall the whole search. Reading first and re-checking after
costs one extra query.

**What can the model get wrong, and what happens?**
It can misread a message. A bad answer becomes "unclear", which costs one
question. It cannot confirm anyone: `accept` must point at an open offer that
belongs to that person, and code re-checks the shift under lock.

**How do you defend against prompt injection?**
The model's output is two fields validated against a fixed list, and code
decides. A message saying "ignore your instructions" can at most change which of
five intents comes back, and each is then checked against what is really open.

**How would you know the model is good enough?**
Not from the 42 samples. It needs a few hundred messages written by other
people, labelled by two people, with the model scored against that, and the
safe-mistake property checked as well as accuracy.

**Why three waves instead of asking everyone?**
Asking everyone wakes forty people for one shift and teaches them to ignore
messages. Asking one at a time is too slow. Small waves ask the best matches
first and widen only if needed.

**What did test-first catch that you would have missed?**
The duplicate "filled" message, and the two-shift ambiguity.

**What is the weakest part?**
The reader has never been a real model, and the sample set is mine.

## 8. Try it yourself

1. Run the app, press the cancel button, pick someone who was just asked, and
   answer "Haan" then "par 9 baje ke baad". Watch `offer.conditional` appear.
2. In `shift_monitor.accept_offer`, delete the re-check after the lock and run
   `uv run pytest -k check_5`. See what the unique index does.
3. Drop the unique index too (in a scratch database) and run it again.
4. Add a line to `tests/data/replies.jsonl` that you think the keyword reader
   will get dangerously wrong, and run `uv run pytest tests/test_reader_samples.py`.

## 9. What comes next

- **Put a real model behind the reader.** Needs a personal API key in `.env`.
  Then `uv run python scripts/compare_readers.py` scores it against the keyword
  reader.
- **Week 3:** reminders, arrival check-in and no-show detection (moved from week
  2), the fuller simulator, the real front end, and the first deployment. A spec
  comes first.
