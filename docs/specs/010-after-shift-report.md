# 010: The care coordinator, first half: the report after a shift

Status: **approved 25 Dec 2026, as written, with the five choices in section 6
as recommended. Built on 25 and 26 Dec 2026. Section 7 has what changed
while building. Not committed, pushed or deployed.**

This is the fourth agent, in two halves as weeks 6 and 7 were. This half has
no model in it: the report a caregiver gives when a visit ends, the problems
in it that must reach the owner, the one line a family gets about a problem,
and plain answers to a client's family from the roster. The second half
(spec 011) adds the daily note, the weekly question, a model that reads, and
the scored sets.

Before building, one thing is the owner's: approving this spec, and in
particular the five choices marked **(yours)** in section 6. Nothing else is
needed for this half: no key, no account, no download.

## 1. What it does

When a visit ends, Kinshift asks the caregiver three fixed questions in the
chat they already use. Three plain yeses and the report is filed. Anything
else goes to the owner as a case: a "no", something written in the
caregiver's own words, or wording that sounds like a problem. The case
carries the caregiver's messages whole, exactly as they wrote them.

If the owner has not closed such a case after a set time, the client's
family gets one fixed line: the coordinator will call them about the visit.
It says nothing about what happened. The owner says that, in their own words.

A client's family that writes in is answered from the roster when they ask
who is coming or whether she has arrived. A complaint goes to the owner in
the family's own words. Everything else goes to the owner as it does today.

## 2. Rules it must never break

Rules R1 to R53 still apply. In addition:

- R54. Everything a caregiver says in a report beyond a plain yes reaches
  the owner. A "no", their own words, problem wording and emergency wording
  each open a case or add to one. Nothing is left out for seeming small.
- R55. A case about care carries the person's messages whole, as written. No
  summary, shortening or rewording ever stands in their place.
- R56. Problem wording and emergency wording are found by code, from lists,
  before any reader is asked, and they err toward a person.
- R57. After a problem is raised the coordinator asks that person nothing
  more about that visit. What they write next is added to the case.
- R58. No report question is asked more than twice and no saved answer is
  changed (R44, for reports). Every report ends, finished or with a problem,
  by a set time, whether or not anyone answered.
- R59. A report belongs to one booking of one shift. A shift given to
  someone else gets its own report. A booking that never completed has none.
- R60. The coordinator tells a family nothing about what happened on a
  visit, and never comments on anyone's health. About a problem it says one
  thing: the coordinator will call.
- R61. The family's line goes at most once for a case, never after the owner
  has closed the case, never while the owner holds that family's chat, and
  never in quiet hours.
- R62. A family is told only about its own client's visits, and answering a
  question from the roster changes nothing.
- R63. Nothing about a shift acts on a report. A shift is offered, filled,
  confirmed and completed with reports on exactly as with them off, and a
  question about a shift is answered before a question in a report.
- R64. Only the owner closes a care case. No timer and no later message
  closes one.

## 3. Behaviour

### 3.1 The agency's facts

Kept in the agency's settings, like the front desk's and the recruiter's.

- **Reports on or off.** On in a sandbox and in the coordinator's simulated
  run. Off in the plain simulated run, so the published 2,000 agencies stay
  comparable.
- **The three questions**, each in Hindi, Hinglish and English, each with a
  shorter second form that gives an example:
  1. `usual`: "Did today's visit with {client} go as usual? Please reply Yes
     or No."
  2. `tasks`: "Was everything you were asked to do for {client} done? Please
     reply Yes or No."
  3. `more`: "Is there anything the coordinator should know? Reply No, or
     write it here in your own words."
- **How long a report stays open:** six hours after the shift ended.
- **How long the owner has before the family's line goes:** one hour after
  the case opened. In a sandbox it is at least three real minutes, stretched
  for the fast clock, so a visitor playing the owner has time to act.

### 3.2 A report

A report opens in the same transaction that completes the shift: when the
caregiver says they are leaving, or when the end time passes with them
checked in. It is for that booking of that shift and in that caregiver's
name. The first question is queued in the same transaction, after the
"shift is complete" thank-you where there is one. A timer that carries the
report's id is set for its closing time.

A no-show, a cancelled shift and an unfilled shift open nothing. A shift
booked again and completed has one report, for the booking that completed.

A caregiver has at most one open report. If an older one is still open when
a new one would start, the older one is closed first, as it would be at its
closing time.

A report is in one of three states: open, finished, or problem. At the
closing time an open report is finished: every question without an answer is
saved as "not answered". Nothing is sent and no case is opened for silence.

