# Week 8, first half: the report after a visit

Read this with `docs/specs/010-after-shift-report.md` open. Its section 7 lists
what changed while building. The second half of the week is spec 011, and its
debrief is `week-8-second-half-debrief.md`.

## 1. Where things stand

| Piece | State |
|---|---|
| A report for each completed booking: three fixed questions, asked one at a time when the visit ends | Built test-first. Migration 0011 |
| Reading an answer with no model: four rules that count and match words (`coordinator.read_answer`) | Built test-first, as a function with no database in it |
| Wording that code catches before anything is read: the front desk's emergency list, and a new problem list with fifteen headings | Built test-first. The headings come from a published training module; the words under them are ours |
| The move (`coordinator.next_move`): ask the next question, ask again, save "not answered", finish, or raise a problem | Built test-first, as a table of cases |
| One chat with several things waiting in it: which messages are the shift monitor's and which the coordinator's (`coordinator.split`, `coordinator.hear`) | Built test-first |
| A care case that keeps the caregiver's messages whole, and the owner's two actions on it | Built test-first, checked twice like every owner action |
| The one line a family gets if the case is still open after an hour | Built test-first. The timer carries the case's id |
| A client's family writes in: who is coming, has she arrived, a complaint, and everything else to a person (`care_family.family_move`) | Built test-first, also as a function with no database in it |
| What a screen needs from the API: reports, care cases with their family line, a planted problem for the sandbox | Built. **There is no screen** |
| Simulated caregivers and families, a simulated owner for care cases, rules I22 to I27 | Built test-first |
| `run_simulation.py --coordinator` and `docs/results/coordinator.md` | Built and run |
| A model | **None in this half.** Nothing here calls one, with a key or without |
| A week 2 bug found while checking: when a shift is filled, the others were told in no fixed order | Fixed test-first (section 6, item 1; spec 002, section 6) |
| A tool that plays 300 agencies and compares two runs event for event (`scripts/timelines.py`) | Built while checking. It is what found the week 2 bug |
| An older problem seen while checking: an app that restarts with a sandbox alive can leave visits stuck | **Not fixed.** Written up (section 6, item 10) and yours to rank |
| Committed, pushed, deployed | **No.** Migration 0011 has run only on test databases and a private one |

**Checked on 25 and 26 Dec 2026:**

| Check | Result |
|---|---|
| Backend tests | 2,121 pass, in a full run after midnight (an earlier full run was before it). 408 of them are in the eight new test files. Each was seen failing first, or was written because a deliberate break got past the others |
| Lint | Clean |
| Web tests, on a copy of what would be committed | 298 pass. They read the backend's steps and the owner's actions, and every new one has its words |
| 300 simulated agencies with reports on (`--coordinator`) | No rule broken (I1 to I6, I8 to I27). 3,193 visits completed, 3,193 reports opened, one for each. 796 problems planted, 796 said, 796 on a case for the owner word for word. No model call |
| The same with the week 5 simulated owner as well | No rule broken. 3,398 visits completed (that owner gets more shifts covered), 837 problems planted, 837 said, 837 on a case word for word. It prints and writes no file |
| Reports on against reports off, same 300 seeds, one worker | Every shift's own steps are the same, in the same order: 3,600 shifts. Nothing acts on a report but the case it opens (check 261) |
| A quiet run against a run with the database's clean-up forced every second | The same timeline in all 300 agencies, event for event and chat for chat, with reports off (97,129 events) and on (173,083). Getting there found the week 2 bug |
| 300 agencies of families, 300 of applicants, the 2,000 plain ones | Run again on the new code. Every line of each published file is the same below its date (the 2,000 plain agencies again have 648,176 timeline events). The published files were put back as committed |
| Migration 0011 over a database holding weeks 5 to 7 | 8,525 rows in 15 tables, every row the same before and after (check 267). The new code's rules then pass on those older agencies |
| 104 deliberate breaks, made one at a time in a copy of the source | 92 noticed by a test. Each of the 12 that were not has a test now, seen failing against its break (section 6, item 11) |
| The tests that make a sandbox, tried at other hours of the day | The spec's API tests pass with a sandbox made at 30 times of day: every hour, and the minutes either side of eight. The eight older files that make a sandbox pass at eight times of day (section 6, item 9) |

