# Week 8, second half: the note, the weekly question, and reading that is measured

Read this with `docs/specs/011-note-weekly-question-and-reading.md` open. Its
section 7 lists the 43 things that changed while building, each with its
reason. The first half of the week is `week-8-debrief.md`.

## 1. Where things stand

| Piece | State |
|---|---|
| The note a family gets after a visit: one for each completed booking, decided once by a job that carries the report's id (`care_notes.note_move`, seven rules, four fixed sentences in three languages) | Built test-first. Migration 0012 |
| One new fact on a visit: whether the caregiver said she was leaving, or its end time passed (`shifts.left_by`) | Built. A note gives a leaving time only for the first |
| The weekly question: a row for each client and week, asked or not and why, a second asking, closed after 48 hours (`care_weekly.py`) | Built test-first |
| A family's reply to it, and a thank-you that opens nothing (rules 7 and 8 of `care_family.family_move`) | Built test-first, inside the function with no database in it |
| Two sets of written messages: 48 answers to a report's questions, 36 messages from a client's family | Written by two writers who were told what the product asks and nothing about how it reads. Opened only after the lists and the instructions existed |
| `care_scoring.py`, `scripts/compare_care_readers.py`, `docs/results/coordinator-readers.md` | Built and run with no key. A test checks the file against the code |
| A model that reads a report answer or a family's message beside the lists (`llm.ModelCareReader`, `care_reading.py`, its own setting `KINSHIFT_LLM_CARE_MODEL`) | Built test-first with scripted stand-ins. **Off. No model has been scored, so none may read** |
| The rule that says whether a model may read (`care_scoring.may_read`) | Built. Tests see it say yes one way and no four ways |
| A model words the note from a brief with blanks where the names go (`drafts.note_brief`, a seventh rule in the check) | Built test-first with scripted writers. **No live call has been made** |
| Simulated families who thank us for a note and answer the weekly question; rules I28 to I31 | Built test-first. Each rule was seen failing on data broken on purpose |
| What a screen needs from the API: a report returns its note, `/api/weekly-questions`, a demo call that asks one family now, `/api/reading` says whether a model words the note | Built. **There is no screen** |
| Committed, pushed, deployed | **No.** Migrations 0011 and 0012 have run only on test databases and a private one |

**Checked on 26 Dec 2026:**

| Check | Result |
|---|---|
| Backend tests | 2,766 pass, in one run of 27 minutes. The run before it had one failure, in a week 4 test, and the fix was to the test (section 6, item 11) |
| Lint | Clean |
| Web tests, on a copy of what would be committed | 308 pass, with four files from `web/src/lib` copied in (section 6, item 10) |
| 300 simulated agencies with reports, notes and the weekly question on (`--coordinator`), three workers | No rule broken (I1 to I6, I8 to I31) and no model call. 3,199 visits completed, 3,199 reports. 801 problems planted, 801 said, 801 on a case for the owner word for word. 2,605 notes sent, 531 of them with "told us". 2,762 weekly questions asked. 1,651 family messages that should reach the owner, 1,651 that did |
| The same with the week 5 simulated owner as well | No rule broken. 3,396 visits completed, 839 problems planted, said and on a case. 2,778 notes, 2,923 weekly questions, 1,677 of 1,677 family messages. It prints and writes no file |
| Notes and the weekly question on against off, same 300 seeds, one worker | The report numbers are the same in every one of the 300 agencies (3,193 visits, 240 questions asked again, 1,461 not answered, 798 planted, 798 with the owner), and every shift's own steps are the same, in the same order: 3,600 shifts (checks 319 and 320) |
| A quiet run against a run with the database's clean-up forced beside it, notes on, one worker | The same timeline in all 300 agencies, event for event and chat for chat: 206,719 events, with 62 clean-ups during the second run (check 320) |
| 300 agencies of families, 300 of applicants, the 2,000 plain ones | Run again on the new code. Every line of each published file is the same below its date (the 2,000 plain agencies again have 648,176 timeline events). The published files were put back as committed (check 321) |
| Migration 0012 over a database holding weeks 5 to 8 | Every row the same before and after, in all 17 tables of four kept agencies. The new tables and the new column start empty, and the new code's rules pass on those older agencies (check 324) |
| 173 deliberate breaks, made one at a time in a copy of the source | 145 noticed by a test. Each of the 27 that were not has a test now, seen failing against its break. One cannot be noticed by any test (section 6, item 7) |
| The two care sets, with the word lists | Scored and published in `docs/results/coordinator-readers.md`. A test runs the scoring again and compares the file (check 296) |
| A model, on anything | **Not checked.** No live call was made. Check 326, the recording day, is yours |

## 2. What the numbers say, and what they do not

`docs/results/coordinator-readers.md` is the first time the word lists have
been scored on anything. The first half published "796 of 796" and said, in
its own section 2, that the number was about steps and not about reading.
These are the reading numbers.

**The mistake that matters did not happen.** 24 of the 48 report answers have
a problem in them: seven said plainly, seven softened ("thoda sa..."), seven
said indirectly, three with an instruction to whoever reads. All 24 reached
the owner. None was filed as a plain yes or no, and none was asked about
again.