### 3.3 Which messages belong to the report

A caregiver's chat is one chat: an offer, a reminder and a report question
can all be waiting in it. One question at a time, and the shift comes first.
For a caregiver's batch of messages, the first rule that applies wins:

1. The owner holds the chat: nothing is read, asked or sent (R17).
2. A question about a shift is waiting for this person: an offer, an offer
   that closed moments ago, or a reminder they have not confirmed. The batch
   is handled exactly as it is today. The report is not touched and its open
   question stands.
3. They have an open report, or a care case of theirs is still open: the
   coordinator's turn (3.4 to 3.6).
4. Otherwise: as today.

In rule 3 the words about a shift are still the shift monitor's. If code
finds "cannot come", "have arrived" or "am leaving" wording in the batch
(the three lists the keyword reader already has), the shift monitor also
handles the batch as it does today, in the same transaction. Those phrases
are taken out before the report is read, so the "nahi" in "kal nahi aa
paungi" is never a "no" to a report question.

Found while reading the code for this spec, and the reason rule 3 has to
come before today's reading: with no offer open, today's keyword reader
takes any "no" as cancelling the caregiver's next shift. A caregiver who
answered "nahi" to "did the visit go as usual?" would have tomorrow's shift
taken away. This spec keeps a report's "no" away from that reader. It does
not change the reader (section 5).

### 3.4 Wording that code catches first

Before any reader is asked, code looks at every message of the batch.

- **Emergency wording** (the list the front desk already has): a problem is
  raised and the reply is the fixed sentence that says to call 112 now.
- **Problem wording** (a new list, `coordinator.sounds_like_problem`): a
  problem is raised.

The new list's headings come from a published early-warning list for care
workers, plus four that are not about health: a fall or an injury, a
medicine missed or given wrong, money or belongings, and a complaint or the
caregiver feeling unsafe. The source is read before the list is written and
is cited in this spec's last section. The words under each heading are ours,
in three languages. No sentence from a test set is ever added to it.

### 3.5 Reading an answer

With no model, an answer is read by four rules that only count and match.
A "yes word", a "no word" and a "but word" each come from a short list.

- **A plain yes:** a yes word, no no word, no but word, five words or fewer.
- **A plain no:** a no word, no yes word, five words or fewer.
- **Nothing in it:** two words or fewer, neither yes nor no ("?", "kya").
- **Their own words:** everything else. "Haan par unko bukhar tha" is their
  own words, not a yes. So is any reply of six words or more.

Five words is a guess, and it leans one way on purpose: a long reply is read
by a person, never filed as a yes.

### 3.6 What the coordinator does next

One function with no database in it, like the front desk's and the
recruiter's: `coordinator.next_move` takes the report, the checked reading,
the agency's facts and what code can see of the batch (which messages, how
many words, which wording was found, whether the read is stale), and returns
one move. The first rule that applies wins.

1. The report is over and its case is still open: add the messages to the
   case, whole. Say "we have added this for the coordinator", at most once a
   minute. Ask nothing.
2. The report is over and there is no open case: not the coordinator's. The
   batch is handled as it is today.
3. The read is stale (the open question changed while this batch was being
   read): save what the messages hold, ask nothing, give up on nothing.
4. Emergency wording: raise a problem, say the 112 sentence, stop.
5. Problem wording: raise a problem, stop.
6. A plain no to `usual` or `tasks`: save the answer, raise a problem, stop.
7. Their own words, to any question: save the answer as written, raise it
   for the owner, stop.
8. A plain yes to `usual` or `tasks`, or a plain no to `more`: save it and
   ask the next question. If none is left, thank them and finish.
9. A plain yes to `more`: not an answer yet. Treated as rule 10 or 11.
10. Not answered, asked once: ask again in the second form.
11. Not answered, asked twice: save "not answered" and ask the next
    question, or finish.

"Raise" means: the report's state becomes problem, a care case opens for
that shift with the batch's messages whole, and the caregiver is told "Thank
you for telling us. The coordinator will read this and call you. If there is
more, write it here." Every sentence is a fixed one, in the language of the
caregiver's latest message.

Each case says why it was raised: answered no, problem wording, emergency
wording, or their own words.

### 3.7 Saving

One transaction, after the reading: lock the person, then the shift, then
the case; look again; then save the answer, the case, the timeline steps
with their reasons and the reply together.

- A report is only ever touched while its caregiver is locked.
- If the report changed while the batch was being read (it closed, or
  another batch answered the question), the move is decided again from the
  report as it is.