## 2. What the numbers say, and what they do not

`docs/results/coordinator.md` has the whole table. The line the product plan
asks for is this one: of the problems a simulated caregiver said, how many are
on a case for the owner, character for character. It is 796 of 796.

(That was the run of 26 Dec with reports alone. The file was written again
the same day with the second half's notes and weekly question on, and that
run has 801 of 801. The runs use three workers, and two runs of the same
code differ by a few: `week-8-second-half-debrief.md`, section 6, item 8.)

Three things that number does not say.

**It measures steps, not reading.** A simulated message carries what it means
(`messages.sim`), so no reader read anything in that run. The number says: once
code knows a message holds a problem, the words always reach the owner, whatever
else is going on in that chat (an offer open, the owner holding the chat, a
report that closed a moment ago, three workers at once). It does not say how
often code will know. That depends on the word lists, and nobody has scored
them. Spec 011 has the scored sets.

**It could have been 100% by counting nothing.** So it was shown to be less.
A test takes one case away and the measure drops; another changes one word of
a note and it drops again (`tests/test_sim_reports.py`, part E). And a
deliberate break that makes the measure count every problem as reached is
noticed. The week 7 debrief has the story of the measure that compared
nothing; this is the rule it left behind.

**"Said" is not "planted".** The dice plant a problem in a report, and the
caregiver writes it when the question it belongs to is asked. If that
question is never asked (the owner is holding her chat, or the report's six
hours run out first) the problem is never written. Those are counted on
their own line ("planted on a caregiver who stopped answering"). A problem
nobody wrote cannot reach anybody, and putting those in the denominator
would have made the product look worse than it is for a thing no software
can fix. Leaving them out without a line of their own would have hidden
them. In the 300 agencies it is 0: every planted problem was said, so this
run never walked that path. A test does, with one planted problem that is
never said (`tests/test_sim_reports.py`, part E).

What the other lines mean:

- **1,459 questions saved as "not answered".** This is the
  simulated people's habits, not a finding. Some never reply, some stop
  halfway. It shows that every report ends: no report is left open for ever
  because somebody went quiet.
- **300 families sent the line, 278 not sent because the owner
  closed the case first.** Again dice: the simulated owner acts in time for
  some cases and not for others, so both paths are walked.
- **2,458 messages from clients' families**, and what became of each.
  The split is the dice's. What matters is that the table has no row called
  "nothing happened".

## 3. How it was built

In the order of the plan: the migration and the agency's facts; the report's
start; reading and the move as two pure functions; routing, the word lists and
saving; the care case, the owner's actions and the family's line; a client's
family writing in; the API and the words for the timeline; simulated people and
rules; then the checks.

Each acceptance check in the spec (215 to 267) became a test that was seen
failing before the code was written. The functions that read and decide
(`read_answer`, `split`, `hear`, `next_move`, and `family_move` for a family)
take no database, so 157 of the tests are in one file that never opens a
connection: this report, this reading, this batch, therefore this move.

The spec was approved as written, with its five choices as recommended. About
thirty things then turned out to need a decision the spec had not made. They
are all in its section 7, each with its reason. The ones worth your time are
in section 5 here.

## 4. Follow one report through the code

Meena finishes a visit with Mr Sharma.

1. **The visit ends.** She writes "nikal rahi hoon", or the end time passes
   and the `shift_end` timer runs. Either way `shift_monitor` marks the shift
   completed and, in the same transaction, calls `coordinator.open_report`.
   That makes one row in `shift_reports` for this shift and this booking
   (`reports.open_new`), queues the first question, records `report.opened`
   and `report.asked`, and makes a `report_close` job for six hours later
   that carries the report's id. The timer takes Meena's lock before the
   shift's, because it now touches something of hers.
2. **She answers "Haan".** `gateway.receive` saves the message and queues
   `read_conversation` for her chat, as for every message.
3. **Whose message is it?** `handlers.read_conversation`, before any lock:
   `router.open_items` lists the shift questions waiting for her (an offer, a
   reminder), `coordinator.look` finds her open report and which question is
   open, and `coordinator.split` decides which messages are the coordinator's.
   With nothing else waiting, all of them.
4. **What does it say?** `coordinator.hear`, still before any lock: the
   emergency list, the problem list, any words about a shift taken out, and
   then `read_answer`. One word, a yes word: a plain yes.
