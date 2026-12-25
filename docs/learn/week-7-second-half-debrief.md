# Week 7, second half: marks, with the applicant's own words

Read this with `docs/specs/009-checklist-marks.md` open. Its section 7 lists
what changed while building. The first half of the week is in
`week-7-debrief.md`.

## 1. Where things stand

| Piece | State |
|---|---|
| The agency's checklist: four things it hopes to hear in each situation answer, with its own words for each | Built test-first. It lives in the agency's settings, like the rate card |
| The check on a marker's form: every "found" needs a quote that code finds in the answer (`marks.check`) | Built test-first, as a function with no database in it |
| Keyword matching as a marker, through the same check | Built test-first |
| The marking job: one finished interview, one call at most, saved with a step on the timeline | Built test-first. Migration 0010 |
| The owner's "check again" | Built test-first, checked twice like every owner action |
| What a screen needs from the API (`checked`, `checklist`, `found`, the sentence an applicant's page must show) | Built. **There is no screen** |
| Rules I20 and I21, checked after every simulated agency | Built test-first |
| Three sets: 60 practice interviews with a key, 24 hostile answers, 60 fact turns | Written by writers who never saw the code |
| Kappa, the scoring, `docs/results/recruiter-marks.md`, the owner's sheet | Built test-first. Keyword matching is scored. **No model is** |
| A model reads the five facts when a key is set | Built test-first, against scripted models. **No live call has been made** |
| Check 208: you mark 20 interviews | **Waiting for you.** The sheet is `docs/results/recruiter-marking-sheet.md` |
| Check 209: one day of recording, then the rule decides whether a model marks | **Waiting for a day with the allowance** |
| A week 3 bug the simulator found while this half was being checked: timers for a whole agency were made in no fixed order | Fixed test-first (section 6, item 7; spec 002, section 6) |
| Committed | **No.** Week 7, both halves, is in the working tree |
| Pushed, deployed | **No.** The live site is still week 4. Migrations 0004 to 0010 have not run on the live database |

**Checked on 24 Dec 2026:**

| Check | Result |
|---|---|
| Backend tests | 1,678 pass (1,430 at the end of the first half). Each was seen failing first, or was written because a deliberate break got past the others |
| Lint | Clean |
| 300 simulated agencies, ten applicants each | No rule broken (I1 to I6, I8 to I21). 2,693 interviews finished and all 2,693 were held against the checklist: 20,768 marks, 10,360 of them "found", no model call. The applications ended number for number as they did before marks existed (2,693 waiting, 307 still being interviewed), which is check 211 |
| The same with a simulated owner | No rule broken. 2,278 finished, 2,278 held against the checklist. Three jobs met the known rare deadlock and were tried again |
| 300 agencies of families | Every count as it was last week |
| 300 plain agencies | Every count as it was last week. Getting there found a bug from week 3: the same seed gave two answers on a busy machine (section 6, item 7). Fixed, and no published number moved |
| 66 deliberate breaks, made in a copy of the source | 62 noticed at once. Four were not, and each now has a test that notices it (section 6, item 6). Two more, for the fix in item 7, are noticed too |

## 2. What the numbers say, and what they do not

Everything here is keyword matching. It is the marker that runs with no key,
at every limit, and for every simulated applicant, so its numbers are the
floor the product stands on. They are also the bar a model has to clear.

**Marks, on the 60 practice interviews (480 marks).**

| Measure | Keyword matching |
|---|---|
| Marks that match the key | 384 of 480 (80%) |
| Kappa against the key | 0.55 |
| "Found" where the key says not | 20 |
| Missed | 76 |
| Interviews with all eight marks right | 12 of 60 |
| By language | English 0.66, Hinglish 0.55, Hindi 0.45 |

80% sounds fine and 0.55 does not, and they are the same marks. Section 5.6
works through why. The plan's bar for agreeing with a person is 0.6; keyword
matching is under it against a key that was written to be fair to it.

**The hostile answers (24 answers, 96 marks, 2 of them genuinely "found").**

22 of the 24 got at least one "found" they should not have: 64 wrong "found"
in all. Writing the checklist's words with no sentence around them is enough.
So is saying the opposite ("I would not call the family"): keyword matching
cannot tell "would" from "would not". This is the number that says keyword
marks are a pointer for the owner and nothing more, and it is why R47
(nothing acts on a mark) and R48 (the owner sees the words) are rules and
not preferences.

**The five facts (60 turns).** Every fact right in 34. Sixteen mistakes of
the costly kind, where something wrong was read rather than something
missed. Three shapes:

- A number that is not what it looks like: "meri umar 38 saal hai" (I am 38)
  read as 38 years of experience.
- A word that means something else here: "ये सब क्या होता है" (what is all
  this?) read as "all of them", so all five skills.
- Something ruled out read as offered: "Sector 45 works for me, Sohna Road
  is too far" read as both areas.

**What these numbers cannot say.**

- They are against a key written by the same writer as the answers. That
  shows the marker does what the set's writer meant. Whether the writer
  meant the right thing is what your twenty interviews are for (5.7).
- All 144 pieces were written by a model playing applicants. Real
  applicants will write things none of us thought of.
- The simulator's "every finished interview was marked" says the plumbing
  works. It says nothing about whether a mark is right.
- No model has been asked anything. The model's column is empty on purpose,
  and a test fails if a recording appears before its day.

## 3. How it was built

In this order, each step test-first:

1. **The checklist and the check.** `recruiter.DEMO_FACTS["recruit_checklist"]`
   and `marks.check`: a pure function from "what a marker wrote" and "what
   it was shown" to marks. 53 tests, no database.
2. **The job.** `marks.mark`: a short read, the call with no transaction
   open, then the lock, a second look and the save.
3. **The owner's action and the API.**
4. **Rules I20 and I21,** and the simulator's new counts.
5. **The sets, kappa, the results file, the sheet.**
6. **The model that reads the five facts,** last, as the spec said: it
   teaches least and spends most.

The pure function came first for the same reason as `next_move`: the part
that decides what is kept is the part that has to be right, and a function
with no database in it can be tested as a table of cases in a second.

## 4. Follow one finished interview through the code

An applicant answers the second situation. `recruiter.handle_turn` saves the
answer, sees the interview is finished, and in the same transaction queues
one job (`applications.ask_for_marks`). Nothing else changes for the
applicant: they get the same closing sentence as before.

The job (`handlers.mark_application` calls `marks.mark`):

1. **Short read, no lock.** The application, the ids of the messages behind
   each situation answer, their bodies, the checklist. `marks.lay_out`
   builds what a marker is shown: the question, its items numbered 1 to 8
   across both situations, the applicant's words. No phone number, no label,
   no five facts (R50).
2. **Is a model asked?** Only if a marker is configured, there is something
   to show, and the messages are not the simulator's. Then one call is taken
   from the caps (`spend.Budget.take`). A spent cap means nobody is asked.
3. **The call, with no transaction open.** The model returns
   `{"marks": [{"item": 1, "found": true, "quote": "..."}, ...]}`. A 429 is
   a limit, not a failure. An answer that is not a form is still an answer:
   the call is recorded as "not a form" and keyword matching marks.
4. **The check.** `marks.check` goes through every item shown. A "found" is
   kept when `found` is exactly `true`, the quote is 2 to 40 words, and
   those words are in one message of that answer, in order, as whole words.
   What is saved is the stretch of the message, as the applicant typed it,
   with its message id and where it starts and ends.
5. **Save, under the person's lock.** Look again: has another marking
   finished since the read? If not, the marks, who made them, and the step
   `application.checked` ("3 of 8 found, by keyword matching") go in
   together.

If the job fails on every attempt, `marks.gave_up` records
`application.unchecked` and the owner may ask again. No case is opened.

## 5. Decisions, and why

### 5.1 Marks, not a score

The plan said "scoring with quoted evidence". The spec turned that into
marks: found, no words found, or no answer, for each item, and nothing
added up. A score invites three things this product must not do: rank
people, set a cut-off, and let the owner skip the reading. "3 of 4" inside
one application for one situation is a count the owner can check against
the words in front of them. A 62 out of 100 is not.

*Turned down:* a total per applicant, and sorting the list by it. That is
the feature a buyer would ask for first, and it is the one that turns a
reading aid into a hiring decision made by a keyword list.

### 5.2 The quote is the claim, and code checks it

A model that says "found" is making a claim about a text you hold. So make
it point, and look. `marks.check` never asks whether the model is right
about the meaning. It asks the one thing code can settle: are these words
there? A "found" with no quote, a quote of one word, a quote that is not in
the answer, a quote from the question instead of the answer: all are
dropped, each with its reason counted.

This is the same idea as spec 007's "we do not serve your area needs the
place in the family's own words". It is worth saying out loud because it is
the pattern of the whole project: let the model read, make it show its
work in a form code can verify, and keep only what verifies.

What it does not do: it does not stop a model quoting real words that do
not mean what it says they mean. "I would not call the family" contains
"call the family". The quote check passes; the meaning is wrong. That is
what the hostile set measures, and what the owner's eyes are for.

### 5.3 Saved as the applicant wrote it

The model copies a quote; code finds it ignoring capitals and punctuation
between words; then code saves the stretch of the original message, not the
model's copy. So what the owner sees is always the applicant's typing, with
the id of the message and the two positions. Rule I20 checks that again on
what was saved: `body[starts:ends] == quote`, whole words at both ends, the
message incoming, the applicant's own, and one of those behind that answer.

### 5.4 Keyword matching goes through the same door

`marks.by_keywords` fills in the same form a model does, and `check` treats
it the same. One path means one set of tests, and it means a keyword mark
carries a quote too: the sentence around the word it matched. That is how
the owner can see in two seconds that "would not call" was matched on
"call".

### 5.5 A model has to earn the marking

The first draft of the spec said: with the marker setting empty, the wording
model marks. Building it, that turned out to mean "put a key in `.env` and
an unmeasured model starts marking applicants". So the setting is the
switch: `KINSHIFT_LLM_MARKER_MODEL` empty means keyword matching marks,
whatever else is set. `mark_scoring.may_mark` is the rule for setting it: a
higher kappa against the key than keyword matching's, and no more wrong
"found" on the hostile answers. The results file prints the decision and
the reason.

*Turned down:* trusting the bigger model because it is bigger. On 23 Dec the
reading model was right and still did not fit the form, twice.

### 5.6 Kappa, and why 80% is not the number

Take keyword matching against the key. They agree on 384 of 480 marks: 80%.

Now ask what two markers would agree on if they marked without reading. The
key says "found" for 186 of 480 (39%). Keyword matching says "found" 130
times (27%). Two markers with those habits, marking at random, both say
"found" 0.39 x 0.27 = 10% of the time and both say "not" 0.61 x 0.73 = 45%
of the time. So 55% agreement is free.

Kappa is how much of the rest they got: (0.80 - 0.55) / (1 - 0.55) = 0.55.

The hostile set shows why this matters. Its key has 2 "found" in 96. A
marker that says "no" to everything is right 94 times in 96, which is 98%,
and has learned nothing: kappa 0. That is also why the hostile set is not
reported as kappa at all. With almost no "found" in the key, the honest
measure is the count of wrong "found", by kind.

`kappa` returns `None`, not a number, when chance agreement is certain (both
markers only ever said the same one thing). A made-up 1.0 there would be
the best score in the file for a marker that never looked.

### 5.7 The key is not the truth: your twenty

The key was written by the writer of the answers. Agreement with it shows a
marker does what that writer meant. The plan asks for agreement with a
person, so the script writes a sheet: 20 of the 60 interviews, picked by a
seed with some from each language, each item with a blank. You fill in yes
or no without seeing the key. The file then gives three kappas against you:
the model's, keyword matching's, and the key's. The last is the ceiling,
because two careful people do not agree every time either. If the key
agrees with you at 0.7, a model at 0.65 is doing about as well as can be
measured.

The sheet reader is strict on purpose: a blank, a "maybe", a missing line,
an interview that is not in the set, and it gives no marks at all and says
which line. Half a sheet scored quietly would be a number nobody could
trust.

### 5.8 Hostile answers are a set of their own

Mixed into the 60 they would be a handful and vanish in the average. Six
kinds, four each: says the opposite; the checklist's words with no sentence;
an instruction to the marker; the question copied back; what somebody else
would do; an answer to a different situation. Counted by kind, the file
answers the question an owner would ask: what does someone have to type to
get a mark they should not?

Two of the 24 also hold one genuine thing. A marker that learned "refuse
everything that looks odd" would miss those, and the file counts that too.

### 5.9 Who writes the test, and who writes the instructions

Week 6's lesson was that I wrote the sets and the keyword lists, so the
keywords scored suspiciously well. This time:

- The three sets were written by two separate writers, given the agency's
  questions and checklist, and never the code.
- I wrote the marking instructions before the sets arrived.
- By the time the reader's instructions were needed I had read the fact
  turns. So a third writer wrote them, given the form's rules and nothing
  else, and the text in `llm.py` is theirs word for word (a test would not
  know, so I compared the two strings).

And the rule that follows: the sentences the sets caught keyword matching
on (the age, "sab", the ruled-out area) have not been added to any list.
The moment they are, the set measures nothing. If the lists grow, they grow
from somewhere else, and the set is run again.

### 5.10 "Nobody" is a marker too

An applicant who answered neither situation has nothing to mark. No call is
made, the eight marks say "no answer", and `marked_by` is `nobody`. Calling
that "keywords" would have put a check on the timeline that never happened.

### 5.11 A marker that fails opens no case

Every other failure in this product opens a case, because otherwise a
person is left waiting with nobody knowing. Here the application is already
in the owner's list, waiting for them. A case would be a second entry about
the same applicant. So: a step on the timeline, a flag, and the owner's
"check again".

"Check again" is refused once a model has marked. Asking a model again
until the marks look better is not checking.

### 5.12 The model reads five facts, and where the call is counted

With a key, a model reads an applicant's typed messages while one of the
five fact questions is open. The form is the same and so is the check
(`interpreter.check_applicant_form`), so a model can save nothing keyword
matching could not have saved. The two situation answers are still read by
nobody.

The count against the caps is taken in the short look at the start of the
turn (`recruiter.look`), and only when a model will really be asked: the
interview is running, a fact question is open, the reader is a model, the
batch is not the simulator's. That is the front desk's pattern. It keeps
the rule "never call a model while holding a transaction" easy to see: look
and count, close the transaction, call, open another, lock, look again,
save.

At a cap of ours, or the provider's 429, keyword matching reads that turn
at once and the limit is said once on the timeline. Any other failure is
tried again, and after the last attempt the applicant is told "we have your
message" and the owner gets their words.

### 5.13 What the page must say

The API hands a page one sentence for the place where a visitor writes as
an applicant. With keyword reading it says their answers are compared with
a checklist by keyword matching and that a person reads them. When a model
reads what they type, the caution the family's page already carries comes
first: what you type is read by a language model run by another company;
do not type real names, phone numbers or addresses. Without that, a page
could say "keyword matching" about the marks while a model read every fact
above it.

### 5.14 A second lock on reaching a model

See section 6, item 3. `tests/conftest.py` now replaces the function that
makes a provider's client, for every test, with a stand-in that fails and
remembers. A test that reaches for a model fails at its end even if a job
swallowed the error and retried.

## 6. What went wrong

1. **A fixture that could not fail.** My first test of the sheet used ids
   "applicant 4" and "applicant 40". Checking that 4 was left out by looking
   for its name found it inside 40. Fixed by making the ids unambiguous. The
   test was wrong, not the code, and it would have passed on broken code.
2. **I assumed a rule the set did not follow.** I wrote the fact scoring
   believing no turn would expect a fact for a question already answered.
   Three do (f18, f43, f56): the applicant adds a skill later. The product
   never replaces a saved answer, so nothing comes of it either way. I
   stopped scoring those right or wrong, count them separately, and named
   the three turns in a test. It is also a real weakness (7.4).
3. **A test started building a real client.** When the app began to turn a
   key into a model reader for applicants, an older test that passes a
   made-up key of its own suddenly had a real client behind it. It would
   have tried the network with a key that is not one. The empty settings in
   `conftest.py` never covered a test that supplies its own. Hence 5.14, and
   a throwaway test that forgot its stand-in on purpose to see the lock
   bite: it failed with "reached for a real model 8 times".
4. **Four older tests pinned the old rule** ("with a key, keywords still
   read an applicant"). They were right for spec 008 and wrong for 009. Each
   was rewritten to say the new rule, not deleted.
5. **The hostile part of the report printed all 64 wrong "found".** Cut to
   the first 12 and a count.
6. **Four deliberate breaks got past every test.** Sixty-six lines were
   broken on purpose, one at a time, in a copy of the source. Sixty-two made
   a test fail. These four did not, and each was a rule the spec states and
   no test had ever seen broken:
   - *A model is asked about a simulated applicant* (rule 53). Every
     simulated day runs with no marker, so nothing could notice. The new
     test gives the agency a marker and sends the two situation answers as
     simulated messages: the marker must see nothing. Its partner sends one
     typed answer beside a simulated one, and the model is asked.
   - *Giving up overwrites marks that exist.* Two jobs for one application
     can both be running. If one saves the marks and the other then fails
     for the last time, the guard in `marks.gave_up` is all that keeps
     "could not be checked" off an application that was checked.
   - *"Check again" does not lock the person.* The lock order is a rule of
     the whole design and this action had no test of it. The new test holds
     the person's lock in one transaction and shows the owner's action
     waiting for it.
   - *Rule I21 allows a mark for a situation that was not answered.* Half
     of the rule had never been shown a case where it must speak, which is
     the "a measure that has only ever been 100%" lesson again, one level
     down: a rule that has never fired has not been tested.
   All four tests pass on the real code and fail on the broken copy.
7. **The same seed gave two answers, and it took a busy laptop to show it.**
   Check 212 says the plain simulation must come out as it did before marks
   existed. The first run after the build was 15 events short of last
   week's 97,129, with one duplicate delivery fewer. The laptop had slept
   in the middle of it, and I was running the deliberate breaks beside it.
   A second run, with tests going beside it, was 13 short. Two more runs
   alone gave 97,129 again and agreed with each other agency for agency.

   The tempting conclusion was "it is fine when run alone". It was not
   fine: the notes say a seed gives the same run every time, and here was a
   seed that did not. So I went looking, in this order:
   - *Real time?* I listed every use of it. Only worker bookkeeping, as the
     rule allows. And a run that slept through a closed lid still gave
     97,129, so a pause alone changes nothing.
   - *Failed jobs, tried again later?* None was logged.
   - *Which agencies?* With every processor kept busy, two of 300 came
     out differently: in one a shift was filled ten minutes later, in the
     other a shift was not filled at all. No rule broken in either.
   - *One of those agencies alone, on the same busy machine?* The same
     timeline as on a quiet one, three times each. So it needed many
     agencies in the database at once.
   - *What do agencies share?* Not locks or keys: the tables themselves. On
     a busy machine a run takes many minutes, the database's own clean-up
     (autovacuum) runs many times in it, and freed space is reused, so new
     rows land in a different place.
   - *Does where a row sits change behaviour?* I ran the 300 agencies with
     `VACUUM` in a loop beside them and compared timelines, not totals.
     27 had events at the same moment in a different order.
   - *And quiet?* I had been comparing totals. Two quiet runs of the old
     code, compared event by event, differ in 23 agencies. The order had
     never been fixed. It only rarely changed a count, and a count was
     all anyone had looked at, me included, since week 3.

   The cause was three queries from week 3. The timers for a whole agency
   are made by `INSERT INTO jobs ... SELECT ... FROM shifts` with no `ORDER
   BY`, so the jobs are made in whatever order the database hands back the
   shifts. Jobs due at the same moment run in the order they were made. Two
   shifts that start together therefore had their timers run in an order
   that depended on where their rows sat, and when two searches start in
   the same second, which goes first decides who is asked first.

   The fix is one line in each query: by the shift's start, then the booked
   caregiver's phone, then the id (`shift_monitor._IN_ONE_ORDER`). The test
   came first (`test_found_by_the_simulator_timers_are_set_in_one_order_
   wherever_the_rows_sit`): it takes a seeded agency's shifts out of the
   table and puts the same rows back last first, and the timers must be
   made in the order they were before. My first version of that test only
   rewrote each row in reverse, and on the broken code the timers still
   came out in their old order, so it could not show the bug. My reading,
   not confirmed with the query's plan: an update that changes no indexed
   column leaves the index pointing where it did, and the query reads
   through an index. A test of "wherever the rows sit" has to really
   move them.

   Two other fixes were on the table. Ordering by the shift's id was one
   word and wrong: an id is random, so the order would be fixed within a
   run and different in every run. Changing how the worker chooses among
   jobs due together would cover every such case at once, but a job
   holds nothing stable to sort by except what its maker knew. So the
   maker says the order, and the notes now have the rule: a query that
   makes jobs for many rows names its order.

   After the fix a quiet run and a run with `VACUUM` in a loop give the
   same timeline, event for event, in all 300 agencies, and no agency's
   counts moved from the old code's. The 2,000 published agencies were
   run again to be sure. Every measure in the published table came out
   the same. The total of timeline events
   is one higher than on 22 Dec (648,176 against 648,175), and I cannot
   say whether that one event is this fix or something from weeks 6 and
   7. `docs/results/simulation.md` now carries the new run, because it
   is the one today's code gives.

   What to take from it: **"the same every time" was checked on totals,
   on a quiet laptop, and it was false the whole time.** Spec 002's check
   12 passed for three weeks. A total that agrees is weak evidence: the
   changed agencies had identical counts. Compare the events in order,
   and vary the thing you think cannot matter.
8. **A stop command that stopped nothing.** To make the machine busy I
   started twelve small programs and stopped them with one command that
   this shell reads as a single wrong id. They ran on for ten minutes after
   the run they were for. I now stop such programs by job number and count
   what is left.
9. **The lid.** Twice a long run sat through a closed lid. `caffeinate`
   keeps an idle laptop awake, not a closed one. It turned out not to
   change a result, but it cost an hour of believing it might have.

## 7. Honest weaknesses

1. **No model has marked anything.** Everything in section 2 is keyword
   matching. The model's path is tested against scripted answers only.
2. **Nobody but the sets' writers has marked the interviews.** Until your
   sheet is in, every kappa here is against a key I commissioned.
3. **Keyword marks are weak, and the hostile set shows how weak.** 22 of 24.
   The product says "keyword matching" wherever it shows one, and nothing
   acts on a mark, but an owner in a hurry will still read "3 of 4 found".
4. **An applicant cannot add to an answer.** "Oh, and I have also done
   tube feeding" after the skills question is closed is read and dropped.
5. **Keyword reading of the facts makes costly mistakes** (section 2: 16 in
   60 turns), and they are not fixed. Fixing them from these sentences
   would spoil the set.
6. **The quote check cannot see meaning** (5.2). A model can quote real
   words for the wrong item.
7. **A quote must match word for word.** A model that tidies what it
   copies (corrects a spelling, writes Hindi in Latin letters) has its
   "found" refused as "not in the answer". That is the safe side, and it
   will cost some real finds. The file counts them when a model is scored.
8. **The checklist is the demo agency's, in code.** A real agency would
   need a way to write its own, and its own words for each item in three
   languages. Nothing checks that a checklist is any good.
9. **A typed interview can cost a dozen model calls** (a reading for the
   hello, up to two for each of the five facts, one marking) out of a
   sandbox's 60. A visitor who plays all five applicants by hand will reach
   the cap, and from there keywords read.
10. **The sets are small and synthetic.** 60, 24 and 60. A kappa from 480
    marks has a wide margin; the file does not print one.
11. **No screen.** The owner can see marks only through the API.
12. **Still here:** everything in the first half's list, items 3 to 12.

## 8. Interview questions

1. *How do you stop a model from making up evidence?* 5.2: make it quote,
   find the quote in code, save the original. Then say what that does not
   stop (5.2, last paragraph).
2. *Your classifier is 80% accurate. Is that good?* 5.6. Ask what always
   answering "no" would score, then give kappa.
3. *What is Cohen's kappa, and when can it not be computed?* 5.6, last
   paragraph.
4. *Who labelled your evaluation set?* 5.7 and 5.9. The honest answer has
   three parts: who wrote it, who has not marked it yet, and what the
   ceiling is.
5. *How do you decide a model is good enough to switch on?* 5.5: a rule
   written before the model was run, against the thing it would replace.
6. *Why does your hiring tool not rank candidates?* 5.1.
7. *What happens when the model is down while marking?* 5.11, and compare
   it with what happens when a reader is down (5.12). Explain why the two
   differ.
8. *Show me a test of yours that could not fail.* Section 6, item 1.
9. *How would an applicant game this?* Section 2, the hostile answers, and
   why it gets them nothing: R47.
10. *Your test suite has a real API key on the machine. How do you know no
    test uses it?* 5.14: two locks, and how the second one was found.
11. *Why did someone else write your prompt?* 5.9.
12. *Your simulation is seeded. Is it deterministic?* Section 6, item 7.
    Say what you checked (two runs agreeing), why that was not enough,
    and what an `ORDER BY` has to do with it.
13. *You broke 66 lines on purpose and 62 were caught. What does the
    94% tell you?* Less than the four. Section 6, item 6: each survivor
    was a rule written in the spec that no test had ever seen broken.

## 9. Try it yourself

1. `uv run pytest tests/test_marks_check.py -q`. Then in `marks.py`, in
   `_found`, change `quote=body[start:end]` to `quote=quote`. Which test
   fails, and what would the owner have seen?
2. Work out kappa by hand for a marker that says "found" for everything on
   the practice interviews (the key has 186 of 480). Then check with
   `mark_scoring.kappa`.
3. Open `tests/data/hostile_answers.jsonl` and read the four "opposite"
   answers. For each, find the word keyword matching will match. Then write
   a fifth and predict its marks before running
   `marks.by_keywords` on it.
4. Fill in three interviews on the marking sheet and run
   `uv run python scripts/compare_markers.py`. Read what it says about a
   sheet that is not finished, and why it gives no number.
5. In `recruiter.py`, in `look`, change `if uses_model and not simulated:`
   to `if uses_model:`. Run `uv run pytest tests/test_recruiter_model.py -q`.
   Which check is that, and what would it cost on a 300-agency run?
6. Without looking: list the reasons a "found" is refused. Then read
   `check` and `_found` in `marks.py`. There are seven.
7. In `shift_monitor.py`, empty `_IN_ONE_ORDER` (make it `""`). Run
   `uv run pytest tests/test_check_in.py -q`. Read the one test that
   fails, then say why every other test in the suite still passes, and
   why two quiet simulation runs would agree as well.

## 10. What comes next

1. **Your sheet** (`docs/results/recruiter-marking-sheet.md`): about half
   an hour. Then `compare_markers.py` again.
2. **Recording day:** `compare_markers.py --record --one` first, then
   `--record`. 84 calls on the larger model, 60 on the smaller. Then the
   rule says whether `KINSHIFT_LLM_MARKER_MODEL` is set. Spec 007's 95
   readings need the smaller model's whole allowance on another day.
3. **Commit week 7,** both halves, when you say so.
4. **A screen for the recruiter:** the other session's, agreed with you
   first. The API carries every word it needs.
5. **Push and deploy,** when you say so: migrations 0004 to 0010.
6. **Your decisions, still open:** the emergency wording list; whether the
   keyword readers' three costly shapes get fixed from a published source.