- The database keeps one report for a booking, one open report for a
  caregiver, one answer for a question, and one open care case for a shift.

### 3.8 The care case and the owner

A care case is a new kind of case: a shift, the person who first raised it,
and notes. Each note has the time, the reason, who wrote, and their messages
whole. One care case can be open for a shift. A second problem about the
same visit, from the caregiver again or from the family, adds a note.

The owner has two actions on it, listed by `owner.allowed` and checked again
under the locks like every other:

- **"I have spoken to the family"**
- **"Nothing was wrong"**

Either closes the case with that outcome on the timeline, and the family's
line will not go. Each is refused in a sentence if the case is already
closed, and each counts against a sandbox's 200 actions. Taking over the
caregiver's or the family's chat works as it does for anyone.

### 3.9 The family's line

When a case is raised by a "no", by problem wording or by emergency wording,
a timer is set that carries the case's id. A case raised only by the
caregiver's own words sets none: the owner reads it, and nothing says yet
that the family should be told anything.

When the timer comes due:

1. The case is closed: nothing is sent. The timeline says the family was
   not told, and why.
2. The owner holds the family's chat: nothing is sent, now or later.
3. It is quiet hours (22:00 to 6:00): the timer moves to 6:00, once.
4. The client has no family on file: nothing is sent, and the step says so.
5. Otherwise the family gets the line, once: "The coordinator will call you
   about {client}'s visit of {when}." The case records when.

"Once" is decided under the shift's and the case's locks, and checked again
where sends are in a line, like every "say it once" here.

### 3.10 A client's family writes

Today a client's family gets "the coordinator will reply" and a chat case,
whatever they wrote. From this spec, the first rule that applies wins:

1. The owner holds the chat: nothing is read or sent.
2. Emergency wording: the 112 sentence, and a care case.
3. Problem wording, or complaint wording (a short list of its own): a care
   case on their client's latest visit, with their messages whole, and the
   fixed line at once: "Thank you for telling us. The coordinator will call
   you about this." If a case for that visit is already open the note is
   added to it, and its timer will then send nothing.
4. They ask who is coming, or when: the next visit that has not ended, from
   the shifts table. "{caregiver} is booked for the visit starting {when}",
   or "{caregiver} is with {client} now, and checked in at {time}", or, when
   the shift has nobody yet, "We are arranging a caregiver for the visit
   starting {when}. The coordinator will tell you who is coming."
5. They ask whether she has arrived: "{caregiver} checked in at {time}" or
   "{caregiver} has not checked in yet."
6. A change to a visit, money, or a medical question: a chat case with the
   reason, as today, and today's sentence. No comment of any kind.
7. Anything else: a chat case, and one sentence that also says what can be
   asked here: who is coming, and whether she has arrived.

A lookup writes nothing but the reply and one timeline step. A family with
no visit in the next 36 hours, or one on file for two clients, is handed
over. A stranger, an enquirer and an applicant are answered as before.

### 3.11 Simulated people

Simulated caregivers answer reports by fixed habits, decided by dice keyed
on their phone and the shift's time, never on an id: answers each question
in turn; answers late; stops halfway; never answers; says nothing useful
once, then answers; and a planted problem (a no to the first or second
question, their own words at the third, problem wording in the middle,
rarely an emergency). A simulated caregiver answers a waiting shift question
before a report question, as rule 2 of section 3.3 expects of a person.

Each simulated message carries what it means, so no reader is asked. The
words of a planted problem come from a short fixed list in the simulator,
because the case must carry words.

Simulated families of clients ask who is coming and whether she has
arrived, and some complain, ask for a change, or ask about money or a
medicine. A simulated owner, for care cases only, closes some before the
line is due, some after, and leaves some.

In a sandbox everyone's report is three plain yeses in one message, unless a
demo call plants a problem (3.12).

Six rules are checked after every scenario:

- I22. Every completed booking has exactly one report when reports are on,
  and no report exists for a booking that did not complete.
- I23. Everything said in a report that should reach the owner did: every
  no, every reply in the caregiver's own words and every message with
  problem or emergency wording is on a care case for that shift, character
  for character.
- I24. No report question was asked more than twice, nothing was asked after
  a problem, and no answer was saved twice.
- I25. The family's line went at most once for a case, never after the case
  closed, and only to the family of that shift's client.
- I26. Everything the coordinator sent to a family is one of its fixed
  sentences, with only a name or a time in its blanks.
