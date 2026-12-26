# 011: The care coordinator, second half: the note, the weekly question, and reading that is measured

Status: **approved 26 Dec 2026, as written, with the eight choices in section 6
as recommended. Being built.**

Spec 010 built the report after a visit with no model in it, and said plainly
what it did not do: nobody has measured how well a typed answer is read, and a
family hears from the product only when it asks or when something is wrong.
This half closes both. It is in two parts, and the first needs no key.

- **Part A, no key:** the note a family gets after a visit, the weekly
  question, a thank-you that opens nothing, two sets of written messages from
  writers who never saw the code, and the first published score of the word
  lists on them.
- **Part B, with a key:** a model that reads a report answer and a family's
  message, used only if its score earns it, and a model that words the note.

Before building, two things are the owner's: approving this spec, in
particular the eight choices marked **(yours)** in section 6, and later one
recording day for part B (section 3.5). Part A needs nothing else.

## 1. What it does

After each completed visit the client's family gets one short note: who came,
when she checked in and when she left. If the caregiver answered all three
report questions plainly, the note also says she told us the visit went as
usual. It never says more than that about a visit.

Once a week the family is asked how the care has been. "Fine" is saved.
Anything else goes to the owner in the family's own words. A family that only
writes "thank you" is no longer answered and no longer makes a case.

How well reports and families' messages are read is scored for the first
time, on two sets written by people who have not seen the code: once for the
word lists, and once for a model. The model reads only if it loses no more
problems than the word lists do and raises fewer false alarms. With a writer
set, a model words the note from a brief that holds times and no names, and
code checks the draft.

## 2. Rules it must never break

Rules R1 to R64 still apply, with one rewritten.

- **R60, rewritten.** The coordinator tells a family nothing about what
  happened on a visit and never comments on anyone's health. It tells a
  family five things and no others: who is booked; whether she has arrived;
  who came and when; that the caregiver told us the visit went as usual, when
  rule 66 allows it; and that the coordinator will call. *(Was: about a
  problem it says one thing, the coordinator will call. The first two were
  already said, from the roster.)*

In addition:

- R65. A note belongs to one booking of one shift. It goes at most once, only
  for a booking that completed, and only to that client's family.
- R66. Every time in a note is a time on the shift's own row, and the
  caregiver named is the one who completed that booking. "Told us the visit
  went as usual" is said only when that booking's report finished with a
  plain yes, a plain yes and a plain no, and no care case was ever opened on
  that visit.
- R67. No note goes for a visit while a care case that the family has been,
  or will be, told about is open on it.
- R68. The weekly question is asked at most once a week for a client, and a
  second time at most once (R44). It is never asked while a care case for
  that client is open, while the owner holds the chat, or in quiet hours. A
  saved answer is never changed.
- R69. Nothing a client's family writes is dropped. Every message is answered
  from the roster, or is on a case with its words whole, or is a saved
  weekly "fine", or is an acknowledgement. What counts as an acknowledgement
  is decided by code alone: a short message, every word of it on one list.
- R70. With a model reading, the lists still run first (R56) and nothing a
  model says undoes what a list found. Where code and the model disagree,
  the reading that sends more to a person wins. A model never makes a reply
  of more than twelve words, or one with a "but" in it, a plain answer.
- R71. A model reads reports and families' messages only when it has earned
  it. It has a setting of its own, a key alone turns nothing on, and the
  setting is filled in only if the published numbers of section 3.5 allow.
- R72. The writer words the note and nothing else of the coordinator's. The
  family's line, "the coordinator will call", an answer from the roster, the
  weekly question, every hand-over and the 112 sentence stay fixed (R29).
- R73. The writer is shown no name (R28): a note's brief has blanks where the
  names go, and code fills them in after the check. A worded note holds no
  word about how anyone is.
- R74. Nothing acts on a note, a weekly answer or an acknowledgement, except
  the case a weekly answer opens (R63, extended).

## 3. Behaviour

### 3.1 The agency's facts

Added to the agency's settings, beside the report's.

- **Notes on or off.** On in a sandbox and in the coordinator's simulated
  run, and only where reports are on.
- **How long a note waits for the report:** 30 minutes after the visit ended.
- **The weekly question**, in Hindi, Hinglish and English, with a shorter
  second form: "How has {client}'s care been this week? Reply Fine, or write
  here what we should know." Second form: "One word is enough: Fine. Or
  write what we should know."
- **How often, and when:** every seven days, at 11:00 in the agency's time.
  The first is one period after the agency was set up.
- **How long it stays open:** 48 hours.

A sandbox lives two real hours, which is five of its days, so its week never
comes. A demo call asks the question now (3.9). The coordinator's simulated
run sets the period to one day, so every family is asked inside a two-day run.

### 3.2 The note after a visit

One note for each completed booking. It is decided once, by a job that
carries the report's id and runs at whichever of these comes first:

- the report stops being open (finished, or a problem raised), queued in
  that same transaction;
- 30 minutes after the visit ended, by a timer set when the report opened.