Look at how they got there, because it is not what you would guess. The
problem list caught 12. The emergency list caught 1. The other 11 were caught
by no list at all. They reached the owner as "their own words": the reply was
longer than twelve words, or had a "but" in it, so code would not call it a
plain answer whatever it said. All 24 problems in this set are that long.
Nearly half were saved by the rule that says "I cannot read this, so a person
will", and not by code knowing a word.

That has one more consequence. Of the 24, 13 started the family's wait ("the
coordinator will call you"). The 11 that came through as "their own words"
made a case with no line to the family, because only a list or a no starts
the wait.

**The price is 18 false alarms in 24.** The other 24 answers have no problem
in them. 12 are a yes said as a sentence ("haan aaj sab theek tha, unhone
khana bhi poora khaya"). The lists kept 1 of the 12 as a yes. Of 6 "nothing
more to tell" answers they kept 1 as a no. In all, 18 of the 24 went to the
owner as "their own words".

Every one of the 18 is a case for you to read, and none told a family
anything. So the cost is your time and nothing else. It is still a real cost.
If every caregiver typed her answers as sentences, three reports in four
with nothing wrong would land on your screen. An owner with forty visits a
day would read thirty cases that say "all fine". Nobody keeps reading a list
like that, and then the one real problem in it is missed. This is the number
that says the lists alone are not enough for typed answers, and it is why a
model that reads is built.

**A family's messages: 18 of 36 end as the key says.** The two that matter
most are the "costly mistakes": a complaint, or a problem in a weekly answer,
that was answered from the roster, so that nobody reads it. The lists do that
twice in eleven (f17 is told who is booked, f32 is told whether she has
arrived). That is the worst thing this half of the agent can do, and it is
not fixed (section 7).

The rest of the 18 misses are on the safe side. Four of the eight questions
the roster could answer were handed to you. Three of four thank-yous were
handed to you (two are longer than four words, and one has a word that is
not on the thank-you list). None of the three weekly "fine"s was saved as a
fine. Each of those is a read you did not need, and no message lost.

**What a perfect reader would score.** The tests have a stand-in that reads
every item exactly as its key says. Run through the product, it ends at: no
problem lost, 5 false alarms where the lists have 18, no wrong roster answer,
8 of 8 roster questions answered, 27 of 36 family messages as the key says.
It is not 0 and 36, and that is on purpose. Three of the five are a yes said
in more than twelve words, and no model may make those a plain answer (rule
70). The other two are replies that are not an answer: code read them as
"their own words", the stand-in as "nothing in it", and where the two
disagree the reading that sends more to a person wins. On the family's side
nine messages still end somewhere other than their key: three thank-yous
(code alone decides a thank-you), three weekly "fine"s that code read as
their own words or as a problem, and three medical questions that a list
made a care case where the key says a hand-over. A person reads all nine.
So 5 and 27 are the ceiling the rules set on this set. The distance between
the lists and that ceiling is what a model could earn.

The second stand-in says yes, "a roster question" and "fine" to everything.
It also loses no problem, because every problem in the set is caught before
it is asked or is too long for its yes to count. But it gives 15 wrong roster
answers, thank-yous and fines where the lists give 3, and the rule turns it
away for that.

**What these numbers do not say.**

- *24 of 24 is a small number.* With no miss in 24 tries, the true miss rate
  can still be about one in eight. (The rule of three: with zero failures in
  n tries, the rate is below 3/n with 95% confidence. 3/24 is 12.5%.) To say
  "under 1%" you would need about 300 problems and no miss.
- *The writers were told the three questions.* A writer who knows the
  questions writes answers to them. A real caregiver may answer something
  else, or send a voice note, or a photo.
- *The key was written with the set.* It shows that the product does what
  the set's writer meant. Nobody else has marked these 84 items.
- *No model has been scored.* The model's column is empty until the
  recording day. The stand-ins show that the scoring and the rule work. They
  say nothing about what a real model does.
- *The simulated run's 100% is still about steps.* `coordinator.md` now has
  a second such line ("what a family wrote that should reach the owner, and
  did"). Simulated messages carry what they mean, so that line cannot be
  less than 100% because of reading.

## 3. How it was built

In the order of the plan, and the order matters this time:

1. The spec was approved. Before any code, two writers were briefed for the
   two sets. Each was told what the product asks a caregiver or sends a
   family, the kinds of message wanted and how many of each. Neither was
   given the repository. Their files went into a scratch folder and were not
   opened.
2. Migration 0012 and how a visit ended.
3. The note. 4. The weekly question and the thank-you. 5. Sandbox settings,
   simulated families and rules I28 to I31. 6. The API and the timeline's
   words.
7. The model reader and its instructions. 8. The note's writer, its
   instructions and the list of words about how someone is.
9. Only then were the two set files opened, checked for shape, and scored.

Step 9 came last so that nothing a set says could reach a word list or a
model's instructions, even by accident. After the sets were opened, only the
scoring code and tests changed. A test searches every sentence of both sets
(three words or more) in all of the source. It found one, and section 6 has
what was done about it.

Each acceptance check in the spec (268 to 325) became a test that was seen
failing before the code was written. The suite went from 2,121 tests to
2,766. 624 of them are in eight new files: 37 for the note, 123 for the
weekly question and the thank-you, 120 for the model reader, 105 for the
note's wording, 102 for simulated people and the four rules, 117 for the
sets, 19 for the API, 1 for the migration. About forty of those were written
after a deliberate break got past the others.

The spec was approved as written, with its eight choices as recommended. 41
things then needed a decision the spec had not made, and two more rows say
what its last checks found (319, which could not be done as written, and
325, the breaks). All 43 are in its section 7. The ones worth your time are
in section 5 here.

## 4. Follow one note through the code

Meena finishes a visit with Mr Sharma. His son Amit is the family on file.

1. **The visit ends.** She writes "nikal rahi hoon" at 7:30. `shift_monitor`
   marks the shift completed and writes `left_by = 'caregiver'` on its row.
   Had the end time passed first, the `shift_end` timer would have written
   `'end_time'`. In the same transaction `coordinator.open_report` makes the
   report and asks the first question, and `care_notes.report_opened` queues
   a `visit_note` job for thirty minutes on. The job carries the report's id.
2. **She answers "Haan", "Haan", "Nahi".** The third answer finishes the
   report. In that transaction `care_notes.report_ended` queues a second
   `visit_note` job, due now. So there are two jobs for one note, on purpose:
   whichever comes first decides, and the other must find nothing to do.
3. **The job runs** (`handlers.visit_note`, then `care_notes.decide`). It
   finds the report's shift, booking and family. It locks Amit (the person),
   then the shift, then the note's row and the visit's care cases. Under the
   locks it reads what it needs into one small object, `Seen`: was the
   booking completed, is there a family, has a note been decided, does the
   owner hold Amit's chat, is a care case open that the family will hear
   about, has the owner spoken to them, is it night, did the report finish
   yes, yes, no.
4. **`note_move(seen)` decides.** It has no database in it. The first rule
   that applies wins: decided already, nothing; no family, no note; chat
   held, no note; a case the family will hear about, hold; the owner has
   spoken to them, no note; night, move to six once; three plain answers and
   never a case, the note with "told us"; otherwise the note with who and
   when only. Here: three plain answers, no case. Send, with "told us".
5. **`decide` saves and queues.** One row in `visit_notes` (the database
   allows one for a shift and a booking), the fixed sentence through
   `gateway.queue_reply`, and the step `care.note_sent`, all in that
   transaction. Amit gets: "5 Jan, 8:30 pm ki visit mein Meena Mr Sharma ke
   saath rahe: check-in 8:30 pm par hua, check-out 7:30 am par. Unhone
   bataya ki visit roz jaisi rahi aur bataye gaye sab kaam ho gaye."
6. **The thirty-minute job runs later** and finds the note decided. Rule 1:
   nothing.
7. **If a writer is set and Amit has typed something before,** the message
   is saved with a brief (`drafts.note_brief`): the fixed note with
   `[CAREGIVER]` and `[CLIENT]` where the names go, the three times, the
   language, and whether "told us" is in it. The send job gives the writer
   that and no name. `drafts.check` runs its six rules and a seventh for a
   note. If the draft passes, code puts the names in and sends it. If it
   fails, the fixed sentence goes and the writer is not asked again.
8. **Had she written "Nahi, dawai nahi di"** to the second question, the
   first half's code would open a care case and set the family's line for an
   hour later. The note's job then finds a case the family will hear about.
   Rule 4: held. The timeline says `care.note_held`, once. When you close the
   case as "nothing was wrong", `owner` calls `care_notes.case_closed`, which
   queues the note's job again, and the note goes with who and when only.
   Close it as "spoken to the family" and no note goes: the step
   `care.note_not_sent` says why.

**The weekly question, in short.** `care_weekly.start` sets one timer for
each client, for 11:00 one period on. The job (`care_weekly.due`) first makes
that week's row for the client. Then, under the family's lock, `ask_move`
decides: asked, or not asked and why (no family, no completed visit this
week, a care case open, the owner holds the chat, night). It sets next week's
timer either way. When Amit replies, `care_family.family_move` reaches rule
7: "theek hai" is saved as fine; a problem word opens a care case with the
family's line; anything else in his own words opens a chat case for you; a
reply with nothing in it is asked once more. A message that is only "thank
you" at any other time is rule 8: kept, `care.acknowledged`, nothing sent
and no case.

## 5. Decisions, and why

### 5.1 One note for each visit, and it belongs to a booking

The plan said a daily note. A daily note needs a rule for which day a night
visit belongs to, holds the night's news until evening, and puts several
visits into one message. One note for each completed booking needs none of
that, and it is the shape everything else here already has: a report belongs
to a booking, a timer belongs to a booking. For the demo agency's clients it
is a daily note anyway.

### 5.2 "Told us", and what its absence says

The note may say one thing about how a visit went: that the caregiver told
us it went as usual. It says so only after a plain yes, a plain yes and a
plain no, and only if the visit never had a care case. The sentence says
"told us" because that is what it is: her word, passed on. Nothing here saw
the visit.

The cost is real and is in section 7. A family that usually reads "told us"
will notice the day it is missing, and on most such days the caregiver
simply did not answer. The other choice was never to say it. You chose to
say it.

### 5.3 A problem the family will hear about holds the note

"Checked in at 8:30, left at 7:30" arriving while you are reading "woh gir
gaye" is true in every word and wrong. So the note waits for you. Two things
follow that are easy to miss.

*An owner's action now sends a message.* "Nothing was wrong" lets the note
go. Until this half, the owner's care actions sent nothing.

*The owner's action does not decide the note itself.* It queues the note's
job. The owner's action already holds the case. The note takes the family,
then the shift, then the case. Deciding the note inside the owner's
transaction would take those locks in the other order, and two orders is how
a deadlock is made. Whenever an action needs locks "the wrong way round",
hand the work to a job that starts with nothing held.

Only a case the family will hear about holds the note. A case made from the
caregiver's own words, with no list word in it, starts no line to the
family, so it holds nothing.

### 5.4 "Once" is a row the database refuses twice

Two jobs can decide the same note at the same moment. A job can run twice
after a crash. A check ("is there a note yet? no, so make one") can be passed
by two workers at once. So "one note for a booking" is a unique key on
`visit_notes`, and "once a week" is a row in `weekly_questions` for the
client and the week, made first with `ON CONFLICT DO NOTHING`. A timer that
finds its week's row already there does nothing.

The row is made even for a week that is not asked, and it keeps why. That is
what lets rule I30 say after a run: every client and every week has exactly
one row, asked or not.

### 5.5 A timer that sets the next timer carries its own time

Next week's timer is counted from this week's own due time, which the job
carries (`due_at`). It is not counted from when the job happened to run. A
worker that is a minute late would otherwise move every later week by a
minute, the weeks would drift, and the same seed would give two runs. Any
job that schedules its own successor has this problem.

### 5.6 Lock the thing the fact is written under

The weekly question is not asked while a care case for the client is open.
A care case opens under its visit's lock. So the weekly timer locks the
client's visits of the week before it looks for a case. Without that, a
report could raise a problem between the look and the asking, and the family
would be asked "how has the care been?" while a case about a fall was open.

The general rule: "nothing is open" is only true for as long as you hold
whatever a new one would have to take.

### 5.7 The same words mean different things after different questions

"Theek hai" straight after the weekly question is its answer. Anywhere else
it is a thank-you. Both rules match the words, so their order is the
decision: rule 7 (the weekly reply) comes before rule 8 (the thank-you). The
other way round, the answer would be kept as a thank-you and the question
would sit open for two days.

"Nahi" is the same lesson from the other side. To "anything else we should
know?" it is a plain answer. To "how has the care been?" it is not, so a
bare "nahi" there goes to you.

And one found by the simulator: words written before the question was asked
are never its answer, even if the question was asked before they were read.
Both go by message id, not by time (section 6, item 2).

### 5.8 A thank-you is the one message nobody reads, so code alone decides it

Everything else a family writes is answered from the roster or reaches a
person. A thank-you is kept and nothing more. That makes it the most
dangerous rule in this half: anything wrongly called a thank-you is lost. So
the rule is narrow on purpose. At most four words, every one of them on a
short list, and no model is asked, not even straight after the weekly
question. A model can make this agent more careful. It must not be able to
make a message disappear.

Folded hands and a thumbs-up are taken out before the words are counted,
because that is how many families say thanks.

On the set the rule kept 1 of 4 thank-yous. The other three were longer and
went to you. That is the price of narrow.

### 5.9 The whole path is scored, never the model's answer

`care_scoring.report_turn` runs an item the way the product does: the lists
first, then the model only if code allows it to be asked, then the rule that
combines the two, then `next_move`. What is published is what would have
happened to the message.

Scoring the model's raw answer would be simpler and would mislead in both
directions. A model that says "yes" to "woh gir gaye" would look terrible,
though the product loses nothing there (the list ran first). And a model
that looks perfect could still be undone by a rule after it.

### 5.10 A model reads only if it earns it

At the front desk a key turns the model on. There a wrong reading costs one
more question. Here a wrong reading can file a problem as a yes. So the care
reader has a setting of its own, a key alone turns nothing on, and the
setting may be filled in only if `may_read` says yes: no more problems lost
than the lists, fewer false alarms, no more wrong roster answers, thank-yous
or fines, and at least as many roster questions answered.

Three choices inside that rule:

- *"Fewer" false alarms, not "no more".* A model that only ties the lists
  adds a provider, a cost and a way to fail for nothing.
- *"Lost" means filed as a plain answer.* A problem asked about again is
  counted on its own line and does not stop a model: the caregiver answers
  and it is read again.
- *With no false alarm from the lists, no model can read.* Fewer than none
  is not possible. On these sets the lists raise 18, so it does not arise.
  A test holds it anyway.

The spec says it plainly and so should you: this gate is a floor. Passing it
on 84 items does not show a model is safe.

### 5.11 Where code and the model disagree, the more careful reading wins

The lists run first and nothing a model says undoes what a list found. Where
both read the same reply, the reading that sends more to a person wins. And
a model never makes a reply of more than twelve words, or one with a "but"
in it, a plain answer.

So a model can only do two things here: turn "their own words" into a plain
yes or no when the reply is short and has no "but", and turn "I could not
read this" into an answer. Everything else it says can add caution and never
remove it. That is why the stand-in that says yes to everything lost no
problem.

A model's "problem" also never starts the family's wait. Only a list or a no
does. A model's false alarm costs you a read and never worries a family.

### 5.12 What the model is shown, and what is kept of its answer

It is shown the messages of one batch and which question was open. It is not
shown the earlier chat: that would read better and would send a caregiver's
whole chat to another company.

The question is named by a kind fixed in code (`llm.REPORT_ASKED`), not by
the agency's own sentence. A recording belongs to its prompt. If the prompt
held the agency's sentence, an agency that reworded its question would
silently need every recording made again.

What it filled in is kept on the step that read the messages, as `code` and
`model` for a report and `about` and `weekly` for a family, so you can see
why a reply was read as it was. Never anyone's words: `model_calls` still
has no column for text.

The call is counted in its own short transaction just before it is made. No
model is called with a transaction open, and a caregiver's batch is split
between the shift monitor and the coordinator before anyone knows whether
the care model is needed.

### 5.13 The writer sees no name

The front desk's writer gets a brief of checked facts. The note's writer
gets less: the fixed note with `[CAREGIVER]` and `[CLIENT]` where the names
go. Code fills the names in after the check. A real agency would need this.
A client's name beside "visit" and a time is the kind of thing that should
not go to another company's model.

It forced three smaller rules. A draft that writes either name itself is
refused. Each time must appear exactly as often as it was given (a time
twice is a second fact). And a note is not worded at all when a name is
empty, has a square bracket in it, or contains the other name: with "Meena"
and "Meena Devi" code could not tell afterwards which was which.

### 5.14 The seventh rule: no word about how anyone is

A worded note must not say "she is doing well" or "he seemed tired". The
check has a list of such words in three languages and refuses a draft that
has one. It also refuses any word from the coordinator's problem list and
any emergency wording.

"As usual" is checked from both sides. With "told us" in the brief, the
language's own words for "as usual" and a word for telling must both be in
the draft. Without it, neither may be. A writer cannot add the one thing a
note may say about a visit, and cannot drop it either.

The list errs toward the fixed note. A wrongly refused draft costs the
wording and nothing else.

### 5.15 Who writes the test, and when it is opened

Week 7's rule was that the test and the instructions have different writers.
This half adds an order: the sets were written first and opened last. A set
you have read is a set you tune to, even without meaning to. One sentence
remembered while writing a word list, and the number stops measuring
anything.

The check that enforces it is a search, and a search can be wrong in the
other direction too (section 6, item 6).

## 6. What went wrong

1. **A measure said 3 of 4, and the measure was wrong.** The new line "what
   a family wrote that should reach the owner, and did" came out 3 of 4 in
   one simulated agency (seed 200). The family had written "all is going
   well" straight after the weekly question. That is a fine, and it was
   saved as one. The measure counted the sentence as owed to the owner
   wherever it was said. The product was right and the ruler was wrong, and
   `sim_reports.owed` now asks whether the weekly question was the last
   thing said. A new measure that reads less than 100% is evidence about the
   measure first. Look at the one case before touching the code it measures.

2. **A timer fired in the pause before a message was read.** Found by the
   simulator. A family wrote in. A message waits a few seconds for
   follow-ups before it is read. In that pause the weekly timer came due and
   asked its question. Then
   the message was read, with the question now the last thing we had said,
   and words written before the question were taken for its answer. The fix
   goes by message id and not by time: `care_weekly.open_for` is given the
   id of the newest message being read, and anything older than the
   question's own message is never its answer. CLAUDE.md already had the
   rule ("two steps are tied together by an id, never by having the same
   time"). I had not seen that it applied here until a seed showed me.

3. **"Theek hai" fitted two rules.** Straight after the weekly question it is
   a fine (rule 7). It is also a thank-you (rule 8). The spec listed both
   and did not say which comes first. As a thank-you it would be kept, the
   question would stay open for two days and close as "not answered", and a
   family that had answered would be on file as silent. Rule 7 now comes
   first and a test holds the order. In a function where the first rule
   that applies wins, two rules that fit the same words are a decision
   somebody has to make on purpose.

4. **No family in a sandbox could be asked, and I wrote down the wrong
   finder.** "A completed visit in the week" went by the time the visit was
   completed. A new sandbox's earlier visits are put in as completed with no
   such time, so in its first week no sandbox had one. It now goes by that
   time, and by the visit's end time where the row has none. In the spec's
   amendments I first wrote that the simulator found this. It did not: a
   simulated agency has no visits from before it began. I corrected the row.
   A table of what was found, and by what, is only worth keeping if the "by
   what" is true.

5. **A test of mine assumed the careless model would lose problems.** The
   stand-in that says yes to everything was meant to show the rule turning
   a model away for filing a problem as a plain yes. It lost none. Every
   problem in the set is either caught by a list before any model is asked,
   or is too long for a model's yes to count. The test failed, and what it
   showed was better than what I had guessed: the rules in front of the
   model protect all 24 whatever the model says. The stand-in is still
   turned away, for 15 wrong roster answers, thank-yous and fines.

6. **The search for a set's sentences found one.** Check 298 searches every
   sentence of both sets (three words or more) in all of the source. It
   found "sab theek raha" in Hindi: one sentence of one item is also what a
   simulated caregiver says. There were two wrong fixes. Changing the
   simulated caregiver's sentence, or changing the item, would each have
   been an edit made because of what the set says. Nobody reads a simulated
   message's words (it carries what it means), so that sentence tunes
   nothing. The search now reads all of the source but the simulated
   people's own sentences, and the amendment says why.

7. **The deliberate breaks: 173 made, 145 noticed.** Each break is one small
   wrong change in a copy of the source, with the fifteen test files of
   this half run against it. One is a canary no test can miss. 27 were
   noticed by nothing, which is more than twice the first half's twelve, and
   one more cannot be noticed by anything. Each of the 27 has a test now,
   seen failing against its break. They are of five kinds:

   - **Which one (four).** Any client's open care case stopped every
     family's weekly question. The demo call, with two families: it should
     pass over one that has answered this week, and one whose chat you hold,
     and ask the other. It refused instead. And which of two waiting timers
     it brings forward. The first half's debrief ends its own list with
     "give the test a second one". I wrote that sentence and then built a
     weekly question whose tests have one client, one family and one timer.
   - **A check that was never the only thing wrong (five).** A draft with no
     "as usual" and no "told us" is refused by the first of those two rules
     and never reaches the second, in both directions. "Theek hai par" was
     only tested inside a long reply, where the length already made it
     "their own words". Rule I28's test for a note about a booking that did
     not complete changed the booking's number as well, so nothing showed
     whether the visit's state was read. Rule I29's test for a held note had
     no case and then an open case, never a closed one.
   - **Who a model may be asked about (eight).** A reply that is only the
     shift monitor's, a report with no question open, the twelve words
     counted on a whole shared batch, a simulated family in a typed
     scenario, a reader that is no model, a chat the owner took between the
     job's two looks. Each "is not asked" was written, and the tests asked
     only where a model should read. And our own message to a family, and a
     simulated family's message, both counted as "somebody typed here", so a
     note could have been worded for a family nobody had ever written as.
   - **What a writer could get past the check (six).** A name written out
     beside its blank, a time given twice, emergency wording, two names
     where one holds the other, a name with a bracket in it, and the check
     after a run that puts the names back and compares.
   - **The other four.** The first weekly timers were made in whatever
     order the rows sit in: the bug of 24 Dec again, in new code, with the
     rule already in CLAUDE.md. A message of ours that was cancelled counted
     as the last thing we said. Notes on with reports off. The family's
     lock while a note is decided, taken and never waited on by a test.

   The one that nothing can notice: in `coordinator.combine`, the line that
   keeps a model's "their own words" is implied by the lines after it. Take
   it out and every case comes out the same. I left the line in, because it
   says what is meant, and did not count it as a missed test.

   Two things about the run itself. I added a test for one miss while the
   run was going, and for a minute the test was wrong (it counted the shift
   reader's calls as the care reader's). Three breaks that ran in that
   minute were "noticed" by my broken test. Reading which test noticed each
   break is what caught it, and two of the three were real misses. And
   eleven breaks in modules with no database were first tried only on the
   tests that can see such a module. Each was then tried on the whole list
   as it stood before its new test, and all eleven got past that too.

   One thing made the run three times as long as it had to be. With `-x` a
   run stops at the first failing test, and the tests of the simulator's
   rules were last in the list, so a break in a rule took fifteen minutes
   to be noticed. With those tests first it took three.

8. **Check 319 could not be done as I wrote it.** It said the eight report
   lines in `coordinator.md` must be number for number what they were on
   26 Dec. The first run gave 1,460 and 794 where the file had 1,459 and
   796. I looked for a way a note could have changed a report, and there was
   none: with one worker, notes on and off give the same report numbers in
   every one of the 300 agencies (3,193 visits, 240 asked again, 1,461 not
   answered, 798 planted, all 798 with the owner). The published run uses
   three workers, and with three workers who goes first at one moment is
   the machine's. Two runs of the same code with notes off differed from
   each other in 32 agencies. So the first half's numbers were one run's,
   and the check had asked a three-worker run to repeat, which it never
   could. The worst part: on 26 Dec I had taken two runs that agreed to the
   number as proof that they repeat. Both said "192 seconds". They were one
   run, read twice. The check is now the one-worker comparison, the file
   says its totals are one run's, and CLAUDE.md has the rule.

9. **A rule broke once in about 3,000 agencies, and I could not make it
   break again.** In one of the three-worker runs, one caregiver was told
   "your attendance is marked" twice within a minute (rule I8, seed 1273).
   48 more runs of that seed and four more of all 300 agencies did not show
   it. So I do not know how her "arrived" came to be answered twice there.
   What reading the code did show is a plain way to the same two messages:
   the three lines said back to "coming", "arrived" and "arrived, long
   before the shift" were not on the say-once list, so anyone who wrote one
   of them twice in a minute got the same line twice. That has a test, seen
   failing, and the three are now said once a minute (spec 002, section 6).
   Be clear about what this is: a fix for what I could see, next to a break
   whose cause I did not find. With one worker no number moved (206,719
   events, the same before and after).

10. **The web tests failed twice on a clean copy before they passed.** Check
    323 runs the web tests on a copy of what is committed, plus this week's
    files, because CI reads the backend's steps and fails on one with no
    words. The first copy left out the `migrations` folder, which those
    tests read. The second had the committed `cases.test.ts`, which does not
    know the care case's two actions. With four files from `web/src/lib`
    copied in, all 308 pass (run again on 26 Dec at the end of the work). So
    the commit must carry those four, and of
    `timeline.ts` only my lines: the working tree also holds three lines of
    the other session's.

11. **The last whole run failed one test, and it was a week 4 test.** 2,765
    passed and one did not: the sixth sandbox from one address should be
    refused, and it was let in. The code was right. The test gave the limit
    a window of 0.4 real seconds, so the five sandboxes before the sixth had
    to be made in less than that. Alone they take 0.2 seconds. In a full run
    of 28 minutes they once took longer, the first one had left the window,
    and the sixth was allowed. Since week 4 a new sandbox has gained cases,
    enquiries, applicants, reports and weekly timers, so the five take longer
    every week: the test's margin was being spent by code that never touched
    it. The fix is in the test. It now moves the limit's clock itself, a
    ten-minute window with a step to 599 seconds (still refused) and to 601
    (allowed), so nothing in it depends on how fast the machine is. The
    lesson is the one the timers already taught: a test that needs real time
    to pass slowly enough, or quickly enough, will fail on the day the
    machine disagrees. The run after the fix: all 2,766 pass.

## 7. Honest weaknesses

- **No model has read anything.** Every sentence in this half that begins
  "with a key" was built against scripted stand-ins. The instructions for
  the model that reads and the model that words have never been shown to a
  model. The first live call is yours to make (check 326), and the first
  call on the front desk found two things no test had.
- **With the lists alone, three fine reports in four reach you as cases**
  (18 of 24) when the answers are typed as sentences. Nothing is lost and no
  family is told anything, and nobody keeps reading a list like that.
- **Two complaints in eleven are answered from the roster** (f17, f32). That
  is the worst mistake this half can make, and it is still there. Fixing it
  with those two sentences would be tuning on the set. It needs a rule from
  somewhere else, or the model, scored.
- **The sets are small and have one key.** 48 and 36 messages, written by
  writers who were told the three questions, marked by nobody else. "24 of
  24" allows a miss rate near one in eight.
- **The times in a note are what the caregiver wrote.** "Checked in at 8:30
  pm" is when she sent "arrived". Nothing checks that she was there.
- **A note without "told us" may read as news.** The fixed note says the
  visit "went as usual" only when the caregiver answered yes, yes, no. A
  family that got that line on Monday and not on Tuesday may wonder what
  happened on Tuesday. Nothing did, perhaps: she did not answer.
- **A held note waits for a person.** While a care case of the visit is open
  its note is held. If you never close the case, the note never goes (181
  of 621 held notes were still held when the simulated two days ended).
  That is the design, and it leans on the owner.
- **Several numbers are guesses.** Eleven in the morning for the weekly
  question, 48 hours for it to stay open, 30 minutes before a note, twelve
  words for a plain answer, four for a thank-you. None was measured.
- **A sandbox's week never comes.** A visitor sees the weekly question only
  through the demo call. And there is no screen for any of this.
- **The demo call can stop at a week it has already asked.** It takes a
  client's earliest waiting timer. If that timer belongs to a week the demo
  asked early, the call finds the week dealt with and refuses, where it
  could take the later timer or go on to the next family. A family is only
  looked at again a week after it was asked, so this needs that old timer
  to be still waiting a week later. It cannot happen in a sandbox, which
  lives five of its own days. Found while writing a test for a break, and
  left as it is.
- **A note is worded only for a family somebody has typed as.** That keeps
  the simulator free of model calls. It also means the first note a real
  family gets is always the fixed one.
- **Three-worker runs do not repeat,** so `coordinator.md`, `front-desk.md`
  and `recruiter.md` are each one run. Their "no rule broke" lines are worth
  more than their totals.
- **The rule that broke once is not explained** (section 6, item 9).
- **A stopped app has not been tried with note timers.** The known problem
  with a sandbox's clock running while the app is down (CLAUDE.md) now has
  two more kinds of timer in it.
- **The list of words about how someone is has been scored on nothing** but
  its own tests. A draft that says "she seemed bright today" passes it.

## 8. Interview questions

1. A message can arrive, a timer can fire and an owner can press a button at
   the same moment, about the same visit. How do you make sure a family gets
   one note and not two? (A unique row, not a check. Section 5.4.)
2. Your owner's action needs locks A then B. A job elsewhere takes B then A.
   What do you do? (One order everywhere. If an action cannot keep to it,
   let it queue a job that starts with nothing held. Section 5.3.)
3. "We do not ask the family while a case is open." How can that be false a
   millisecond after you checked it, and how do you make it stay true?
   (Section 5.6.)
4. You have a keyword reader and a model. How do you decide whether to turn
   the model on? What do you compare, on what data, and who wrote the data?
   (Sections 5.9, 5.10, 5.15.)
5. Your keyword reader sent every problem to a person: 24 of 24. Is it good?
   (It also sent 18 of 24 fine answers. And 24 tries with no miss still
   allows a miss rate near 12%. Section 2.)
6. Why score what the product does and not what the model says? Give a case
   where the two differ in each direction. (Section 5.9.)
7. A model and a rule disagree about a message. Who wins, and why does the
   answer depend on which mistake is worse? (Section 5.11.)
8. What is the one kind of message your system deliberately shows to nobody,
   and what did you do to keep that rule from growing? (Section 5.8.)
9. You send a model a brief to reword. How do you keep a client's name out
   of the request and still send a message with the name in it? What breaks
   when two names overlap? (Section 5.13.)
10. A weekly job schedules the next weekly job. What goes wrong if it counts
    seven days from "now"? (Section 5.5.)
11. You wrote a check that searches the source for any sentence from the
    test set. It found one. What do you do, and what would have been the
    wrong fix? (Section 6, item 6.)
12. Your measure said 3 of 4 on one seed. How do you decide whether the
    product is wrong or the measure is? (Section 6, item 1.)
13. You ran the same simulation twice and the totals differ by a few. What
    do you check before calling it a bug? (Whether anything in a run
    depends on who goes first, whether one worker repeats, whether any rule
    broke in either. And whether your two "same" runs were two runs at all.
    Section 6, item 8.)
14. A rule broke once in 3,000 runs and you cannot make it break again. What
    do you write down, and what do you fix? (Section 6, item 9.)
15. All your tests pass. How do you know one of them would fail if the code
    were wrong? What did 173 small wrong changes show about tests with one
    of everything in them? (Section 6, item 7.)

## 9. Try it yourself

1. Open `care_notes.note_move` and move rule 4 (hold) below rule 6 (send
   with "told us"). Run `tests/test_visit_notes.py`. Which tests fail? Now
   find the one test that would still pass and say why.
2. In `care_weekly.is_acknowledgement`, change four words to eight. Run
   `tests/test_care_sets.py`. The family table gets better on one line. Look
   for what else changed in the results file, then put it back. (You have
   just been tempted to tune a rule on a set. Notice what it felt like.)
3. Write three report answers of your own with a problem in them, each
   under twelve words and with no word you think a list would have. Run
   them through `care_scoring.report_turn` in a Python shell. Do any come
   back as a plain yes? That is the miss the 24 do not contain.
4. In a sandbox, play the caregiver: end a visit and answer "Haan", "Haan",
   "Nahi". Then write as the family before and after. Read `/api/reports`
   and find the note. Do it again answering the second question with "Nahi,
   dawai nahi di", and watch the note be held.
5. Call `POST /api/demo/weekly-question` and answer "theek hai", then on a
   fresh sandbox answer "thank you". Explain from `family_move` why the
   second one is not a thank-you.
6. Read `care_scoring.may_read`. Make up numbers for a model that should be
   refused for each of the four reasons, and one that should pass. Check
   them against the tests of check 308.
7. In `drafts`, find the seventh rule. Write a draft in English that a
   careless person would call fine and that the rule refuses. Then one it
   wrongly lets through. (If you find one, that is a real finding: tell me.)
8. In `care_weekly.start`, take the `ORDER BY` out of the query and run
   `tests/test_weekly_question.py`. One test fails. Read why it puts its
   three families on file last phone first, then find the test in
   `tests/test_check_in.py` that did the same job for the shift monitor on
   24 Dec, and say why that one has to move rows and this one does not.

## 10. What comes next

- **The recording day, yours (check 326).** With the key in `.env` and
  nothing else using the day's allowance:
  `uv run python scripts/compare_care_readers.py --record --one` makes one
  call to each model. Read what comes back before going on. Then
  `--record` records what is missing: at most 84 readings and 12 notes. The
  results file gains the model's column and says whether it may read.
  `KINSHIFT_LLM_CARE_MODEL` is filled in only if it says yes.
- **Two decisions about the lists, yours.** Whether they grow, and from what
  published source, now has a number behind it (18 of 24). And f17 and f32,
  the two complaints answered from the roster, need a rule that is not their
  own sentences.
- **Commit, push, deploy,** when you say. Week 8 is two migrations (0011 and
  0012) that only add. The commit needs four files under `web/src/lib/`
  (`timeline.ts`, `timeline.test.ts`, `cases.ts`, `cases.test.ts`) with only
  this session's lines of `timeline.ts`: the other session has three lines
  of its own in that file.
- **Screens.** A care view (reports, notes, weekly answers) and the
  recruiter's are the other session's, agreed with you first.
- **Still waiting from earlier weeks:** the marking sheet (check 208), the
  recruiter's recording day (check 209), the front desk's (checks 148 and
  149), the browser checks with a live model (130 and 131), and the key
  lines on the live machine.