- I27. Every answer to a family from the roster names a visit of that
  family's own client, and the caregiver who was booked when it was sent.

### 3.12 What the API gives, and the two screens that exist

No new screen. A care view is the other session's work and is agreed first.

- `GET /api/reports` and `GET /api/reports/{id}`: the visit, the caregiver,
  the state, each question with what was answered or "not answered" and how
  many times it was asked, and the case if there is one.
- A care case comes back from the existing `/api/cases` endpoints with its
  kind, its notes, when the family's line is due and when it went.
- `POST /api/cases/{id}/spoke-to-family` and `/nothing-wrong`.
- `POST /api/demo/care-problem`: the next simulated report in this sandbox
  carries a planted problem.
- `/api/reading` says that reports and families' messages are read by
  keyword matching.

Two things already live must keep working, and CI's web job checks both:
every recorded step has words on the timeline, and the console has words for
every action the API can list. So the new steps and the new kind of case get
their words in `web/src/lib/timeline.ts` and `web/src/lib/cases.ts`, and the
two tests that read the backend learn the new prefixes, in the same commit.
That is all that changes under `web/`.

### 3.13 The database

Migration 0011, which only adds: a `shift_reports` table and a
`shift_report_answers` table, each with the `tenant_isolation` policy;
`cases.kind` gains `care`, with a shift and a person required; two columns on
`cases` for when the family's line is due and when it went; the four unique
rules of section 3.7.

## 4. Acceptance checks

Where a report starts:

215. A caregiver saying they are leaving completes the shift and, in the
     same transaction, opens one report for that booking and queues the
     first question after the thank-you. With reports off nothing new
     happens.
216. A shift completed by its end time opens its report the same way.
217. A no-show, a cancelled shift and an unfilled shift open no report. A
     shift booked again and completed has one report, in the name of the
     caregiver who completed it.
218. The message and the timer completing one shift at the same moment make
     one report: the database refuses the second.
219. Another agency sees none of an agency's reports, answers or care cases.

Answers:

220. Three plain yeses, in Hindi, Hinglish and English, save three answers
     and finish with the thanks. Each question was asked once.
221. A plain no to the first or to the second question saves the answer,
     opens a care case with the message whole, and asks nothing more.
222. A reply in the caregiver's own words, to any question, goes to the
     owner whole. "Haan par..." and a seven-word reply that begins "haan"
     are their own words, not a yes.
223. A plain no to the third question finishes the report with no case. A
     plain yes to it is asked again in the form that says "write it here, or
     reply No".
224. A reply with nothing in it is asked again once, in the second form. A
     second such reply saves "not answered" and the next question is asked.
     No question is asked a third time.
225. A saved answer is never changed by a later message.
226. A report nobody answered is finished at its closing time with three
     "not answered". Nothing is sent and no case is opened.
227. With two batches read at the same moment, the second saves what it
     holds, asks nothing and gives up on nothing.

Wording that code catches:

228. Problem wording raises a problem whatever question is open, in three
     languages, for each heading of the list, and no reader is asked.
229. Emergency wording raises a problem and the reply is the 112 sentence.
230. After a problem, what the caregiver writes next is added to the open
     case whole, "we have added this" goes at most once a minute, and no
     question is asked.
231. The words on a care case are, character for character, messages that
     person sent. Changing one character of the saved words breaks I23.

Which messages belong to the report:

232. With an offer waiting, "haan" accepts the offer exactly as before and
     the report is untouched. The same for a reminder not yet confirmed and
     for an offer that closed moments ago.
233. With a report open and tomorrow's shift on the roster, "nahi" answers
     the report and cancels nothing.
234. "Kal nahi aa paungi" with a report open cancels tomorrow's shift as it
     does today, and is not a no to the report: its question stands.
235. "Pahunch gayi" and "nikal rahi hoon" with a report open are handled as
     they are today.
236. While the owner holds the chat nothing is read, asked or sent, and the
     report still closes at its time.

The care case and the owner:

237. A second problem about the same visit, from the caregiver or from the
     family, adds a note to the open case and opens nothing.
238. A care case lists two actions. Each closes it with its outcome on the
     timeline, is refused in a sentence when the case is already closed, and
     counts against the sandbox's 200 actions.
239. The owner's action and a caregiver's new message at the same moment
     both finish. The message lands on the case if it won the lock, and is
     handled as today if the close won.

The family's line:

240. A case raised by a no, by problem wording or by emergency wording sets
     a timer that carries the case's id. Due with the case open, the family
     of that shift's client gets the line once, and the case records when.
