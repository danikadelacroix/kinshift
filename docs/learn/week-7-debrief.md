# Week 7 debrief: what the live run taught, and a recruiter that decides nothing

Read this with two specs open: `docs/specs/007-what-the-first-live-run-showed.md`
(three mistakes a real model made that code can prevent) and
`docs/specs/008-recruiter-interview.md` (the third agent, first half). Each
spec's section 7 lists what changed while building. The week's second half
(spec 009, marks with the applicant's own words) has its own debrief:
`week-7-second-half-debrief.md`.

## 1. Where things stand

| Piece | State |
|---|---|
| At a limit on model calls, a caregiver's reply is read by keywords at once (spec 007, 3.3) | Built test-first. Spec 001's check 13 was rewritten for it |
| "We do not serve your area" needs the place, in the family's own words (3.1) | Built test-first, against scripted readers, keywords and the 23 Dec recording |
| A reader says how a date was said; code counts the days (3.2) | Built test-first |
| The reader's new instructions, and recording the 95 readings again (3.4) | **Not done.** It needs a day of the reader's allowance. The lines to add are written down in the spec |
| An applicant, one application each, migration 0009 (spec 008) | Built test-first |
| Reading the five facts, with keywords | Built test-first, in three languages |
| The recruiter decides in a function with no database in it (`recruiter.next_move`) | Built test-first, as a table of cases |
| Saving each answer with its messages; identity numbers taken out at the door | Built test-first |
| The owner shortlists or closes; nothing else can | Built test-first, checked twice like every owner action |
| Five endpoints for a screen to use | Built. **There is no screen:** the pages are being reworked in another session |
| Simulated applicants, rules I16 to I19, `--recruiter` | Built. 300 agencies, 3,000 applicants, no rule broken |
| Scoring the answers, with the words behind each score (spec 009) | Built the same week, as marks and not a score: see `week-7-second-half-debrief.md` |
| Committed | **No.** All of week 7 is in the working tree |
| Pushed, deployed | **No.** The live site is still week 4. Migrations 0004 to 0009 have not run on the live database |

Tests: 1,430 backend (807 at the end of week 6). Lint is clean. This session
did not touch `web/`.

Simulation, on a second Postgres of its own, because the other session's app
was using the dev database:

| Run | Result |
|---|---|
| Recruiter, 300 agencies, 3,000 simulated applicants | 0 runs broke a rule (I1 to I6, I8 to I19) |
| ... applicants who answer every question, the second time if not the first | 2,308, and all 2,308 finished with exactly the five facts they meant |
| ... messages such an applicant sent to finish | median 8, fewest 3, most 11 |
| ... messages an identity number was taken out of before anything was saved | 546 |
| ... questions asked a second time | 1,108, of which 362 were saved as "not answered" and the interview went on |
| ... how they ended | 2,693 waiting for the owner, 307 still being interviewed (they stopped answering) |
| The same with a simulated owner pressing shortlist and close, some of them early | 0 runs broke a rule. 1,343 closed, 849 shortlisted, 553 waiting, 255 still interviewing. Printed, not published |
| Front desk, 300 agencies, 3,600 families | 0 runs broke a rule. Every count is the same as the published file |
| Shift monitor, 300 agencies, 3,600 shifts | 0 runs broke a rule. 1,208 of 1,245 fillable shifts covered (97.0%), median 7 minutes: the same as before |

The last two rows are the point of running them again. Week 7 changed the
form check every family's message goes through, the gateway every message
enters by, and the rule checker every scenario ends with. Twelve families
and twelve shifts an agency came out number for number as they were.

Week 6 ended with a model's words reaching a person for the first time, and
six surprises. This week is what you do the morning after: turn each surprise
into code that cannot be surprised that way again, then build the next agent
so that it has less to be surprised by.

## 2. What the numbers say, and what they do not

**"2,308 of 2,308" measures the steps, not the reading.** A simulated
applicant's message carries what it means, the same way a simulated family's
does. No reader, keyword or model, read any of those 3,000 interviews. What
the number shows is that the machinery holds with three workers and people
who answer in pairs, repeat themselves, say "Ji?", send an Aadhaar number
nobody asked for, go quiet half-way, and write again after the end: each
question is asked at most twice, no answer is lost or replaced, nothing is
asked after the owner decided, and no identity number is in any table. That
is worth knowing. It is not "the recruiter understands applicants".

**With the owner in, 1,972 of those 2,308 finished as they meant (85.4%).**
The rest did nothing wrong: the simulated owner closed or shortlisted them
while they were still answering, which is allowed. That is why the run with
an owner is printed and not published: the same measure means something else.

**Nothing scored how keywords read applicants.** There are 45 tests that
keywords read every phrase a simulated applicant can say, in three languages
and three styles. I wrote the phrases and I wrote the keywords, so that is a
check that the two agree, not a score. Spec 009 needs a written set for
applicants, as week 6 made for families.

**The model's published score went down this week, on purpose.** The
recording from 23 Dec was made before the reader was ever asked for a place.
With the new check in (section 5.1), every "somewhere else" in that recording
is now doubted, the right ones with the wrong:

| The model, on the 61 reading messages | 23 Dec | Now, same recording |
|---|---|---|
| Every field right | 55 | 53 |
| Area right, of 16 | 16 | 13 |
| Said "somewhere else" with no such place in the family's words | not counted | 5 |

Those five are the two families who were wrongly turned away on 23 Dec, and
three who really did name a place the agency does not serve. All five are
now asked for their area. Nobody is turned away by a guess. The three who
did name a place are asked once more and then reach a person, which is slower
and still safe. The gap closes on the day the reader's instructions change
and the set is recorded again (section 10). Keywords read 49 of 61 and never
say "somewhere else" without the place in front of them.

A score that drops because the code got safer is a good thing to be able to
explain. The sheet has a line for it that stays for good: how often the rule
costs a family one more question.

## 3. How it was built

In this order, each step with its tests written first and seen failing:

1. **Spec 007, 3.3** (before the specs for the rest were approved, because
   you had already decided it): the limit branch in `handlers.py`.
2. **Spec 007, 3.1 and 3.2:** the form check is given the messages; the
   shapes of a date; keywords and the simulator give the place; the score
   sheet counts an unplaced "elsewhere"; the results file regenerated.
3. **Spec 008, the database and the door:** migration 0009, the applicant,
   routing by who wrote, numbers replaced in `gateway.receive`.
4. **Reading:** the form, its checks, the keyword reader for applicants.
5. **The move:** `next_move` as a table of cases, and the seventeen sentences
   in three languages.
6. **Saving:** `handle_turn` under the person's lock, the stale read, the
   owner's two actions.
7. **The API**, five endpoints.
8. **Simulated applicants**, the four rules, the measure, `--recruiter`.
9. **The whole suite, deliberate breaks, three simulations.**

Step 9 found three things in tests, none in the product (section 6). The
whole suite was run three times to get there. Fifty-four deliberate
breaks were made in a copy of the source, one at a time, each one a single
rule removed or weakened. A named test noticed fifty-three. The last one
showed a number I was about to publish with nothing checking it (section 6).

## 4. Follow one applicant's message through the code

An applicant has been greeted and asked how many years they have worked.
They type: "5 saal ka experience hai, mera Aadhaar 1234 5678 9012".

1. **The door.** `gateway.receive` takes the person's lock, sees the writer
   is an applicant, and calls `applications.without_id_numbers`. The message
   is saved as "5 saal ka experience hai, mera Aadhaar [number]", with
   `masked` set. The twelve digits were never in the database. A job is
   queued to read the chat after the short wait for follow-ups.
2. **The short look.** `handlers.read_conversation` sees an applicant and
   calls `recruiter.look`, with no lock: is the owner holding the chat, is
   there an application, which question is open? It remembers the open
   question (`read_as`). If a "what would you do if" question is open, or
   the interview is over, no reader will be asked at all.
3. **Reading, with no transaction open.** `recruiter.read`. If every message
   in the batch came from the simulator, their meaning is used. Otherwise
   the keyword reader fills a form, and `interpreter.check_applicant_form`
   keeps only what code knows: years 0 to 50, skills and areas on the
   agency's lists, pay in a believable range. Here: `experience: 5`.
4. **Under the lock.** `recruiter.handle_turn` takes the person's lock and
   looks again: has the owner taken the chat, has the application moved? If
   the open question is not the one the messages were read against, the
   read is stale (section 5.8).
5. **The decision.** `recruiter.next_move` gets the application, the form,
   the agency's facts and what code can see of the batch: which messages,
   how many words, whether a number was taken out. It returns one move: save
   experience, warn once about ID numbers, ask about skills.
6. **Saving.** The answer goes into `application_answers` with the ids of
   the messages it came from. The database refuses an answer with no message
   behind it. The timeline gets `application.answered` and
   `application.asked`. The reply is queued with `gateway.queue_reply`. All
   of it is one transaction.
7. **The reply** is two fixed sentences joined: "please do not send ID
   numbers here, the coordinator will ask for documents in person", then the
   skills question with the agency's numbered list. A first message would
   have the greeting in front. The warning is said once per application.
8. **Much later, the owner** opens the application through the API and sees
   each answer with the messages behind it, word for word, and presses
   shortlist. `owner.shortlist` takes the person's lock, checks again that
   the application can still be shortlisted, saves the stage and the step
   `owner.shortlisted`, and sends the applicant nothing.

## 5. Decisions, and why

### 5.1 A reader's "no" needs evidence that code can check

On 23 Dec the model said "an area we do not serve" for two families who had
named no place. The desk believed it and turned them away. That is the worst
mistake the front desk can make: it sends a customer away.

The fix is a pattern worth remembering: **make the model quote, and check the
quote.** A reader that says "elsewhere" must also give the place as the
family wrote it. Code then does three things a model cannot get wrong: the
place is at least two characters, those characters are in the family's own
messages, and code's own area matching finds no served area in them. Fail
any of the three and the reading of the area is dropped, so the desk asks.

Turned down: telling the model more firmly not to guess. An instruction
lowers how often it happens. A check makes one kind of it impossible.
Turned down: a second model call to confirm. Twice the cost, and it can be
wrong in the same way.

Spec 009 will use the same pattern for scores: a score with the applicant's
own words behind it, and code that looks for those words.

### 5.2 A reader says how a date was said; code counts the days

The model read "from next Monday" as a Thursday. A language model is poor at
date sums and has no clock of its own. So the form changed: the reader gives
`{"weekday": "monday"}` or `{"days": 3}` or `{"day": 12, "month": 1}`, and
code turns that into a date on the agency's clock. What is a matter of
language stays with the reader ("kal" can be yesterday or tomorrow). What is
arithmetic moves to code.

A shape is exactly one of those. Two at once, or an unknown name beside a
known one, drops the whole date and the desk asks. That is the same doubt,
so it gets the same answer.

### 5.3 A limit is not a failure

Before this week, a caregiver's "Haan" at the 61st model call of a sandbox
went to the owner as a case. You decided on 23 Dec that at a limit the
product behaves as it does with no key: keywords read the message at once.
A reader that fails for any other reason is still tried again and then
handed over.

The distinction is the lesson. A limit is expected and you know the fallback
is safe, because it is what the site runs on today. A failure is unexpected,
so a person should see it.

### 5.4 Build the check now, change the prompt on recording day

A recording belongs to its prompt (week 6, 5.13). Changing the reader's
instructions means asking the model 95 times again, a full day's allowance.
So the code for 5.1 and 5.2 was built against scripted readers, and the
instructions do not change until the day the recording is made. The tests
that replay the recording never fail in between, and the published score
says honestly what the product would do today with that model.

### 5.5 The applicant writes first

The plan said the interview starts "when someone applies". Everything in
Kinshift enters through the gateway, and on a real chat channel a business
generally may not write first to someone who has not written to it. So an
apply link would open the chat with a first message already typed, and
"applying" is a first message. The recruiter needs no second way in.

### 5.6 The recruiter decides nothing about a person

It never says yes, no or maybe. Its first message says the chat is automated
and that a person reads the answers and decides. Only `owner.shortlist` and
`owner.close_application` can move an application past "ready", and
`applications.save` refuses those stages from anywhere else. The owner's
decision sends nothing: "you have been shortlisted" is a promise from the
agency, and the owner makes it in their own words.

This is the strictest form of "code decides, the model only reads and
writes": here even code decides only what to ask next. Hiring is where an
automated mistake does the most harm to a real person, and it is one of the
uses the EU's AI Act lists as high-risk. A rule checked after every
simulated day (I17) holds every message sent to an applicant against the
list of whole replies the recruiter can make, and holds each fixed sentence
against a list of words that tell a decision, a date or an amount.

### 5.7 A second deciding function, given only what code can see

`recruiter.next_move` is the front desk's idea again: no database, the first
rule that applies wins, tested as a table. Two things are different.

It is not given the time. Nothing it decides depends on the clock. The spec
said it would be; that was copied from the front desk without thinking.

It is given `Said`: which messages, how many words, whether a number was
taken out. Those are facts about the batch that code can see without
reading it. They are what make the two situations work with no reader.

### 5.8 Answers are never changed, and a read can be stale

Two rules that came from thinking about two messages handled at once.

An answer once saved stands. If an applicant says "5 years" and later "7
years", the owner sees 5, with the message. Turned down: the latest wins. It
would mean two jobs running at the same moment could each replace the
other's answer, and the result would depend on which finished last. The
owner reads the chat anyway.

A read is stale when the open question changed between reading and saving.
One person can have two chats (the sandbox's and a simulated one), each read
by its own job. Job A reads "5 saal" while experience is open. Job B, a
moment earlier, saved experience and asked about skills. When A saves, the
open question is skills, and "5 saal" does not answer it. Without the rule,
A would ask about skills "once more", for something the applicant was never
asked. With it, what A's messages hold is still saved, but nothing is asked
again or given up on because of them.

### 5.9 The two situations are read by nobody

"The person you care for falls and cannot get up. What do you do?" The
answer is the applicant's own words, and the next step is the same whatever
they said. Asking a reader would spend a call to decide nothing. So while a
situation is open no reader is asked, and a form can never answer one.

Four words is the smallest rule that tells "pata nahi" from an attempt. It
decides only whether to ask once more, never what the answer is worth.

### 5.10 "Not answered", not a hand-over

The front desk hands over when it is still unclear after one more question,
because it cannot quote without the detail. The recruiter can go on: every
interview reaches a person anyway. An applicant who skips a question should
still finish, and the owner should see that they skipped it. So: asked
twice at most, then "not answered", then the next question.

### 5.11 An identity number is replaced before the message is saved

Week 6 masked phone-like numbers before a reader saw them. That keeps a
number from a model. It is still in the database. For applicants the rule is
about storage, so it is kept at the door: seven or more digits in a row,
with spaces or dashes allowed, or a code shaped like a PAN, becomes
"[number]" before the row is written.

The cost is real and accepted. A reference's phone number is lost. So is a
pay range typed "15000-20000", which looks like one long number; that
applicant is asked for their pay once more. One more question is cheaper
than an Aadhaar number in a database that never needed it.

### 5.12 An answer is the ids of its messages

`application_answers.message_ids` is an array of message ids, and the
database checks that an answered row has at least one. The value (5 years,
two areas) sits beside it. For a situation there is no value at all: the
answer is the messages.

This is for spec 009. A score will have to quote the applicant's words, and
code will check the quote. That only works if "what they said" is kept as
what they said, not as a summary.

### 5.13 A skill is a number when asked, a word when not

Asked "which of these have you done? 1) Bathing, 2) Feeding, ...", people
answer "1, 3". That is read as skills only when the skills question is open.
Anywhere else a bare number is years or pay, and a skill is read only from
the agency's own words for it.

### 5.14 The applicant's language rule is wider than the family's

A test found this. A Hinglish answer to a situation is full of English
words: "turant ambulance bulaungi aur family ko call karungi". The front
desk's rule called it English, so the next question came in English. The
recruiter now uses a wider rule (more Hinglish words known, a tie goes to
Hinglish).

The front desk's own rule was left alone. Changing it would change its
published scores, which were measured with a real model that I cannot ask
again today. Two rules for one thing is a debt; it is written down in
section 7.

### 5.15 Simulated applicants only send messages, and never mean their ID number

Each has habits drawn from the seed and their phone number: five facts, a
language, a style (one question at a time, in pairs, everything at once),
and a few ways of being difficult. The identity number a simulated applicant
sends is in the words only. What the message carries as its meaning never
holds it, because the meaning is saved beside the message, and the number
must be taken out at the door like anyone's.

Two habits were added to the six in the spec, for a reason worth keeping: a
rule is only tested if the thing it forbids can happen. Without someone who
answers "Ji?" to a fact question, only a situation was ever asked twice.
Without someone who writes after the end, "we have your message" never
happened in a simulated day.

### 5.16 A check that finds a number must not be able to find an id

Rule I16 says no stored thing of an applicant's holds seven digits in a row.
A random id (a UUID) has seven digits in a row about four times in ten, and
every timestamp has eight. So the rule walks the saved JSON and passes over
keys ending `_id`, `_ids` and `_at`, strings shaped like an id or a time,
and plain numbers. It also leaves out the owner's own words: the owner may
give an applicant the office number.

I saw that coming for the rule and then walked into it in a test anyway
(section 6).

### 5.17 No screen in this half

The pages are being reworked in another session. Two sessions editing the
same files would overwrite each other. The API gives a screen every word it
will show (stage names, questions, "Not answered", the messages behind each
answer), so the page will decide nothing, as the rule says.

## 6. What went wrong

- **A search for "5678" passed alone and failed in the full run.** The test
  for "an identity number is never stored" searched every column of every
  table for parts of the number. `jobs` is not fenced by agency, and in a
  full run it holds thousands of other tests' rows, whose ids and
  fractions of a second contain "5678" often enough. The search now uses
  eight digits. The lesson is week 6's again (a test that passes alone can
  fail in a full run) plus a new one: a short needle finds hay.
- **A health test from week 4 failed in the third full run,** and only
  there. It moves the worker's "last looked for work" back two minutes and
  expects the health check to say "stuck". The app's worker takes any
  agency's jobs (weakness 12). In a full run the test database is full of
  other tests' jobs, so the worker looked again in the instant between the
  two lines, and the check said "running". The test had always been a
  race; this week's 600 new tests made the worker busy enough to lose it. I
  reproduced it on purpose (400 waiting jobs: the old test fails, the new
  one passes) before changing anything. The test now makes the worker
  really stop looking, which is what "hung" means.
- **Nine template tests failed and I had not run them.** `test_templates.py`
  renders every template with sample values, to catch "Jyoti X.." (a doubled
  full stop). The recruiter's templates have three new blanks and the test
  had no values for them. Nothing was wrong with the product. I had run the
  recruiter's own tests many times and the whole suite not once in between.
- **Hinglish taken for English** (section 5.14). A real defect, found by a
  test written for something else.
- **The spec said `applicant` had to be added to the allowed roles.** It has
  been allowed since the first migration. I wrote the spec from memory of
  the schema, not from the schema.
- **The spec gave the deciding function the time.** It needs none.
- **My first test of a simulated interview could not fail.** It picked one
  phone number and checked the outcome only `if` that applicant happened to
  answer everything. It was replaced by a helper that finds an applicant
  with the habit under test, and one test for each habit.
- **Several of my tests were wrong before the code was.** I expected 18
  sentences where the design has 17; I expected the wrong reply to a
  caregiver's unreadable message (she gets a clarifying question); one
  count was off by one. Each was caught because the test was run and seen
  to fail for the wrong reason, which is half of why "see it fail first"
  is a rule.
- **A weakness found and left:** a situation's word count is taken over the
  whole batch. "pata nahi" and, a second later, "Mera Aadhaar 1234 5678 9012
  hai" are six words together, so the pair counts as an answer. See
  weakness 3.
- **The published measure had no test that could fail.** The fifty-fourth
  deliberate break removed one comparison: "and what was saved equals what
  the applicant meant". Every test still passed, the test of the measure
  included. In every simulated day so far the two have matched, so a
  measure that compared nothing would have printed the same 100%. There is
  now a test that changes one saved answer by a year and expects the count
  to drop from one to none
  (`test_check_183_an_interview_that_saved_another_fact_is_not_counted_as_meant`).
  The lesson: a number that has only ever been 100% has not been tested. To
  trust it, make it be something else once.
- **The breaks were made in a copy this time.** Earlier weeks edited the
  real source and put it back. With another session's app running from the
  same folder, a file left broken for a minute could be loaded by it. The
  copy sits in a scratch folder and `PYTHONPATH` puts it in front for that
  one test run.

## 7. Honest weaknesses

1. **Nothing judges a situation answer.** Any four words count. That is
   spec 009's whole job, and until then "Ready for you" means "finished",
   not "good".
2. **Only keywords read applicants,** even with a key set, and nothing has
   scored them on written answers (section 2).
3. **The four-word rule counts the whole batch,** so a short non-answer
   plus any other message passes (section 6).
4. **The number rule is crude.** It loses phone numbers and pay ranges. It
   misses a number split over two messages, a number written in words, and
   anything of six digits or fewer.
5. **One application a person, for ever.** Applying again after being
   closed is not built.
6. **The owner cannot see any of this without the API.** There is no
   screen.
7. **A closed applicant hears nothing** unless the owner writes to them.
   That is the design (5.6), and it is also a real person left waiting.
8. **No real channel.** The apply link is described, not built.
9. **The reader's instructions have not changed yet** (5.4). Until the
   second recording, a family who names a place the agency does not serve,
   read by the model, is asked once more and then handed over.
10. **Two language rules** (5.14): the applicant's and the family's.
11. **The spec 007 fixes were tested against the old recording and scripted
    readers only.** No live model has been asked for a place or a date
    shape. The one live call before the recording is there to find what
    that hides.
12. **Still here from earlier weeks:** the app's worker takes any agency's
    jobs; two first messages to the same two people can deadlock (it
    happened twice in the 300-agency run with an owner, and both jobs were
    retried); the laptop's Chrome problem; the container image was not
    built on the laptop this week either.

## 8. Interview questions

1. *A model told a customer something false. What did you change?* Section
   5.1. Say "quote and verify", then say what it costs (one more question
   for some families) and that you publish that cost.
2. *Your eval score went down after a fix. Explain.* Section 2.
3. *Why not have the model work out the date?* Section 5.2. What is
   language, what is arithmetic.
4. *What is the difference between a rate limit and a failure, in your
   system?* Section 5.3.
5. *Where does your hiring agent make a decision about a person?* Nowhere,
   and say how that is enforced, not just intended: 5.6, and rule I17.
6. *How do you keep personal identifiers out of your data?* Section 5.11.
   Then weakness 4, unprompted.
7. *Two messages from the same person are processed at the same time. What
   can go wrong?* Section 5.8. Draw jobs A and B.
8. *Your simulation says 100%. What does that tell you?* Section 2: what it
   measures and what it cannot.
9. *How do you know your tests would notice a bug?* Deliberate breaks:
   54 this week, and what the one survivor showed (section 6).
10. *A test passes alone and fails in the suite. Where do you look?* Shared
    state: section 6, first item.
11. *Why store message ids instead of the answer text?* Section 5.12.

## 9. Try it yourself

1. `uv run pytest tests/test_recruiter_moves.py -q`. Then open
   `recruiter.py`, find `next_move`, and change `if not held.asked_twice:`
   to `if True:`. Which test fails, and which rule of the spec is it?
2. In `applications.py`, change `{6,}` to `{10,}` in `_ID_NUMBER`. Run
   `uv run pytest tests/test_recruiter_applying.py -k check_170`. Read which
   numbers still get through and why a ten-digit rule looked reasonable.
3. `uv run pytest tests/test_sim_applicants.py -k rule_i16 -q`. Then in
   `simulator.py` make `holds_id_number` treat a time like any other string.
   Which test fails? Now explain why the rule has to know what an id looks
   like.
4. Run `uv run pytest tests/test_live_run_fixes.py -q` and find the test
   for a reader that says "somewhere else" about a family who named no
   place (check 133). What does the desk do now, and what did it do on
   23 Dec?
5. There is no screen yet, so read the API through its tests. Open
   `tests/test_recruiter_api.py` and read
   `test_check_184_one_application_gives_each_question_its_answer_and_its_messages`.
   List every word a screen would show that the API hands it ready-made.
   Why does the page format nothing itself?
6. Without looking: write down the six rules of `next_move` in order. Then
   check against the function. The order is the design.

## 10. What comes next

1. **Commit week 7, when you say so.** Nothing of it is committed.
2. **Recording day for spec 007,** on a day when nothing else uses the
   reader's 100 requests: add the lines in spec 007, section 3.4, to the
   reader's instructions, make one live call, then record the 95 readings
   again. If the new recording reads worse than 23 Dec's on any count that
   matters, the instructions go back and the check stays (checks 148, 149).
3. **Spec 009,** the recruiter's second half. Written, approved and built
   on 24 Dec 2026, and it changed shape on the way: marks with a quote
   behind each, not a score, and no model marks until it has beaten keyword
   matching. `week-7-second-half-debrief.md` has it.
4. **A screen for the recruiter.** It belongs to the session reworking the
   pages, and its shape is agreed with you first. The API is ready for it.
5. **Push and deploy,** when you say so: weeks 5, 6 and 7 together would
   run migrations 0004 to 0009 on the live database for the first time
   (0004 to 0010 now that the second half is built).
6. **Still your decision:** the emergency wording list (week 6 debrief,
   section 10, item 2).
7. **Still open from week 6:** the browser checks with a live model (130,
   131), the caregivers' 42 replies, check 132 after a deploy, zero data
   retention at the provider, the test tool's own browser.