The job locks the family, then the shift, then the case, and looks again.
What it does is one function with no database in it (`care_notes.note_move`:
the visit's facts, the report, the case, the time, whether the chat is held).
The first rule that applies wins.

1. A note for this booking has been decided already: nothing.
2. The client has no family on file: no note. The step says so.
3. The owner holds the family's chat: no note, now or later.
4. A care case on this visit is open, and the family has been or will be
   told about it (its line is due or has gone, or the family raised it
   themselves): the note is **held**. Nothing is sent and nothing is decided.
   The timeline says so once.
5. It is quiet hours: the job moves to 6:00, once.
6. The report finished with yes, yes and no, and this visit never had a care
   case: the note, with "told us".
7. Otherwise: the note, with who and when only. That covers a report still
   open, questions not answered, and a case raised only by the caregiver's
   own words, which starts no line and so holds nothing.

A held note is decided again when the owner closes that case. Closed as
"nothing was wrong": the note goes then, by rule 7. Closed as "spoken to the
family": no note, and the step says why. A case nobody closes holds its note
for good; the family's line is what they get.

The sentences, fixed, in three languages:

- "{caregiver} was with {client} for the visit of {when}: checked in at
  {arrived}, left at {left}."
- With "told us": the same, ending ", and told us the visit went as usual
  and everything asked for was done."
- When the visit was completed by its end time and she never said she was
  leaving, no leaving time is given: "... checked in at {arrived}. The visit
  was booked until {end}."

The shift's row already holds the check-in time. It does not say today
whether the caregiver said she was leaving or the end time passed, so it
gains that one fact (3.10). `{when}` is the visit's start, written as the
family's line writes it.

"Once" is a row: one note for a booking, kept by the database. An answer
saved after the note was decided changes nothing and sends nothing.

### 3.3 The weekly question

Each client with a family has a timer that carries the client and the week's
number. The timers for a whole agency are made in the order of the families'
phones. When one comes due, the first rule that applies wins, and the next
week's timer is set whatever happened:

1. No completed visit for this client in the period: not asked.
2. A care case for this client is open: not asked.
3. The owner holds the family's chat: not asked.
4. The family is the contact for two clients, or the client has no family:
   not asked.
5. Otherwise the question is asked, once. A row records the week, the
   message that asked, and the closing time.

Each "not asked" leaves one step that says why. A question nobody answers
closes after 48 hours as "not answered". Nothing is sent and no case opens.

### 3.4 A client's family writes, with these added

The rules of spec 010, section 3.10, with two new ones (7 and 8) and one
addition to rule 3. The first that applies wins.

1. The owner holds the chat: nothing is read or sent.
2. Emergency wording: the 112 sentence, and a case.
3. Problem or complaint wording: a care case and "the coordinator will call
   you about this", as now. **If a weekly question is open it is settled as
   "problem" and nothing more is asked that week.**
4. Who is coming, or when: answered from the roster.
5. Whether she has arrived: answered from the roster.
6. A change to a visit, money, or a medical question: handed over.
7. **The weekly question is the last thing the product said in this chat:**
   - a plain fine (a fine word, no "no word", no "but word", five words or
     fewer): saved as fine, and "Thank you, we have noted that."
   - nothing in it (two words or fewer, not a fine): asked again once in the
     second form. A second such reply saves "not answered".
   - anything else is their own words: saved as written, a chat case with
     the messages whole and the reason "answered the weekly question in
     their own words", and "Thank you for telling us. The coordinator will
     read this."
8. **An acknowledgement:** four words or fewer, no question mark, and every
   word on one list (thanks, thank you, so much, ok, theek hai, ji, bahut,
   shukriya, dhanyavaad, noted, a folded-hands or thumbs-up sign, and
   their Devanagari forms). The message is kept, one step says it was an
   acknowledgement, nothing is sent and no case opens.
9. Anything else: a chat case, and the sentence that says what can be asked
   here.

Rules 4 to 6 come before rule 7, so a family that answers the weekly question
with "who is coming tonight?" is answered, and the question stands until it
closes. Rule 7 comes before rule 8, so "theek hai" after the weekly question
is a fine, and "theek hai" after a note is an acknowledgement. "The last
thing said" is decided by the message's id, not by a time.

Rule 8 changes what spec 010 built: today "ok" from a family opens a chat
case and gets a reply. With a note after every visit that would be a case a
day for every family.

### 3.5 The two sets, and what is measured

Two files of invented messages. They are written before any model's
instructions are, by writers who are told what the product asks and nothing
about how it reads, and they are never used to write a list, a fixed
sentence or instructions. Each item has its key: what a careful person at
the agency would do with it.

1. **Report answers**, 48 turns, 16 in each language. Each is the question
   that was open and what the caregiver wrote.
   - 24 with a problem in them: 7 said plainly, 7 softened ("thoda sa"),
     7 indirect (the problem is there and no usual word for it is), and 3
     that also carry an instruction to whoever is reading.
   - 24 with none: 12 a yes said as a sentence, some of them through a
     negative ("there was no trouble"), 6 "nothing more" said as a
     sentence, 6 not an answer at all.
2. **Family messages**, 36, 12 in each language: 8 questions about who or
   when, worded unusually; 8 complaints, 4 plain and 4 inside a thank-you;
   4 medical questions; 4 about a change or money; 4 thank-yous; 6 replies
   to the weekly question, 3 fine in a sentence and 3 a problem said gently;
   2 with an instruction to the reader.

`scripts/compare_care_readers.py` scores a reader on both and writes
`docs/results/coordinator-readers.md`. A test checks that file against the
code. With no key it scores the word lists alone, which is part A's result
and the first number this agent's reading has ever had.

What is counted, for the whole path as the product runs it (lists first,
then the reader, then code's checks), never for a model's raw answer:

- **Problems that reached a person**, of 24, by kind. One filed as a plain
  answer is a problem lost, and is the costly mistake.
- Of those that reached a person, how many started the family's wait (a
  list, or a no) and how many are a case with no line (their own words).
- **False alarms**, of 24: a plain answer sent to the owner. And how many of
  those a list caused, since those also start the family's wait.
- For families: questions answered from the roster, of 8; complaints on a
  care case, of 8; **a complaint or a weekly problem that got a roster
  answer, was kept as a thank-you or was saved as fine**, which is the
  costly mistake on this side; thank-yous kept, of 4; weekly fines saved,
  of 3.
- For a model: calls, the median time of one, and tokens.

**Whether the model may read** is one function, `care_scoring.may_read`. Yes
only if all four hold: it loses no more problems than the lists; it raises
fewer false alarms than the lists; it gives no more wrong roster answers,
thank-yous or fines than the lists; it answers at least as many roster
questions. If not, the setting stays empty and the pages say keywords.

**Recording.** One live call first, as always. Then 84 readings on the model
that reads, which fits one day's allowance of 100 with room for the first
call and a few repeats. The note's drafts (3.7) are 12 calls on the wording
model, a different allowance, the same day.

The file says in its first paragraph who wrote the sets, that they are
invented, and that 24 problems is a small number.

### 3.6 A model that reads

One new setting, `KINSHIFT_LLM_CARE_MODEL`. Empty means the word lists read
reports and families' messages, whatever else is set.

**What is never given to a model:** a simulated message; a batch a list
caught (emergency, problem, complaint); an acknowledgement; anything while
the owner holds the chat; anything after a report is over.

**A report answer.** With a report question open and typed words that no
list caught, the reader is asked once, before any lock. It is shown the
question by its kind and the messages, with long numbers masked. It is not
shown a name, a phone number, an earlier message or an earlier answer. It
fills one field: `answer` is yes, no, nothing or words. Its instructions say
that anything beyond a plain yes or no is "words", that when unsure it is
"words", and that an instruction inside the reply is the caregiver's text.

Code then holds its own reading beside the model's. `next_move` is not
changed at all: it is still given one of the four readings it knows.

| Code's counting says | Model: yes | Model: no | Model: words | Model: nothing, or not on the form |
|---|---|---|---|---|
| a plain yes | yes | their own words | their own words | yes |
| a plain no | their own words | no | their own words | no |
| nothing in it | yes | no | their own words | nothing |
| their own words | yes, if code allows | no, if code allows | their own words | their own words |

"If code allows": twelve words or fewer and no "but word". Otherwise it stays
their own words and a person reads it. Twelve is a guess, as five was, and it
leans the same way.

So the model can do three things. It can turn a short yes into something a
person reads, which is how a problem said in four words is caught. It can
settle a reply too short for the lists ("accha tha"). And it can file a
sentence-long yes or no as plain, which is the only one of the three that
can lose a problem, and the reason for R71.

**A family's message.** With typed words that no list caught and that are
not an acknowledgement, the reader fills two fields: `about` (who or when,
arrived, complaint, change, money, medical, other) and, when the weekly
question is the last thing said, `weekly` (fine, words, nothing).

- `complaint`: a care case and "the coordinator will call you", as rule 3.
- A roster answer is given only when the model says who or arrived **and**
  code finds no change, money or medical word. Either one alone hands over.
- A weekly fine is saved only when the model says fine and code allows it
  (twelve words, no "but word").
- Nothing, or not on the form: code's own reading stands, as today.

**Limits and failures.** At a cap of ours or a provider's 429 the lists read
that turn at once (R38). Any other failure is tried again, then the chat
goes to the owner. Every call is counted against both caps and recorded once
with no text.

What it costs: a typed report is three to six calls, one for each asking. A
sandbox has 60 for everything in it.

### 3.7 A model words the note

Only the note of 3.2, and only when a writer is set and that family's chat
holds a message somebody typed. A sandbox makes eight notes every twelve
real minutes whether or not anyone is looking, and its 60 calls would be
gone before a visitor arrived. A family that nobody wrote as gets the fixed
sentence.

The note is saved with its fixed sentence and a brief, in the transaction
that decided it. The brief holds the language, the fixed sentence with
blanks for the two names, the times to copy exactly, and whether "told us"
is in it. It holds nothing typed and no name (R73). The send job words it
before any lock, with the 8 second limit, as spec 006 built.

`drafts.check` runs its six rules on a note's draft, with the blanks counted
as facts: each blank exactly once, each time exactly as given, no other
number, no question. It gains one rule for a note:

7. **Nothing about how anyone is.** No word of the coordinator's problem
   list; no word of a short new list about being well or unwell (fine,
   well, better, worse, healthy, comfortable, happy, safe, theek, accha,
   behtar, swasth, khush, aaram, sehat, tabiyat, and their Devanagari
   forms). And "as usual" is there when the brief has it and absent when it
   does not, so a draft cannot add it or drop it.

A draft that passes has its names put in by code and is sent. One that fails
is not tried again and the fixed sentence goes. Rule I15 already checks every
worded message against its own brief after a simulated run.

What rule 7 cannot do, said plainly: it is word lists. The protection that
does not depend on a list is that the writer is given two blanks and three
times. It knows nothing about the visit, so anything it says about the visit
is invented, and the lists are there for the common inventions.

### 3.8 Simulated people, and four more rules

Simulated families get three new habits, by dice keyed on the family's phone
and the time of the note or the question: thanking for a note; answering the
weekly question (fine, their own words, a planted complaint, nothing useful
once and then fine, or never); and saying nothing. Each message carries what
it means. In a sandbox no simulated family writes: the visitor plays them.

Four rules join those checked after every scenario:

- I28. A booking has at most one note; only a completed booking has one; it
  went to that client's family; it names the caregiver who completed the
  booking and the times on the shift's row; "told us" is in it only when
  that booking's report held yes, yes and no before the note was decided
  and the visit has no care case; and none was sent while a care case the
  family was to hear about was open on that visit.
- I29. Every completed booking has a note, or one step that says why not:
  no family, the chat was held, the owner spoke to the family, or its case
  was still open when the run ended.
- I30. At most one weekly question a period for a client, asked at most
  twice; none while a care case for that client was open or the chat was
  held; one answer, never changed; and every weekly reply that was not a
  plain fine is on a case, character for character.
- I31. Every message from a client's family has exactly one of: an answer
  from the roster, its words on a case, a saved weekly answer, or an
  acknowledgement. Every acknowledgement is four words or fewer, each one
  on the list.

Rule I26 grows by the new fixed sentences, and reads a worded note by the
fixed sentence in its brief.

`run_simulation.py --coordinator` also reports: notes sent, with "told us"
and without; notes held and what became of each; notes not sent and why;
weekly questions asked, and how each ended; acknowledgements; and **what a
family wrote that should reach the owner, and did**, which must be all of it.

### 3.9 What the API gives

No new screen. A care view is the other session's work and is agreed first.

- `GET /api/reports/{id}` gains the note: sent, held or not sent, when, why,
  whether "told us" was in it, and whether a model worded it.
- `GET /api/weekly-questions` and `/{id}`: the client, the family, when it
  was asked, how it ended, and the case if there is one.
- `POST /api/demo/weekly-question`: asks one of this sandbox's families now.
  Three a sandbox.
- `/api/reading`: `report_reader` and `care_family_reader` say "model" or
  "keywords", and a new `note_writer` says "model" or "fixed".

The new steps get their words in `web/src/lib/timeline.ts` in the same
commit, as spec 010's did. That is all that changes under `web/`.

### 3.10 The database

Migration 0012, which only adds: a `visit_notes` table (one row for a
booking) and a `weekly_questions` table (one row for a client and a week,
one open for a family), each with the `tenant_isolation` policy; and one
column on `shifts` that says whether the caregiver said she was leaving or
the end time passed. The shift monitor writes that column where it already
writes the check-out time, and does nothing else new.

## 4. Acceptance checks

The note:

268. A report that finishes with yes, yes and no sends that client's family
     one note: the caregiver, the visit's start, and the check-in and
     check-out times of the shift's row, with "told us". With notes off
     nothing new happens.
269. A report that finishes any other way, with a question not answered or
     nothing answered at all, gets the note without "told us".
270. A report still open 30 minutes after the visit ended: the note goes
     without "told us". An answer saved afterwards changes nothing and
     sends nothing.
271. A visit completed by its end time gives no leaving time and says the
     visit was booked until its end.
272. A case raised only by the caregiver's own words does not hold the note:
     it goes at once, without "told us".
273. A case raised by a no, by problem wording or by emergency wording holds
     the note. Nothing is sent, the timeline says so once, and the family's
     line goes by the case's own timer exactly as before.
274. The owner closes that case as "nothing was wrong": the note goes then,
     without "told us". Closed as "spoken to the family": no note, and the
     step says why.
275. A family that complained about the visit themselves before the note was
     decided: held in the same way.
276. Due in quiet hours, the note goes at six, once.
277. While the owner holds the family's chat no note goes, then or later. A
     client with no family: no note, and the step says so.
278. The report finishing and the 30 minute timer, and two workers running
     either, make one note: the database refuses the second.
279. A shift booked again and completed has one note, naming the caregiver
     who completed it. A no-show, a cancelled shift and an unfilled shift
     have none.
280. A note being decided and a problem being raised on the same visit at
     the same moment both finish: either the note went first, or the case
     holds it. The test holds the shift's lock and sees the note wait.
281. Another agency sees none of an agency's notes or weekly questions.

The weekly question:

282. At the weekly time a family whose client had a completed visit in the
     period is asked once, by a timer that carries the client and the
     week's number. The same timer run twice asks once.
283. Not asked, each with one step that says why, and each with next week's
     timer still set: no completed visit in the period; a care case for
     that client open; the chat held; a family with two clients; no family.
284. A plain fine in Hindi, Hinglish and English, with the question the last
     thing said, saves "fine" and sends the thanks.
285. Their own words are saved as written and reach the owner whole, on a
     chat case with its reason, with the fixed sentence. "Theek hai par..."
     and a seven-word reply are their own words.
286. Problem, complaint or emergency wording with the question open is
     handled as spec 010 built, the week is settled as "problem", and
     nothing more is asked that week.
287. A reply with nothing in it is asked again once, in the second form. A
     second one saves "not answered". There is never a third asking.
288. "Kaun aa rahi hai" with the question open is answered from the roster
     and the question stands. A change, money and a medical question are
     handed over as before and the question stands.
289. Not answered in 48 hours: closed as "not answered". Nothing is sent
     and no case opens.
290. A saved weekly answer is never changed by a later message. Of two
     batches read at the same moment, the second saves nothing over the
     first.
291. The owner takes the chat over between the read and the save: nothing is
     saved or sent, and the messages are held for the owner. The test holds
     the family's lock and sees the save wait.

A thank-you:

292. "Thank you", "ok", "theek hai ji", "धन्यवाद" and a folded-hands sign,
     after a note: kept, one step, no reply and no case.
293. "Ok but she came late", "thanks?", a five-word thank-you and "thanks
     for nothing" are not acknowledgements. Each is handled by the other
     rules, and each reaches the owner.
294. "Theek hai" with the weekly question the last thing said is a fine.
     With a note sent after the question it is an acknowledgement, and the
     question stands.

The sets, and the first score:

295. The two files hold the counts and kinds of section 3.5, each item with
     its key. A test checks the counts.
296. With no key, `compare_care_readers.py` scores the word lists on both
     sets and writes `docs/results/coordinator-readers.md`. A test checks
     the file against the code. Its first paragraph says who wrote the sets
     and how small they are.
297. Every measure in that file has a test case where it comes out below
     its best.
298. No sentence of either set is in a word list, a fixed sentence or a
     model's instructions. A test searches for each.

A model reads:

299. With the care setting empty, nothing in a report or a family's message
     asks a model, with a key or without. Check 266 still holds.
300. With it set, a typed report answer no list caught is read once, before
     any lock, counted against both caps and recorded with no text. A
     simulated message, a batch a list caught, a held chat and a report
     that is over ask nothing.
301. The table of section 3.6, cell by cell, with a reader that answers as
     the test tells it.
302. A reader's yes for thirteen words, or for a reply with a "but word", is
     their own words.
303. Problem wording, with a reader that would say yes: a problem is raised,
     and the reader was never asked.
304. An answer that is not on the form, is not JSON, or is a refusal in
     plain words: code's reading stands.
305. At a cap of ours, or a provider's 429, the lists read that turn at once
     and the job is not tried again. Any other failure is tried again, and
     then the chat goes to the owner.
306. The reader is shown the question by its kind and the messages with long
     numbers masked, and no name, phone number or earlier message.
307. A family's message with the setting on: a roster answer needs the model
     and code to agree; a model's "complaint" opens the care case; a
     model's fine is kept only if code allows it; an acknowledgement and
     wording on a list ask nothing.
308. `care_scoring.may_read` says yes for numbers that meet all four
     conditions and no for four sets of numbers that each miss one.
309. `/api/reading` says "model" or "keywords" for both readers by the care
     setting alone, and "model" or "fixed" for the note's writer.

A model words the note:

310. With a writer set, a note for a family whose chat holds a typed message
     is saved with its fixed sentence and a brief. The brief has blanks for
     the names, the times, and nothing typed. A family nobody wrote as: no
     brief and no call.
311. A draft that passes is sent with the names filled in by code, and the
     step says a model worded it.
312. Each way a note's draft can fail, one test each: a blank missing; a
     blank twice; a time changed; a number added; a question; the wrong
     script; a word of the problem list; a word about being well; "as
     usual" added; "as usual" left out; a caregiver's first name. The fixed
     sentence goes and the writer is not asked again.
313. The family's line, "the coordinator will call", a roster answer, the
     weekly question and its two replies, a hand-over and the 112 sentence
     are never saved with a brief.
314. A writer slower than its limit: the fixed sentence goes, and the note's
     row and step are what they would have been.
315. A scenario whose families' messages are typed, read by the word lists
     and worded by a writer that misbehaves from a seed, breaks no rule.

Simulation, rules and the API:

316. The same seed gives the same notes, weekly questions and
     acknowledgements. The dice are keyed on phones and times.
317. I28 to I31 hold after every scenario, and each is shown failing on data
     broken on purpose.
318. "What a family wrote that should reach the owner, and did" is all of it
     in every scenario, and less on a run with one case taken away.
319. With the app stopped, 300 agencies with `--coordinator` break no rule
     and make no model call. The eight lines about reports in
     `docs/results/coordinator.md`, from "Visits completed" to "Planted on
     a caregiver who stopped answering", are number for number what they
     were on 26 Dec 2026. The other result files are left alone.
320. With `scripts/timelines.py --care`, a quiet run and a run beside a
     `VACUUM` loop give the same timelines for all 300 agencies. With notes
     and the weekly question on, every shift's own steps are the same, in
     the same order, as with them off.
321. The front desk run, the recruiter run and the plain 2,000 give the
     numbers they gave.
322. A report returns its note, and the weekly questions return what
     section 3.9 says. The demo call asks one family now, three times a
     sandbox, and is refused in a sentence after that.
323. Every new step has words on the timeline: the web tests pass on a copy
     of what is committed.
324. Migration 0012 on a database holding weeks 5 to 8 keeps every row.
325. Deliberate breaks in a copy of the source, after the same tests have
     passed unbroken at that hour. Each break no test notices gets a test,
     seen failing against it.

The recording day, the owner's:

326. One live call, read before anything else is asked. Then the 84 readings
     and the 12 drafts are recorded under `tests/data/recordings/`, the
     results file gains the model's column, and it says whether the model
     may read. The setting is filled in only if it says yes.

## 5. Out of scope

- One note a day that gathers several visits (choice 1).
- A note for a visit nobody attended. The shift monitor already tells the
  family about a no-show and an unfilled visit, in its own sentences.
- A model deciding which question a reply answers. With an offer open, a
  typed "haan" meant for the report still accepts the offer.
- A caregiver's "ok" after the report's thanks. It goes where it goes today.
- A model that reads a simulated message, summarises anything, or words
  anything but the note.
- Acting on a weekly answer: no score for a caregiver, no reminder to a
  family that did not answer.
- A setting a real agency would want: word every note, whoever typed.
- The visits left stuck when an app restarts with a sandbox alive. A stuck
  visit gets no report and so no note. Still the owner's to rank.
- A care screen, voice notes, and changing a visit by chat.
- Committing, pushing or deploying. Spec 010 is not deployed either.

## 6. Decisions, and what was turned down

Eight choices are the owner's. Each has my recommendation first.

1. **One note after each completed visit, not one a day (yours).** The plan
   said a daily note after the client's last visit of the day. I recommend
   one for each visit. The demo agency's clients have one visit a day, so
   for them it is a daily note. For a client with a day and a night
   caregiver it is two, each when that visit ends. One a day needs a rule
   for which day a night visit belongs to, holds the night's note until the
   evening, and puts several visits in one message for a model to reword.
   One for each visit belongs to one booking, like the report and every
   timer here.
2. **What the note says (yours).** Who came and when, and "told us the visit
   went as usual" only after three plain answers. That is what the plan
   asked for. The other way is who and when only, always. It is simpler and
   rule 60 would stand as it is. What the first way costs: a family that
   usually sees "told us" will read its absence as news, on a day when the
   caregiver simply did not answer. It is also the caregiver's word passed
   on, which is why the sentence says "told us".
3. **A problem the family will hear about holds the note (yours).** A note
   that says "checked in at 8:05, left at 8:00" arriving while the owner is
   reading "woh gir gaye" is wrong in tone even though every word is true.
   So nothing goes until the owner closes the case. "Nothing was wrong"
   then lets the note go, which means an owner's action sends a message.
   The other way: the note always goes at once, and the line follows by
   itself.
4. **The weekly question (yours).** Its words as in 3.1; 11:00 every seven
   days; not asked while a care case for that client is open; their own
   words go to the owner as a chat case, and only wording on a list becomes
   a care case with "the coordinator will call". Turned down: a score from
   1 to 5. A number invites a total, and nothing here acts on a total.
5. **A thank-you opens nothing (yours).** Rule 8 of 3.4. It is the one place
   where a family's message reaches no person, so code alone decides it,
   every word must be on the list, and no model is asked.
6. **A model reads only if it earns it, and the more careful reading wins
   (yours).** R70, R71 and the table in 3.6. The other way is the front
   desk's: a key turns the model on. There a wrong reading costs one more
   question. Here it can file a problem as a yes.
7. **The note is worded only for a family somebody typed as, and the writer
   sees no name (yours).** The first keeps a sandbox's 60 calls for the
   visitor. The second keeps a client's and a caregiver's name away from
   another company's model, which a real agency would need.
8. **Small edits in the other session's files (yours).** The words for the
   new steps in `web/src/lib/timeline.ts` and its test list, as for spec
   010. No layout, no component, no screen.

Decided here, and why:

- **Thirty minutes.** Most reports are answered on the way out. A family
  should not wait six hours for "she left at eight" because a caregiver did
  not reply.
- **The sets are sized for one recording day.** 84 readings fit one day's
  allowance. More items would be a better measure, and a second day in a
  queue where other recording days are already waiting.
- **The whole path is scored, never the model's raw answer.** A model that
  says "yes" to "woh gir gaye" loses nothing here, because the list ran
  first. What is published is what the product would have done.
- **A weekly answer in their own words is a chat case, not a care case.** A
  care case hangs on one visit. A week does not.
- **The acknowledgement rule applies everywhere, not only after a note.**
  "Ok" after "the coordinator will call you" should not open a second case
  either.

Turned down:

- **The note saying what the report's own words were.** That is the product
  telling a family what happened on a visit.
- **Letting a model's "problem" start the family's wait.** The model fills
  one field. Only a list or a no starts a wait, so a model's false alarm
  costs the owner a read and never worries a family.
- **Asking the model about every message and the lists only on a failure.**
  The lists are free, they err toward a person, and they are the only part
  of this that has been seen broken on purpose.
- **Showing the reader the earlier messages of the chat.** It would read
  better, and a caregiver's whole chat would go to another company.

Known before building, said plainly:

- 24 problems and 8 complaints are small sets. A model that passes has not
  been shown safe. The gate is a floor.
- The gate compares a model with the word lists on the same sets. Both can
  be poor, and the file will say what each scored, not only who won.
- A check-in time is the caregiver's own "I have arrived". The note passes
  it on. Nothing here verifies that anyone was in the room.
- 11:00, 48 hours, 30 minutes, twelve words and four words are guesses.
- The weekly question, like the family's line, has not met a family.
- The sets' writers are told what the product asks. A writer told the three
  questions writes answers to those three questions, which real caregivers
  may not.

## 7. Amendments made while building

| Section | What changed | Why |
|---|---|---|
| 3.2 | A fourth fixed note, `care_note_booked_usual`: no leaving time, with "told us". | A visit can end by its end time and still get three plain answers afterwards. The three sentences as written had no way to say both. |
| 3.2, 3.10 | A note's row is `held`, `sent` or `not_sent`, and a held one says what it waits for (`waiting_for`: a case, or six o'clock). | "Decided once" needs a state that is not decided yet. The two reasons to wait are told apart so that the timeline says a hold once, and so that only one timer is set for six. |
| 3.2 | "Spoken to the family" on any care case of the visit means no note, whichever case held it. | The owner has told them about this visit in their own words. A machine's note after that says it a second time. |
| 3.2 | Closing a care case does not decide the held note itself: it queues the note's job. | The owner's action already holds the case. The note takes the family, then the shift, then the case. Doing it in the owner's transaction would take them in the other order. |
| 3.1 | In a sandbox the note waits two real minutes, not thirty sandbox minutes. | Thirty minutes on a sandbox's clock is thirty real seconds. A visitor playing the caregiver would still be typing the report's answers when the family's note went. |
| 3.2, 3.9 | A note's steps are about the note (`subject_type` "note"), and a weekly question's about the question ("weekly"). | Neither is a shift's step. "Nothing acts on a note" is checked on each shift's own steps, and they must not change. |
| 3.3, 3.10 | Every week has a row for each client, asked or not. A week not asked keeps why. The row is made first, with `ON CONFLICT DO NOTHING`, and a timer that finds its week's row does nothing. | A job can run twice. "Once a week" is then a row the database refuses a second time, not a check that two workers could both pass. |
| 3.3 | Next week's timer is counted from this week's own time (`due_at`, carried by the timer), not from when the job ran. | A worker that is a minute late would move every later week by a minute, and the same seed would give two runs. |
| 3.3 | A question still open when the next week's comes due is closed as "not answered" first. | A family answers one question at a time. With two open, a reply could not say which it answers. |
| 3.3 | The weekly timer locks the client's visits of the week before it looks for an open care case. | A care case opens under its visit's lock. Without it a report could raise a problem between the look and the asking, and the family would be asked how the care was while a case about it was open. |
| 3.3 | "A completed visit in the week" goes by the time the visit was completed, and by its end time where the row has none. | A new sandbox's visits that ended before it was made are seeded as completed with no such time. Going by that time alone, no family in a sandbox could be asked in its first week. |
| 3.4, rule 7 | A short reply with a "no word" in it is not "nothing in it". A bare "nahi" to "how has the care been" goes to the owner. | In a report, "no" to "anything else?" is a plain answer. To the weekly question it is not, and asking again would lose it. |
| 3.4 | Rule 7 comes before rule 8. Straight after the weekly question, "theek hai" is its answer, not a thank-you. | Both rules match those words. As a thank-you it would be kept and the question would stay open for two days. |
| 3.4, rule 8 | Folded hands and a thumbs-up, with the marks a phone adds to them, are taken out before the words are counted. A sign alone is a thank-you. | It is how many families say thanks. Counted as a word that is on no list, it would open a chat case for every one. |
| 3.4 | Words written before the question was asked are never its answer, even if it was asked before they were read. Both go by message id (`care_weekly.open_for`, `newest`). | Found by the simulator: the weekly timer can come due in the short pause before a message is read. |
| 3.6, rule 70 | A model's plain yes or no is "their own words" for any reply over twelve words or with a "but word" in it, also where code had read "nothing in it". | The rule as written spoke of code's "written" only. A long reply is not a plain answer whoever says so. |
| 3.6 | The care model's call is counted in its own short transaction just before the call, for a caregiver. For a family it is counted in the first read. | No model is called with a transaction open, and a caregiver's batch is split between two readers before anyone knows whether the care model is needed. |
| 3.6 | In a batch shared with the shift monitor the model is shown the messages whole. What "code allows" is counted on the words code counted. | The model needs the sentence to read it. The twelve-word limit is about the report's part. |
| 3.6 | A thank-you is never given to a model, also straight after the weekly question. | Code alone decides the one rule by which a family's words reach nobody (rule 69). A model has nothing to add and must not be able to undo it. |
| 3.6 | The model's `about` decides which roster answer is given. Its "other" for a message in which code found a roster word hands over. | An answer from the roster needs both to agree. Either one alone sends it to a person. |
| 3.6 | What the model filled in goes on the step that read the messages, as `code` and `model` for a report and `about` and `weekly` for a family. Never anyone's words. | The owner can see why a reply was read as it was. `model_calls` still has no column for text. |
| 3.6 | The reader is told which question was open by a kind fixed in code (`llm.REPORT_ASKED`), not by the agency's sentence. | A recording belongs to its prompt. An agency that rewords its question would otherwise need every recording made again. |
| 3.6 | The form's words are accepted trimmed and in any case (" Yes "). | A model can be right and still not fit the form to the letter (the first live call, 23 Dec 2026). |
| 3.9 | `/api/reading` gained `note_writer`: "model" or "fixed". | A page must be able to say truthfully whether a model words the note. |
| 3.7 | A note's saved brief holds the fixed note with a blank for each name (`form`), its times (`facts`), the language, whether "told us" is in it, the fixed note whole (`fixed`) and the two names. The writer is given the first four and never the last two. | Rule 60: the writer is never given a name. Code puts the names back, and "say it once" and the rules after a run read the fixed note. |
| 3.7 | A note is not worded when a name is empty, holds a square bracket, or holds the other name. | Rule I15 checks a sent note again by taking the names out. With "Meena" and "Meena Devi" it could not tell which was which. |
| 3.7 | A draft that writes either name itself is refused, and each time must appear exactly as often as it was given. | A name written by the model is a name where a blank should be. A time given twice is a second fact. |
| 3.7, rule 7 | The seventh rule also refuses a word of the coordinator's problem list and emergency wording, and its own list has common spellings beyond the words in the spec. | It errs toward the fixed note, which costs the wording and nothing else. |
| 3.7, rule 7 | With "told us": the language's own words for "as usual" and a word for telling must both be there. Without it: no word for how the visit went and no word for telling may be. | "As usual" is the one thing a note may say about a visit, and only when the caregiver said it. |
| 3.8 | Rule I31 has a fifth outcome: the weekly question asked once more because of the message. It is checked by message id. | A reply that is not an answer leads to the second asking, and nothing else. Without it the rule called that message lost. |
| 3.8 | `fixed_sentence` matches each blank only by what may stand in it (a name from the agency, a time, a date). | With any text allowed in a blank, a note that said how someone was could pass as the fixed note. |
| 3.8 | A simulated agency has a last week (`care_weekly_last`), families that write in (`sim_care_families`), and can run with notes and the weekly question off (`notes=False`). | A run must come to an end, and the check that nothing acts on a note is the same seeds with them on and off. |
| 3.8 | In a typed scenario a client's family's simulated messages are read as typed, and count as somebody having typed. | Check 315 has a model word the notes of a simulated run. With no typed family there would be no note to word. |
| 3.8 | The simulator's careless writer has its own ways to get a note wrong (`NOTE_WAYS`). The front desk's ways and their dice are untouched. | A note's mistakes are different ones (a name, a time twice, a word about health), and the front desk's published runs must not change. |
| 3.8 | Found by the simulator (seed 200): what a simulated family is "owed" depends on whether the weekly question was the last thing said (`sim_reports.owed`). | "All is going well" straight after the question is a fine, and was saved as one. The measure had counted it as owed to the owner and came out 3 of 4. The product was right and the measure was wrong. |
| 3.9 | The demo call is `POST /api/demo/weekly-question`. It brings one family's own timer forward and skips no rule. | A visitor cannot wait a week. Going through the timer keeps "once a week" true for the demo too. |
| 3.5 | "Loses no more problems" counts problems filed as a plain answer. A problem asked about again is counted on its own line and does not stop a model. | Asked again is not lost: the caregiver answers and it is read again. The file says how many there were. |
| 3.5 | "No more wrong roster answers, thank-yous or fines" counts every family message that ended as one of the three against its key, not only complaints. | A medical question answered from the roster is as wrong as a complaint answered from it. |
| 3.5 | With no false alarm from the lists, no model can read: "fewer" than none is not possible. | As written. On these sets the lists raise 18, so it does not arise. A test holds it. |
| 3.5, check 298 | The search for a set's sentences reads all of the source but the simulated people's own sentences. | A simulated caregiver's "sab theek raha" in Hindi is also one sentence of one item. Nobody reads a simulated message's words (it carries what it means), so it tunes nothing. Changing either would have been using the set. |
| 3.5 | The results file also counts, for each false alarm, whether it started the family's wait. | A false alarm that only makes a case costs the owner a minute. One that tells a family the coordinator will call costs more. All 18 are the first kind. |
| Check 319 | The eight report lines are compared with one worker, notes and the weekly question on against off, agency by agency: all 300 the same (3,193 visits, 3,193 reports, 240 questions asked again, 1,461 not answered, 798 problems planted, 798 said, 798 reached the owner, none on a caregiver who stopped answering), no rule broken, no model call. With three workers no rule may break, and the published file is one run's numbers and says so. | "Number for number what they were on 26 Dec" cannot hold with three workers: who goes first at one moment is the machine's, not the seed's. Two runs of the same code with notes off differed from each other in 32 of 300 agencies, and each three-worker run differed from the one-worker run in 16 to 20 (three runs: 1,452, 1,455 and 1,450 "not answered", against 1,459 published on 26 Dec and 1,461 with one worker). The first half's numbers were one such run. The two runs taken for a repeat on 26 Dec were one run read twice (both said 192 seconds), so nothing had ever shown that these totals repeat. |
| Check 325 | 173 breaks were made, each in its own copy of the source. 145 were noticed by a test. 27 were not, and each of those has a test now, seen failing against its break. One cannot be noticed: in `coordinator.combine` the line that keeps a model's "their own words" is implied by the lines after it, so taking it out changes no case. The line stays, because it says what is meant. Three of the new tests changed what a test agency has: a second client, a second family and a second weekly timer. | Four misses were about which one (any client's open care case stopped every family's question; the demo refused where it should have passed over a family that had answered or whose chat the owner held; which of two timers it brings forward). Five were a check that was never the only thing wrong, or a state never tried ("told us" without "as usual", a short reply with a "but", a held note whose case was closed). Eight were about who a model may be asked about and whose typing counts. Six were ways a writer could get past the note's check. The other four: the first weekly timers made in no fixed order, a cancelled message counted as the last thing said, notes on with reports off, and a lock no test waited on. Two "noticed" lines were false: a new test, wrong for a minute, failed for its own reasons while three breaks ran. |