241. With the case closed before the timer is due, nothing is sent and the
     timeline says the family was not told, and why.
242. Due in quiet hours, it goes at six.
243. While the owner holds the family's chat it is not sent, and it is not
     sent later.
244. A case raised only by the caregiver's own words sets no timer.
245. Two workers running the same timer send one line.
246. A client with no family on file: nothing is sent, and the step says so.
247. In a sandbox the wait is at least three real minutes.

A client's family:

248. "Kaun aa rahi hai" and "who is coming tonight" are answered with the
     booked caregiver and the time, from the shifts table. A shift with
     nobody yet says a caregiver is being arranged.
249. "Pahunch gayi kya" is answered with the check-in time, or "not yet".
250. A lookup changes no row but the message, the reply and one step.
251. A complaint, or problem wording, opens a care case on the client's
     latest visit with the family's message whole, and the fixed line goes
     at once. An earlier timer for that case then sends nothing.
252. Emergency wording from a family: the 112 sentence, and a case.
253. A change to a visit, money, and a medical question each open a chat
     case with the reason and get today's sentence. A test reads every
     sentence the coordinator can send and finds no word of the problem list.
254. Anything else opens a chat case and gets the sentence that also says
     what can be asked here.
255. A family is answered only about its own client. A family on file for
     two clients is handed over.
256. An enquirer, an applicant and a stranger are answered exactly as before.

Simulation, rules and the API:

257. The same seed gives the same reports. The dice are keyed on phones and
     shift times.
258. I22 to I27 hold after every scenario, and each is shown failing on data
     broken on purpose.
259. "Problems said that reached the owner" is 100% in every scenario, and
     is less on a run with one case taken away. A problem planted on a
     caregiver who never answered is counted on its own line.
260. With the app stopped, 300 agencies with `--coordinator` break no rule
     and make no model call. `docs/results/coordinator.md` is written and
     the other result files are left alone.
261. The plain 300, with reports off, give the timelines they gave before
     this spec, quiet and beside a `VACUUM` loop. With reports on, every
     shift's own steps are the same, in the same order, as with them off.
262. The front desk run and the recruiter run give the numbers they gave.
263. A report, the list of reports and a care case return what section 3.12
     says. `/api/reading` says keywords read reports and families.
264. Every new step has words on the timeline and every new action has words
     on the console: the web tests pass on a copy of what is committed.
265. In a sandbox a simulated caregiver's report does not use up the
     visitor's 300 messages, and the demo call puts a care case in the
     console's list.
266. Nothing in this half asks a model, with or without a key.
267. Migration 0011 on a database holding weeks 5 to 7 keeps every row.

## 5. Out of scope

- The daily note, the weekly question, a model that reads a report or a
  family's message, a model that words anything, and the scored sets from
  outside writers: spec 011.
- A care screen. The console already lists a care case and its two buttons;
  a view of reports is the other session's, agreed first.
- A problem a caregiver reports when no report is open. It goes where it
  goes today: "the coordinator will reply", and a chat case with their words.
- Changing a visit by chat, and turning an enquiry into a client.
- Acting on a report: no reliability score, no ranking, no reminder to a
  caregiver who did not answer.
- Today's keyword reader taking any "no" as a cancellation. Named in 3.3,
  not changed here.
- Voice notes, photographs, and anything a caregiver sends that is not text.

## 6. Decisions, and what was turned down

Five choices are the owner's. Each has my recommendation first.

1. **The three questions (yours).** As written in 3.1. They are the
   agency's facts, so a different agency can have different ones; these are
   the demo agency's. Turned down: a question about meals or medicines by
   name, because the question would then be the product talking about
   someone's health.
2. **The family's line (yours).** You chose "a fixed line: we will call". I
   have read that as: one hour after the case opens, and only if the case is
   still open. That hour is the owner's chance to close a false alarm before
   a family is worried by it. The two other readings: at once (the family
   knows sooner, and every false alarm reaches them), or only when the owner
   presses a button (nothing goes unless a person decides, and a busy owner
   means a family hears nothing). If you meant either, say so and sections
   3.8 and 3.9 change.
3. **Own words reach the owner but start no line (yours).** Keyword matching
   cannot tell "she slept well today" from a problem said gently, so both
   become a case for the owner to read. Only a no, problem wording or
   emergency wording starts the family's line. The cost is more cases to
   read; the other way round, a gentle problem is filed as a yes.