5. **Decide and save.** One transaction: `lock_person`, look at the report
   again, `next_move(report, reading, facts, said)`. It returns "ask the next
   question, and save yes for this one". `reports.save_answer`, the step
   `report.answered`, the next question and `report.asked` all go in that
   transaction.
6. **"Sab kaam ho gaya?" She writes "Nahi, dawai nahi di".** The problem list
   catches the medicine before anything is read. `next_move` returns "raise".
   Under her lock, then the shift's: the answer is saved as "written", the
   report's state becomes `problem`, `cases.note_care` opens a care case for
   this visit with her message whole, the reply is the fixed sentence
   ("Thank you for telling us. The coordinator will read this and call you.
   If there is more, write it here."), and `care_family.set_line` writes the
   time the family's line is due on the case and queues a `care_family_line`
   job with the case's id. Nothing more is asked.
7. **You open the case.** `GET /api/cases/{id}` gives her words, who wrote
   them, when the family's line is due, and two actions: "spoke to family"
   and "nothing wrong". Each is checked again under the locks (her, the
   shift, the case) and closes the case.
8. **An hour later the job runs** (`care_family.line_due`). Case still open:
   Mr Sharma's family gets one sentence, "The coordinator will call you about
   Mr Sharma's visit of 5 Jan, 3:00 pm", and the timeline says
   `care.family_told`. Case closed: nothing is sent and the timeline says
   `care.family_not_told`, with why.

If she writes again after step 6, the message is added to the same case
(`care_added`). If she never answers at all, the `report_close` job saves
every open question as "not answered" and the report ends.

## 5. Decisions, and why

### 5.1 The report is the interview again

Three fixed questions, one at a time. No question asked more than twice. After
the second asking the answer is saved as "not answered" and the report goes on.
A saved answer is never changed. A read that turns out to be stale saves
nothing against the question open now.

Those are the recruiter's rules from week 7, and they were reused on purpose.
The alternative was one message with all three questions. It is fewer
messages, and it makes the reply impossible to read without a model: "haan,
haan, nahi" might be three answers or one. One question at a time means a
one-word reply has exactly one meaning.

### 5.2 A problem is the caregiver's own words

The care case keeps her messages whole. There is no summary, no category
chosen by code, no "severity". The product plan says the coordinator never
softens or hides a complaint. As a sentence that is a hope. As "every message
that raised a problem is on the case, character for character" it is rule I23,
and code checks it after every simulated agency.

The alternative I turned down in the plan was a model that summarises the
visit for you. A summary is where softening happens.

### 5.3 Wording is caught before anything is read, and the list errs toward a person

Before `read_answer` looks at a reply, code looks for emergency wording (the
front desk's list) and problem wording (a new list). Either one raises a
problem whatever question was open, and whatever else is waiting in the chat.

The list is blunt on purpose. "Dard nahi tha" (there was no pain) is caught,
because "dard" is on it, and you read a message that needed nobody. That is
the price of never filing "dard tha" as a yes. The other way round, a rule
clever enough to understand "nahi" near "dard", is a rule that will one day
understand it wrongly.

What this costs you is false alarms, and nobody has counted them. That is the
first weakness in section 7.

### 5.4 Where the list came from

The spec said the headings would come from a published early-warning list for
care workers, read before the list was written. The one used is a training
module from the US Agency for Healthcare Research and Quality, "Detecting
Change in a Resident's Condition" (the link is in the spec, section 7). Eleven
headings are its: walking, toilet, skin, weakness, vital signs, mood,
appetite, sleep, speech, confusion, pain. Four are ours because a home visit
is not a ward: a fall or an injury, a medicine missed or given wrong, money or
belongings, and a complaint or the caregiver feeling unsafe.

Only the headings were taken. Every word under them is ours, in three
languages, and no sentence from the source or from any test set is in the
list.

The better-known tool for this is called "Stop and Watch". I read it and did
not use it: it is licensed, and this repository is public.

### 5.5 One chat, three things waiting

A caregiver has one chat. At the same moment it can hold an offer for
tomorrow, a reminder for tonight, and "did the visit go as usual?". She
writes "haan". To which?

The spec's answer: the shift comes first. If a shift question is waiting, the
batch is the shift monitor's and the report's question stands. Building it
showed three places where that order alone was wrong.

- **Wording on the lists beats the order.** With an offer open, "woh gir
  gaye" would have gone to a reader of shift replies and got "please say yes
  or no". Now emergency and problem wording make a batch the coordinator's
  whatever else is waiting.
- **"A moment ago" needed a definition.** An offer that closed recently still
  takes a reply ("haan" to a shift that was just filled gets "it is filled").
  Without a limit, an offer from before the visit would have taken every
  report answer for half a day. The rule: closed in the last twelve hours,
  for a shift that has not ended, and sent after the coordinator last spoke.
  The newer thing in the chat is what a reply is about.
- **Shift words inside a report answer.** "Sab theek tha, kal nahi aa
  paungi" is a report answer and a cancellation. Code finds the shift wording
  (the three lists the keyword reader already had), the shift monitor handles
  it as it always did, and those words are taken out before the report is
  read, so the "nahi" in it is never a "no" to the report.

One case is not fixed, and section 7 says so: with an offer open, a typed
"haan" meant for the report accepts the offer.

### 5.6 Five words

A plain yes is a yes word, no no word, no "but" word, and five words or fewer.
"Haan par unko bukhar tha" is not a yes. Neither is any reply of six words or
more, whatever is in it: it is "their own words", and a person reads it.

Five is a guess. It leans one way on purpose: a wrong guess sends you a
message you did not need, never files a long reply as "fine".

### 5.7 After a problem, nothing more is asked

Once a problem is raised the report stops asking. The caregiver has just told
you something went wrong; "and was everything on the list done?" is a machine
not listening. Anything she writes next is added to the case.

It costs the two answers that were not asked. They would have been saved
beside a problem you are about to phone her about anyway.

### 5.8 The family's line belongs to the case

When a problem is raised, the family is not told at once. A timer is set for
an hour, and it carries the case's id. If the case is still open when it
runs, the family gets one fixed sentence that says a person will call. If you
closed the case first, nothing is sent.

This is the "timer belongs to one booking" rule from week 3, used for a case.
The hour is yours: time to read what she wrote and phone the family yourself,
or to see it was nothing ("dard nahi tha") and close it before anybody is
worried.

Two things the spec did not say and the code now does. A case raised only by
"their own words" (a long reply with nothing from the lists in it) starts no
timer: most of those are chatter. If the next message is "woh gir gaye the",
the timer starts then, once. And in quiet hours the line waits until six in
the morning, with a step on the timeline that says it moved.

### 5.9 What a family is told, and what it is never told

A client's family used to get "the coordinator will reply" whatever they
wrote. Now code answers two questions from the shifts table: who is coming,
and has she arrived. A complaint or a problem opens a care case with their
words and gets "the coordinator will call you about this" at once. A change
to a visit, money, or a medical question goes to you with the reason, and no
comment of any kind.

Nothing the coordinator sends a family says anything about health. Rule I26
reads every sentence sent to a client's family after each simulated agency
and looks for any word from the problem list. It covers the shift monitor's
four sentences to a family as well, because the rule is about the family, not
about which agent spoke.

### 5.10 An answer from the roster is read under the visit's lock

"Meena is booked for the visit starting 6 pm" is true when it is read. If
Meena cancels in the same second, the timeline could show her cancellation
first and "Meena is booked" after it, and a timeline that lies about order is
worse than no timeline.

So the lookup takes the visit's lock before it reads who is booked. Rule I27
then checks every such answer against who was booked at that point in the
timeline, read from the shift's own steps. Taking a lock changes no row, so
"a lookup writes nothing but the reply and one step" still holds.

This lock had no test until the deliberate breaks (section 6, item 4).

### 5.11 Nothing acts on a report but the case it opens

No ranking, no offer, no reminder looks at a report. The check for that is
check 261: the same 300 seeds with reports on and off, and each shift's own
steps compared in order. All 3,600 shifts are the same.

To make that true the simulated caregivers had to be careful too. A simulated
report answer waits while anything of that person's is unread or a shift
question is waiting for them. Without it, a report message could move the
moment at which a shift reply was read, and two runs would differ for a
reason that has nothing to do with the product.

### 5.12 A simulated owner for care cases only

The family's line can only be tested against an owner who sometimes acts in
time and sometimes does not. The week 5 simulated owner acts on every kind of
case, and turning it on changes how shifts get filled. So the coordinator's
run has its own: it acts on care cases and nothing else, from dice keyed on
the shift (in time, late, twice, never). `--coordinator --owner` turns the
week 5 owner on as well, and only prints.

### 5.13 No model in this half

Nothing in this half calls a model. `/api/reading` says so in two new words,
`report_reader` and `care_family_reader`, both always "keywords", and a test
holds them there with a key set. A simulated message costs nothing, as
everywhere. In a sandbox the 300-message limit now counts typed messages
only, so the simulated report answers cannot use up a visitor's allowance.

## 6. What went wrong

1. **A week 2 bug, found by looking at the timeline more closely.** The rule
   since 24 Dec is that the same seed gives the same timeline with the
   database's clean-up running. For this spec I wrote a new comparison that
   also reads whose chat each message is for, so that ids could be replaced
   by phones and two databases compared. It found that 20 of 300 agencies
   differed between a quiet run and a run beside `VACUUM`. Then that the
   committed code did the same, in 91 of 300.

   The cause: when a shift is filled, everyone else who was asked is told at
   once. `_close_other_offers` did that with `UPDATE ... RETURNING` and told
   people in the order the rows came back, which is the order they sit in
   the table. It is the same bug as the timers on 24 Dec, in a query that
   makes messages, not jobs.

   Why 24 Dec did not see it: that comparison read each event's type, time
   and reason. Two people told "the shift is filled" at the same moment in
   the other order have the same type, time and reason. "The same timeline,
   event for event" was true of everything the comparison looked at.

   The fix is an order by phone, then id. With it, quiet against `VACUUM` is
   the same in all 300 agencies, and against the code before it only the
   order inside a moment moved. No count changed.

2. **My first test for it could not fail.** I gave the two caregivers phones
   in the reverse of the order they were asked, and then rewrote one row to
   move it to the end of the table. The two things cancelled out: the rows
   ended up in phone order, and the test passed against the broken code. I
   only saw that because the test was run before the fix. The test now runs
   twice, once with each row moved, and fails for one of them without the
   fix.

3. **The first run of the whole suite: eight failures, all in tests.** Three
   older checks said a client's family always gets "the coordinator will
   reply" (checks 15, 66 and 152); section 3.10 replaces that and the tests
   now say so. Three tests listed exactly what `/api/reading` returns, and it
   returns two words more. Two of my own new tests searched the `jobs` table
   without naming the agency. `jobs` is not fenced by agency, the notes say
   so in bold, and I wrote those notes. Alone the tests passed; in a full run
   they saw every other test's jobs.

4. **Three locks with no test.** Writing the deliberate breaks, I could not
   name the test that would notice three of them: the roster answer without
   the visit's lock, the owner's close without it, and the end-of-visit timer
   without the caregiver's lock. I had taken each lock because it was right
   and never written the test that fails without it. Each has one now: hold
   the lock in one transaction, start the action, see that it waits, let go,
   see that it finishes.

5. **The simulated family's complaint was a problem.** The sentences I gave
   simulated families for "a complaint" had words from the problem list in
   them, so they were caught one rule earlier than meant and the complaint
   rule was never walked. The sentences changed (late again, not happy).
   The word lists did not.

6. **A threshold I guessed.** A test said eight simulated agencies would give
   more than 100 reports. They give 92. I had written the number before
   running anything.

7. **"Haan, sab theek raha" is a yes, not "all fine".** I expected keywords
   to read the simulated phrase the way the simulator means it (every
   question settled). They read it as a plain yes to the open question, which
   is right: only a message that carries its meaning can settle three
   questions at once. The test was wrong, not the reader.

8. **The demo problem could not be planted at some hours.** The first version
   of the sandbox's "plant a problem" used the client's next real visit, and
   at some hours of the day every client already had one in the way. It now
   adds its own one-hour visit, already checked in. The notes already say a
   sandbox is seeded from the real time of day; this was that again.

9. **A test that passed all evening and failed after midnight.** One API
   test made a sandbox and waited a sandbox day for one of its own visits to
   end with a report. It passed at 23:20. Five minutes after midnight it
   failed on unbroken code: a new sandbox has no visit under way from
   midnight to eight, because yesterday's night shift is not seeded. The
   notes already say a sandbox is seeded from the real time of day and that
   a test must put its own state in place. I had read that and still waited
   on the sandbox's visits. The test now adds its own short visit.

   I only looked because of the breaks. Five unrelated breaks were all
   "noticed" by that one test, which is not possible: a break in how a
   family's question is answered cannot stop a caregiver's report finishing.
   The break runner stops at the first failing test, so a test that fails
   for its own reasons makes every break look noticed. Six results were
   false. I threw away every result that named that test and ran those
   breaks again.

10. **What the three-hour jump showed, which is older than this week.** The
    same test moved the sandbox's clock three hours at a time. Looking at why
    no visit ended, I found all eight day visits in a state nothing would
    ever move them out of. An overdue deadline runs before a message from the
    same catch-up is read, because a message is read after a short pause. So
    "coming" and the confirmation deadline were overdue together: the visit
    was opened and searched for. Then "coming" and "arrived" were read as one
    batch and taken as "coming": the visit was given back, the arrival was
    lost, and the no-show timer had already run. No check-in, no end, no
    report, and nobody told. A test did this, not a person. But by the same
    reasoning an app stopped for a minute or two while a sandbox is alive
    would do it too, and every deploy is such a stop. I have not tried that
    and I have not looked for it on the live site. It is not fixed. It is in
    the notes as a known problem and it is yours to rank.

11. **The deliberate breaks: 104 made, 92 noticed.** Each break is one small
    wrong change in a copy of the source, and the new test files are run
    against it. One is a canary no test can miss, to show the runner really
    loads the copy. Twelve were noticed by nothing. Each has a test now, and
    each test was seen failing against its break:

    - The owner takes a chat over between the read and the save. Twice: for a
      caregiver's report answer and for a family's question. The check made
      before reading was tested. The second one, under the person's lock,
      was not.
    - The wait for the family's line starting again whenever more problem
      wording is added. "Once" was only tested after the line had gone,
      where the case's own column already stops a second one.
    - A visit being covered still naming the caregiver written on its row.
      No step leaves a row like that today, so the test puts one in place by
      hand.
    - A visit whose time is over being the one a family is told about. Only
      a visit somebody checked in to is ever marked completed.
    - A complaint put on a visit nobody has arrived for.
    - Words about a visit whose case is closed added to the closed case,
      where nobody would ever read them.
    - The check-in time being the visit's start time. In every test she
      arrived exactly on time, so either was right.
    - A roster answer not given twice within a minute.
    - A simulated report answer whose report had just closed being read
      against an open offer. The fall-back was tested only with a stand-in.
    - A simulated caregiver writing once more after the owner closed the
      case.
    - The sandbox's limit of three demo reports, written and never tested.

    What they have in common: the right code was there, and nothing would
    have said so if it were taken out. Four of the twelve are about which
    visit or which case. Almost every test agency here has one visit and one
    case, and an agency with one of everything cannot get "which one" wrong.
    That is what to look for next time: give the test a second one.

    Before a break run, run the same tests with no break at that hour. I did
    not, and item 9 is what it cost.

## 7. Honest weaknesses

- **Nobody has measured how well typed answers are read.** The simulation
  measures steps. The word lists are untested against anything written by a
  person who did not write the lists. That is spec 011's first job.
- **False alarms are by design and uncounted.** "Dard nahi tha" raises a
  problem. If one visit in three raises one, you will stop reading them, and
  then the list has made things worse.
- **With an offer open, a typed "haan" meant for the report accepts the
  offer.** The shift comes first. A model that reads the whole chat could
  tell; counting words cannot.
- **The list's headings are from a US training module for care homes.**
  The words are mine. No Indian agency, nurse or caregiver has seen them, and
  Hinglish has more spellings than any list.
- **The family's line may alarm a family more than a call would.** "The
  coordinator will call you about the visit" says nothing, and nothing is
  what a worried person fills in. An hour is a guess. You chose the line; it
  has not met a family.
- **A family on file for two clients is always handed over,** and a lookup
  only sees visits in the next 36 hours.
- **There is no screen.** `/console` knows the words for the two new actions
  but nobody has looked at a care case in a browser. The care view is the
  other session's, to be agreed with you first.
- **Not deployed.** Migration 0011 has run on test databases, on a private
  one, and over a copy of older data. Not on the live one.
- **The simulated owner and families are dice.** They walk every path; they
  say nothing about what a real owner does with an hour.
- **An app that restarts with a sandbox alive can leave visits stuck**
  (section 6, item 10). Older than this week, found this week, not fixed.
- **The rare deadlock in `gateway.conversation_for` is still there.**

## 8. Interview questions

1. A caregiver's chat has an offer, a reminder and a report question waiting.
   She writes "haan". How does the system decide what she answered? What is
   the case it gets wrong, and why is that the side to be wrong on?
2. Why does code look for problem wording before any reader reads the reply?
   What does that cost, and who pays?
3. "The coordinator never softens a complaint." Turn that into something a
   program can check after every run.
4. The family's line is sent by a job an hour later. What stops it going out
   after the owner closed the case? What stops it going out twice?
5. "Meena is booked for 6 pm" is sent in the same second she cancels. What
   can go wrong, and what did you do about it? Why is a lock enough when the
   lookup writes nothing?
6. Your measure says 100% of planted problems reached the owner. Give three
   reasons I should not be impressed, and what you did about each.
7. The same seed gave the same counts for five weeks and different timelines
   the whole time. How did it hide, twice? What does "the same" have to mean
   for a simulation to be worth trusting?
8. You wrote a test for a bug and it passed before the fix. How did you find
   out? What habit made that possible?
9. Why is a plain yes capped at five words? What would you need to know to
   pick the number properly?
10. Reports are on, and every shift still fills exactly as it did. How do you
    know? Why did the simulated caregivers have to change for that to hold?
11. Why does the simulated run have its own owner, and why does it act only
    on care cases?
12. This half has no model in it at all. What would a model add, where would
    you put it, and what would you refuse to let it do?
13. Six of your deliberate breaks were reported as noticed, and none of them
    was. How did you find out, and what does that say about a mutation run
    that stops at the first failing test?
14. After a restart, a deadline and the message that would have met it are
    both overdue. Which runs first in your system, and why? What are two ways
    to fix it, and what does each one cost?

## 9. Try it yourself

1. Read the table of moves. Open `tests/test_coordinator_moves.py` beside
   `coordinator.next_move` and find the test for each of the eleven rules.
   Then change the order of two rules in a copy of the source and see which
   tests fail.

   ```bash
   uv run pytest tests/test_coordinator_moves.py -q
   ```

2. Write five replies a caregiver might send to "did the visit go as usual?"
   and say what `read_answer` should return for each before you run it. Then
   write one that the problem list should catch and one that it should not.
   If it gets one wrong, do not add your sentence to the list: write down why
   the list missed it.
3. Run eight agencies with reports on and the week 5 owner too. It prints
   and writes no file. Stop the app first.

   ```bash
   KINSHIFT_LLM_API_KEY= KINSHIFT_LLM_MODEL= uv run python scripts/run_simulation.py --runs 8 --coordinator --owner
   ```

4. Break rule I25 on purpose: in a copy of the source, make the family's line
   go out without looking at whether the case is open. Which tests notice?
   Which rule would notice in a simulated run?
5. Take the roster answer's lock away in a copy and run
   `tests/test_care_family.py`. Read the test that fails and explain to
   yourself why it has to hold a lock in one transaction to show anything.
6. Mark the recruiter's sheet (check 208). It is still waiting, and it is the
   same question this half leaves open: how often do you and the code agree?

## 10. What comes next

Spec 011, the second half: the daily note to a family, made from recorded
facts and never from free text; the weekly question to a family; a model that
reads typed report answers and family messages into the same form; and two
scored sets written by people who have not seen the code, one of reports with
problems in them (plain, softened, indirect) and one of family messages. The
sets are where the first weakness above gets a number. It was written on
26 Dec 2026 (`docs/specs/011-note-weekly-question-and-reading.md`), approved
the same day and built: `week-8-second-half-debrief.md` has what it found.
It sends one note after each visit in place of one a day, and says why.

Waiting for you, unchanged: the marking sheet (check 208), the recording day
(check 209), the key lines on the machine if you want the model live, and
whether the keyword lists grow and from what source. New: when you want this
committed, pushed and deployed; when you want a care view agreed with the
other session; and where the stuck visits after a restart (section 6,
item 10) go in the order of work.