4. **Small edits in the other session's files (yours).** The words for the
   new steps and the new case, and two test lists, as 3.12 says. Without
   them CI's web job fails, as it did on 25 Dec 2026. No layout, no
   component, no new screen.
5. **Reports are on in a sandbox, and a visitor's limit counts what the
   visitor typed (yours).** Today the limit of 300 counts every incoming
   message, simulated ones too. Eight visits end every twelve real minutes
   in a sandbox, each already brings simulated messages (confirming,
   arriving, leaving), and a report adds one more. I have not measured how
   near a two-hour sandbox gets to 300 today: check 265 measures that first.
   Counting only what was typed keeps the limit meaning what it was for, a
   limit on a stranger.

Decided here, and why:

- **Six hours.** Long enough to answer on the way home, and a report is
  closed long before the reminder for the next day's shift, so a report
  question and a reminder rarely wait together.
- **Silence opens no case.** An owner with twenty visits a day would get a
  case for every caregiver who did not reply. The report shows "not
  answered", and the simulated run counts it.
- **A family's unclear message is handed over at once.** The plan said
  "asked once, then handed over". Asking needs something to remember what
  was asked, and leaves a family waiting on a machine's question. One
  sentence now says what can be asked here.
- **The messages whole, not a quote.** A quote is a choice of what to leave
  out. The case shows everything the person wrote in that batch.

Turned down:

- **A model, or code, that summarises the visit for the owner.** It is the
  softening the product must never do.
- **Telling the family what was reported.** A machine would break bad news,
  and a mistaken report would reach a family unchecked.
- **A tracked follow-up question after a no ("what happened?").** After a
  problem the product asks nothing; the reply invites more and whatever
  comes is added to the case.
- **Letting a report change who is offered shifts.** Nothing acts on one.

Known before building, said plainly:

- This half measures the path, not the reading. A simulated message carries
  what it means, so "100% of problems said reached the owner" shows that
  nothing is lost between a message and a case. How well words are read is
  scored in spec 011, on sets written by people who never saw this code.
- Keyword matching will file "haan thoda chakkar tha" as a yes unless the
  list has the word. Five words or fewer with a yes word is the gap.
- A caregiver who never answers tells nobody anything. The run counts how
  many planted problems were never said.
- Check 261 is the one I expect to be hardest. A report's messages share a
  chat with the shift's, and the order two messages are read in can decide
  who said yes first. If it cannot be made to hold exactly, the spec is
  changed before the code is, and section 7 will say what was found.

## 7. Amendments made while building

| Section | What changed | Why |
|---|---|---|
| 3.3, rule 2 | Emergency wording or problem wording makes a batch the coordinator's even while an offer or a reminder is waiting. Rule 56 comes before the order of turns. | As written, "woh gir gaye" typed while an offer was open would have gone to a reader of shift replies and been answered "please say yes or no". Wording on the lists is never left to that reader. |
| 3.3, rule 2 | A shift taken away from this person for silence, which they may still win back, counts as a waiting shift question. | Their next message is most likely about it ("aa rahi hoon"), and the shift monitor already has a rule for it. |
| 3.3, rule 2 | "An offer that closed moments ago" is: closed in the last 12 hours, for a shift that has not ended, and sent after the coordinator last spoke. | Without the last part an offer from before the visit would take every report answer for half a day. The newer thing in the chat is what a reply is about. |
| 3.3 | With an offer open, a typed "haan" meant for the report accepts the offer. Not changed. | The shift comes first, as approved. It is a weakness and the debrief says so: a report question and an offer are in one chat, and one word cannot say which it answers. |
| 3.3 | In a batch of simulated messages each message goes where it means to go: a report answer to the report, the rest to the shift. | A simulated message carries what it means. Splitting by turn would have read a simulated "yes" to an offer as a report answer, and check 261 would not hold. |
| 3.3 | A simulated report answer that arrives when nothing of that person's is the coordinator's any more goes to the owner as a note on their chat, and no shift or offer is looked at. | It is about no shift. Read as a shift reply, a late "haan" could have accepted an offer. |
| 3.4 | The source of the headings: Agency for Healthcare Research and Quality, "Improving Patient Safety in Long-Term Care Facilities", Module 1, "Detecting Change in a Resident's Condition", https://www.ahrq.gov/patient-safety/settings/long-term-care/resource/facilities/ltc/mod1concl.html (created June 2012, reviewed October 2014). Only its headings are used; no sentence of it is copied. The "Stop and Watch" tool was read and not used: it is licensed. | The spec promised the source would be read first and cited here. |
| 3.4 | The "money or belongings" heading catches loss or taking (stolen, missing, money given, lent or asked for), not every mention of money. | With every mention of money on the list, a family asking about its bill would have been a problem (3.10, rule 3) before it could be a question about money (rule 6), and been told "the coordinator will call you about this". A bill question is a hand-over. |
| 3.5 | "Ji" alone is a yes. Beside a no it is only politeness ("ji nahi"). | The most common one-word yes in the language was read as "nothing in it" and asked again. |
| 3.6 | A raise by wording saves the open question as "written", with the messages. | The report should show which question the words came in answer to, and rule I23 can then find them on the case. |
| 3.6, rule 3 | A stale read still raises wording and their own words. Only a plain yes or no in it is dropped. | Rule 54: what should reach the owner does, whatever question was open. A stale read saves nothing against the question open now and asks nothing. |
| 3.6 | Emergency wording written after a problem was already raised gets the 112 sentence, and the words are added to the case. | The approved text said "added to the case" and a thank-you. A person who writes "behosh hain" needs the number, whenever they write it. |
| 3.2 | A report that opens while the owner holds the caregiver's chat opens, and asks nothing. Its closing time still comes. | Rule 17: nothing is sent while the owner is talking to them. |
| 3.2 | The timer that ends a visit takes the caregiver's lock before the shift's. | It now opens a report, and a report is only touched while its caregiver is locked. One lock order: the person, then the shift. |
| 3.7 | The reply is in the language of what they just wrote when code can tell: Devanagari is Hindi; three or more words in Latin letters may change it; a word or two never does. Otherwise the language on file. | "OK" is not a reason to answer a Hindi speaker in English. |
| 3.8 | The two outcomes on a closed case read "The owner has spoken to the family" and "The owner found that nothing was wrong". | The words a timeline shows, the same in the step and on the case. |
| 3.9 | A case raised by their own words alone has no wait. Problem or emergency wording added to it later starts the wait, once for a case. | Choice 3 said own words start no line. It did not say what happens when the next message is "woh gir gaye the". |
| 3.9 | In quiet hours the line waits until six, and a step `care.line_moved` says so. | The spec said "not in quiet hours" and nothing about what the timeline shows meanwhile. |
| 3.9, 3.10 | The step for the family's line and the step for an answer from the roster name the message that was sent. | Rules I25 and I27 check whose chat it went to and what it said. |
| 3.10, rule 3 | A family's own complaint or problem marks its case as "family told" at once. | They were told in the same breath that a person will call. The case's timer then has nothing to send, as the rule says. |
| 3.10, rule 2 | A family's emergency with no visit of their client's that has started opens a chat case, with the 112 sentence. | There is no visit to hang a care case on, and a person must still get it. |
| 3.10 | The hand-over sentences are said once a minute to a family that writes several times. A lookup is answered every time. | Three messages in a row are one thing to the family. "Who is coming" asked twice deserves two answers. |
| 3.10, rules 4 and 5 | An answer from the roster is read under the visit's lock. If the next visit has changed by the time the lock is held, that one is locked and read; if it will not hold still, the message is handed over. | Without it "Meena is booked" could be written to the timeline after her cancellation, and the timeline's order would not be the truth. Rule I27 reads that order. Taking a lock changes no row, so check 250 stands. |
| 3.11 | The coordinator records its own reading of each batch on the timeline (`conversation.read` with `by`, `report_id`, `question`, `move`), also when the shift monitor read the same messages. | Rule I23 must be able to see every batch the coordinator read, including a stale one that saved no answer. |
| 3.11 | A simulated report message carries the shift it is about. "Problems said that reached the owner" looks for its words on a care case for that visit or, when the report was already over, on the case for that person's chat. | The measure must not depend on a database id, and a late problem still has to reach a person. |
| 3.11 | Rule I26 holds for everything sent to a client's family that is not the owner's own words: the coordinator's sentences and the shift monitor's four (no-show, replacement, its details, unfilled). | "Nothing about health reaches a family" is a rule about the family, not about which agent spoke. |
| 3.11 | Rule I27 reads "who was booked when it was sent" from the shift's own steps on the timeline, in order. | The shifts table only knows who is booked now. |
| 3.11 | The coordinator's run has a simulated owner for care cases only (`sim_care_owner`): some pressed in time, some late, some twice, some never. With `--owner` the week 5 simulated owner acts on every other kind as well. | The family's line can only be tested against an owner who sometimes acts and sometimes does not. Turning the week 5 owner on would have changed the shift measures. |
| 3.11 | A simulated caregiver puts a report answer off while a message of theirs is unread or a shift question waits for them, up to twelve times. | A report message must never move the moment a shift reply is read (check 261). |
| 3.12 | The demo call adds its own one-hour visit, already checked in and ending in ten minutes, and ties the planted problem to it by the shift's id. Three a sandbox. | "The next simulated report" could be an hour of the visitor's time away, and at some hours every client already has a visit. A stranger gets a limit. |
| 3.12 | `/api/reading` gains `report_reader` and `care_family_reader`, both always "keywords". A care case carries `family_line` (when it is due, when it went), and each note says who wrote it and whether they are the caregiver or the family. | What a screen needs, and all it needs. Check 266: no model reads either, with a key or without. |
| 4 | Three older tests said a client's family gets "the coordinator will reply" whatever they write (check 66 of spec 005, check 15 of spec 001, check 152 of spec 008). Section 3.10 replaces that, and each test now says so. A fourth, the API's first test, had the steps of a family's message in the old order. | Found by the first run of the whole suite, which is what that run is for. |
| 4, check 261 | "The timelines they gave before this spec" could not be met as written. The comparison written for this check also reads whose chat each message is for, and it found the committed code giving two timelines for one seed: quiet against a `VACUUM` loop, 91 of 300 agencies differed in the order of people told at the same moment. Fixed in `shift_monitor._close_other_offers`, test first (spec 002, section 6, the row of 25 Dec 2026). As met: with the fix, quiet against `VACUUM` is the same in all 300 agencies, with reports off (97,129 events) and on (173,083); against the committed code only the order inside one moment differs; with reports on against off, each of 3,600 shifts has the same steps in the same order. | The comparison of 24 Dec read each event's type, time and reason, and two people told the same thing at the same moment in the other order look the same to it. |
| 4, check 261 | The comparison is kept in the repository: `scripts/timelines.py` (`run`, then `compare`, with `--moments` and `--shifts`). | The two earlier comparisons were written in a scratch folder and lost, which is how the second came to be stricter than the first without anyone deciding it. |
| 4, checks 260 and 262 | Run on 26 Dec 2026 on a private Postgres, three workers. `--coordinator`, 300 agencies: no rule broken, no model call, 3,193 reports for 3,193 completed visits, 796 problems planted, 796 said, 796 on a case word for word. With `--owner` as well (prints only): no rule broken, 837 of 837. The front desk's 300, the recruiter's 300 and the plain 2,000: every line below the date the same as published, and the published files were put back as committed. | What was run, so the next run has something to be compared with. |
| 4, check 263 | The test for a finished report adds its own short visit. It no longer waits for one of the sandbox's own visits to end. | It passed at 23:20 and failed at 00:05 on unbroken code: a new sandbox has no visit under way from midnight to eight. While it failed it made six deliberate breaks look noticed. |
| 4, check 267 | Run as written: a database filled by the committed code (five agencies, 8,525 rows in 15 tables) was migrated to 0011 and every row was the same before and after. The new code's rules then passed on those older agencies. | Recording what was run. |
| 4 | Not this spec's, found by its test: moving a sandbox's clock three hours at once left all eight of its day visits with no check-in, no end and no report, and nobody told. An overdue deadline runs before a message from the same catch-up is read. An app that restarts with a sandbox alive is the same thing. Written up under the known problems in `CLAUDE.md`. Not fixed. | It belongs to the shift monitor (spec 002) and needs its own decision: it is the owner's to rank. |
| 4 | Deliberate breaks, in a copy of the source: 104 made (one a canary), 92 noticed by a test. Each of the twelve that were not has a test now, seen failing against its break: the owner taking a chat over between the read and the save (a caregiver's, a family's); the family's wait starting again on more problem wording; a visit being covered that still has a caregiver on its row; a visit whose time is over; a complaint on a visit nobody has arrived for; words added to a closed case; the check-in time; a roster answer twice within a minute; the fall-back for a simulated answer whose report had just closed; a simulated follow-up after the owner closed the case; the demo's limit of three. | A check that has never been seen broken has not been tested. Six results of the first run were false, because the test of check 263 was failing for its own reasons after midnight and the runner stops at the first failure; those breaks were run again. |
| 4 | The tests that make a sandbox were tried at other hours of the day, with a scratch plugin that moves a new sandbox's clock: the API tests of this spec at 30 times of day, the eight older files at eight. All pass. | Two tests of this spec had depended on the hour, one in each direction. |
