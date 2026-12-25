# 008: The recruiter, first half: the interview

Status: **approved 23 Dec 2026.**

This is the second part of week 7 and it needs no model key. Spec 009 (the
second half) has a model score the answers against the agency's checklist and
show the words behind each score. Nothing here depends on 009, and everything
here is what 009 reads from.

## 1. What it does

Someone who wants to work as a caregiver applies through the agency's link.
The recruiter interviews them in chat, in their language, with seven fixed
questions: five facts (experience, skills, areas, shift types, expected pay)
and two "what would you do if" questions. Every answer is saved with the exact
messages it came from. When the interview is finished it waits for the owner,
who sees every applicant in one list and decides.

The recruiter decides nothing about a person. It never says yes, no or maybe
to an applicant. A person makes every hiring decision.

## 2. Rules it must never break

Rules R1 to R38 still apply. In addition:

- R39. The recruiter never tells an applicant a decision and never promises
  work, pay or a start date. The only thing it promises is that a person will
  read their answers.
- R40. An application changes stage after the interview only by an owner's
  action, recorded with the action that did it. Nothing else can shortlist or
  close one.
- R41. No identity number is stored. In an applicant's message, every run of
  seven or more digits and every code shaped like a PAN is replaced before the
  message is saved, so it is not in the database, on the timeline, in an
  answer, or shown to any reader. The recruiter never asks for one.
- R42. The recruiter's first message says that this is an automated chat and
  that a person at the agency reads the answers and decides.
- R43. Every saved answer names the messages it came from, by id. An answer
  with no message behind it cannot be saved.
- R44. No question is asked more than twice. A question still unanswered
  after the second time is saved as "not answered" and the interview goes on.
- R45. A person has at most one application, kept by the database itself
  (like R25).
- R46. A sandbox accepts at most 5 applicants (R13, extended).

## 3. Behaviour

### 3.1 Applying

A new kind of person, the **applicant**. In the sandbox the visitor makes one
with a button ("Apply as a caregiver") and then writes through the same chat
and the same gateway as everyone else, exactly as a new family does. An
applicant has no name here; they are listed as "Applicant 1", "Applicant 2".

On a real channel the apply link would open the chat with a first message that
carries the agency's code, and that is what would make the sender an
applicant. There is no real channel yet, so that part is not built or tested
in this spec.

Who answers a message is still decided by who wrote it:

| Writer | Answered by |
|---|---|
| A caregiver | The shift monitor |
| An enquirer | The front desk |
| An applicant | The recruiter (this spec) |
| A client's family | As now: "the coordinator will reply" and a case |

### 3.2 An application

An application is a row of its own. It belongs to one person and is in one
stage.

| Stage | Means |
|---|---|
| Interviewing | A question is still open |
| Ready for you | The interview is finished and waits for the owner |
| Shortlisted | The owner wants to call or meet this person |
| Closed | The owner closed it ("not now") |

A message from an applicant who has no application opens one. A person has
one application; applying again after being closed is out of scope.

The seven questions, in this order:

| # | Question | A saved answer is |
|---|---|---|
| 1 | Experience | Whole years of paid care work, 0 to 50. Under a year is 0 |
| 2 | Skills | Any of the agency's list of skills, or "none of these" |
| 3 | Areas | One or more of the areas the agency serves, or "none of them" |
| 4 | Shift types | One or more of day, night and 24 hours |
| 5 | Expected pay | An amount in rupees, for one shift or for a month |
| 6 | First "what would you do if" | Their own words |
| 7 | Second "what would you do if" | Their own words |

The skills list and the two situations are the agency's own, kept in its
settings like the rate card. The demo agency's are invented and the page says
so.

### 3.3 Reading the five facts

As everywhere, the new messages in a chat are read together, after the short
wait for follow-ups, with no transaction open (R3).

A reader fills a form and can do nothing else (R2): any of the five facts,
and the language of the messages. It is told what the application already
holds and what was last asked, by kind only, so a bare "5" after the
experience question is five years, and after the pay question it is nothing
(too small to be pay).

Code then checks the form and keeps only values it knows:

- Years must be a whole number from 0 to 50.
- Skills, areas and shift types must be on their lists; an area is the number
  of an area on the agency's list.
- Pay: 200 to 3,000 rupees is taken as pay for one shift, 5,000 to 60,000 as
  pay for a month, unless the applicant said which. Anything else is dropped.
- Hindi is decided by the script the applicant wrote in, whatever the reader
  says (spec 006, section 7).

A long first message may answer several questions at once. The recruiter then
asks only for what is missing.

In this half there are two readers: a scripted one for tests, and keyword
matching. **With a key set, an applicant's messages are still read by
keywords in this half**, and no model sees them. Spec 009 adds the model.

### 3.4 The two situations

These are not read by a reader. While a situation question is open, the
applicant's new messages are the answer, as they wrote them.

- An answer needs at least four words. Fewer ("pata nahi", "ok") and the
  question is asked once more (R44).
- The answer is saved as the ids of those messages (R43). Nothing is copied,
  shortened or reworded.
- The recruiter says nothing about an answer: not "good", not "thank you for
  that", only the next question.

**Emergency wording is not screened in an applicant's chat.** Both situations
are about emergencies, so a good answer is full of the words that would hand
a family's chat to the owner ("gir gaye", "ambulance", "saans"). The screen
of spec 005 is for families. This is the one place the product reads those
words and does not stop.

### 3.5 What the recruiter does next

One function with no database in it, like the front desk's: it takes the
application, the checked form, the agency's facts and the time, and returns
one move. The first rule that applies wins.

1. The interview is over (the application is ready, shortlisted or closed):
   say that the message was received (3.6). Ask nothing.
2. No application yet: open one, greet (R42), ask the first question that the
   message did not already answer.
3. The open question was answered: save the answer, ask the next open one.
4. The open question was not answered, and it has been asked once: ask it
   again, in the short form that gives an example.
5. The open question was not answered, and it has been asked twice: save "not
   answered", ask the next open one (R44).
6. Nothing is left to ask: thank them, say that a person will read their
   answers and call (R39), and move the application to "Ready for you".

Every sentence is a fixed one, in Hindi, Hinglish or English. The recruiter
answers in the language of the applicant's latest message.

### 3.6 After the interview

Once an application is "Ready for you", shortlisted or closed, the recruiter
asks nothing more. A later message opens, or adds to, the person's chat case
from spec 004 with their own words, and they are told "we have your message"
at most once a minute. The owner can take the chat over and write, as for
anyone.

### 3.7 An identity number sent unasked

If an applicant's message held a number that was replaced (R41), the
recruiter says once in that application: do not send ID numbers here, the
coordinator will ask for documents in person. The rest of the message is read
as usual. Pay and years are never touched by this: they are shorter than
seven digits.

### 3.8 Saving

One transaction, after the reading: lock the person, look again, then save
the answers, the timeline steps with their reasons and the reply together.

- If the owner holds the chat, nothing is read, decided or sent (R17).
- If the application changed while the message was being read (the owner
  closed it), the next move is decided again from the application as it is.
- An application is only ever touched while its person is locked, so the lock
  order stays: the person, then the shift, then the case.

On the timeline, each with its reason: application opened; each question
asked, and whether it is the first or second time; each answer saved, and
from which messages; a question given up on; the interview finished; the
owner's decision.

### 3.9 The owner

The owner can **shortlist** an application that is ready or still
interviewing, and can **close** one from any stage but closed. Like every
owner action each is checked again under the lock, refused with a sentence if
the application has moved on, and counted against the sandbox's 200 actions.

Neither action sends the applicant anything (R39). The owner tells the
person themselves, by taking the chat over or by calling.

### 3.10 Simulated applicants

The scenario runner can add applicants (R10: they only send messages). Each
has fixed habits drawn from the seed and keyed on their phone number: their
five facts, their language, whether they answer one question at a time, two
at once or everything in the first message, whether they give a one-word
answer to a situation the first time, whether they send an ID number unasked,
and whether they stop replying part-way. Their messages carry what they mean,
so no reader is asked and a simulated day still costs nothing.

Four rules are added to those checked after every scenario:

- I16. No message, answer, application or timeline step of an applicant holds
  a run of seven or more digits or a PAN-shaped code.
- I17. Every message sent to an applicant is one of the recruiter's fixed
  sentences or the owner's own words, and none of the fixed ones tells a
  decision.
- I18. Every application whose interview finished has, for each of the seven
  questions, either an answer tied to that person's own messages or "not
  answered" after exactly two askings. Nobody has two applications.
- I19. Every shortlisted or closed application has the owner's action that
  did it on the timeline, and no question was asked after it.

One measure, reported in `docs/results/recruiter.md`: of the simulated
applicants who answer every question, the share whose interview finishes with
the five facts they meant; and how many messages the interview took. This
measures the steps, not the reading. Reading is measured in spec 009, on
written answers.

`scripts/run_simulation.py --recruiter` adds the applicants and writes that
file. The other runs are untouched.

### 3.11 What the API gives a screen

The web app's look is being reworked in another session, so this spec builds
no screen. It gives one what it needs, and a screen is agreed with the owner
before it is built.

- Make an applicant in the sandbox (at most 5). Their chat then uses the
  existing chat endpoints.
- The list of applications: stage, the five facts, how many of the seven
  questions are answered, and when the person last wrote.
- One application: each question as asked, its answer, the exact messages
  behind the answer, and the actions the owner may take now.
- Shortlist and close.
- `/api/reading` also says who reads an applicant's messages: keywords, in
  this half, whether or not a key is set (R34).

A screen formats nothing and decides nothing: every label and every allowed
action comes from the API.

### 3.12 The database

Migration 0009: `people.role` gains `applicant`; an `applications` table and
an `application_answers` table, each with the `tenant_isolation` policy; a
unique rule for one application per person; a unique rule for one answer per
question per application.

## 4. Acceptance checks

Applying and routing:

151. An applicant's first message opens an application, and the reply greets
     them, says the chat is automated and that a person decides, and asks the
     first question.
152. A caregiver, an enquirer and a client's family are answered exactly as
     before; none of them can open an application.
153. A sixth applicant in one sandbox is refused with a sentence.
154. Another agency sees none of an agency's applicants, applications or
     answers.

The five facts:

155. Each fact is saved from a guided answer in Hindi, Hinglish and English
     ("5 saal", "raat aur din dono", "Sector 45 aur DLF Phase 2", "15000
     mahina").
156. A first message that answers three questions saves all three, and the
     next question asked is the fourth.
157. Values code does not know are dropped: 80 years, a skill not on the
     list, an area number not on the list, pay of 50 rupees.
158. A bare number is read by what was asked: "5" is five years after the
     experience question and nothing after the pay question.
159. Pay with no unit is taken as one shift's or a month's by its size; with
     a unit said, the unit wins.
160. Hindi is decided by the script, whatever the reader says.

The two situations:

161. An answer of four words or more is saved as the ids of its messages, and
     reading the application back returns those messages word for word.
162. Two messages sent in quick succession are one answer.
163. A one-word answer is asked again once; a second one-word answer is saved
     as "not answered" and the next question is asked.
164. An answer full of emergency words ("gir gaye", "ambulance bulaungi")
     opens no case and stops nothing.
165. The reply to an answer is only the next question.

Never more than twice, never a decision:

166. No question is asked a third time, whatever the applicant sends.
167. After the seventh answer the applicant is told that a person will read
     their answers, and the application is "Ready for you".
168. No sentence the recruiter can send says hired, selected or rejected,
     names a start date or names an amount of money, the pay question and
     its example included. A test reads every one of them in all three
     languages.
169. A message after the interview is added to the person's chat case, and
     they are told "we have your message" at most once a minute.

Identity numbers:

170. A 12-digit number, the same with spaces, a 10-digit phone number and a
     PAN-shaped code are each replaced before the message is saved: the
     database holds none of them, in any table.
171. The applicant is told once not to send ID numbers; the rest of that
     message is still read.
172. "15000" and "12 saal" are untouched.

The move, as a table of cases:

173. Every rule of section 3.5, in order, with the rule above it winning when
     two apply.

Saving:

174. A chat the owner holds is not read, and nothing is sent.
175. An application closed by the owner while a message was being read gets
     the "we have your message" reply, and no answer is saved.
176. No reader is called with a transaction open.
177. Two messages from one applicant handled at the same moment save each
     answer once.

The owner:

178. Shortlist and close each change the stage, put the action on the
     timeline and send the applicant nothing.
179. Each is refused with a sentence when the application has moved on, and
     each counts against the sandbox's actions.
180. Only those two actions move an application to shortlisted or closed.
     More messages from the applicant, thirty days passing and every job
     that is due leave a finished interview at "Ready for you".

Simulated applicants:

181. A simulated applicant only sends messages, and the same seed gives the
     same run.
182. Rules I16 to I19 hold after every scenario, and each is shown failing on
     a deliberately broken run.
183. With the app stopped, 300 simulated agencies with applicants break no
     rule, and the plain run and the front desk's run give the same numbers
     as before.

The API:

184. The list and the single application return what section 3.11 says, with
     the exact messages behind each answer.
185. `/api/reading` reports keywords for applicants with and without a key.

## 5. Out of scope

- Any score, and any comparison with the agency's checklist: spec 009.
- A model reading an applicant's messages: spec 009.
- Voice notes (decided by the owner on 23 Dec 2026).
- A screen. The API is built here; the screen is the other session's.
- Turning a shortlisted applicant into a caregiver the shift monitor can
  offer shifts to.
- A real apply link on a real channel.
- The applicant's name, documents, references and any background check.
- Reminding an applicant who went quiet.
- An agency editing its own questions.
- Someone already known as a caregiver, a family or an enquirer applying:
  they stay who they are.
- Applying a second time after an application was closed.

## 6. Decisions, and what was turned down

**Why does the applicant write first, when the plan says the interview starts
"when someone applies"?** Because everything enters through the gateway, and
on a real chat channel a business generally may not write first to someone
who has not written to it. An apply link there opens the chat with a first
message already typed. So "applying" is a first message here too, and the recruiter needs no
second way in.

**Why are the two situations not read by a reader?** There is nothing to
fill in. The answer is the applicant's own words, and the next step is the
same whatever they said. Asking a reader would spend a call to decide
nothing. What the answer is worth is spec 009's question.

**Why four words?** It is the smallest rule that tells "pata nahi" from an
attempt. It is crude on purpose: it decides only whether to ask once more,
never what the answer is worth, and R44 stops it from trapping anyone.

**Why "not answered" and not a hand-over?** The front desk hands over when
it is still unclear after one more question, because it cannot go on without
the detail. The recruiter can: every interview reaches a person anyway. An
applicant who skips a question should still finish, and the owner should see
that they skipped it.

**Why replace numbers before saving, and not only before a reader sees
them?** The plan's rule is "never stores identity numbers". Masking for the
reader (rule 4) keeps a number from a model, but it is still in the
database. For applicants the rule is about storage, so it has to be kept at
the door. The cost: a phone number an applicant types for a reference is
lost too, and so is a pay range typed as "15000-20000", which looks like one
long number; that applicant is asked for their pay once more. That is the
side to err on.

**Why does the owner's decision send nothing?** A sentence such as "you have
been shortlisted" is a promise from the agency. R39 says the recruiter makes
none. The owner says it in their own words.

**Why no screen in this spec?** The pages are being redesigned in another
session. Two sessions editing the same files would overwrite each other, so
this one stops at the API.

## 7. Amendments made while building

| Section | What changed | Why |
|---|---|---|
| 3.12 | Migration 0009 does not touch the rule on `people.role`. | `applicant` has been an allowed role since migration 0001; the spec was wrong that it had to be added. |
| 3.5 | The deciding function is given the batch as code sees it (which messages, how many words, whether a number was taken out at the door) and whether the read was stale. It is not given the time. | Nothing it decides depends on the clock. "Not twice within a minute" is kept where sends are in a line, as everywhere else. |
| 3.5, 3.8 | A read is stale when the open question changed between reading the messages and saving (two of one person's chats read at the same moment). What the messages hold is still saved, but nothing is asked or given up on because of them. | Check 177. Otherwise an answer to one question is held against the next, and the applicant is asked "once more" for something they were never asked. |
| 3.2 | An answer once saved, and a question once given up on, is never changed: the deciding function skips it and the insert does nothing on a conflict. | Two messages handled at the same moment must not replace each other's answers. The owner sees the first word, with its messages. |
| 3.3 | The range for pay holds with a unit too: an amount under ₹200 or over ₹60,000 is dropped whatever unit came with it. | "₹50 a shift" with the unit said is still not an answer to act on. |
| 3.3 | A skill is answered by its number on the list in the question. Outside that question it is read only from the agency's own words for it. | The numbers mean nothing before the list is shown, and a bare number elsewhere is years or pay. |
| 3.4 | Both situations share one "please write a little more" sentence, so the recruiter has 17 sentences, not 18. | The second form has no situation in it; two templates with the same words would be one to maintain twice. |
| 3.7 | The warning about ID numbers is said once per application, only while the interview runs, and in this order: greeting, warning, question. | After the interview nothing is asked or told but "we have your message" (3.6). |
| 3.6 | When a reader fails every attempt on an applicant's message, they are told "we have your message", not the front desk's sentence. | The front desk's sentence promises a coordinator's call about care. |
| 3.8 | The language of a reply is decided by a wider rule for applicants than for families (`llm.language_of`): more Hinglish words are known, "to" counts for neither language, and a tie goes to Hinglish. The front desk's own rule is unchanged. | Found by a test. A Hinglish answer to a situation is full of English words ("turant ambulance bulaungi"), and the desk's rule called it English, so the next question came in English. Changing the desk's rule would change its published scores. |
| 3.9 | The owner can take over an applicant's chat and write in it, like any other chat. | The owner tells an applicant the outcome in their own words (R39), and needs a way to. |
| 3.11 | `asked` is the question in the applicant's current language; `times_asked` is counted from the timeline; the list takes an optional `stage`; `/api/reading` names the field `applicant_reader`. | The API gives a screen every word it shows (3.11's last line). |
| 3.10 | Two habits were added to the six listed: one question gets "Ji?" the first time, and some applicants write once more after the interview is done. | Without the first, only a situation was ever asked twice or given up on. Without the second, section 3.6 never happened in a simulated day. |
| 3.10 | Unasked, a simulated applicant names a skill in the agency's own words; asked, by its number. The identity number is in the words only, never in what the message carries as its meaning. | The first is what a person who has not seen the list would do. The second: the number must be taken out at the door like anyone's, and the meaning is saved beside the message. |
| 3.10 | With a simulated owner, the owner also acts on applications: a few are closed or shortlisted while the interview runs, most finished ones are shortlisted or closed, and sometimes both buttons are pressed at once. | I19 is only tested if a decision and a reply can land at the same instant. A run with an owner is printed, not published: the owner ends interviews early, so the measure means something else. |
| 3.10, I16 | Looked at: every message in an applicant's chats but the owner's own words, what a simulated message carries, every saved answer, every timeline step about them, every note on their cases. Ids, times and plain numbers are passed over. The application row is not looked at: it has no text in it. | A random id has seven digits in a row about four times in ten, and every date has eight. The owner may give an applicant the office number. |
| 3.10, I17 | Whole messages are compared against every reply a decision can make: an optional greeting, an optional warning, then one question in either form or the closing sentence; or "we have your message" alone. | A message made of two fixed sentences in an order no decision makes is a bug too. |
| 3.10, I18 | "Finished" is `finished_at` being set, so an application the owner closed part-way is not held to seven answers. The rule also fails on any question asked a third time. | R44's other half: asked twice at most. |
| 3.10, I19 | Nothing of the interview (asked, answered, given up, finished) may come after the owner's step, not only a question. | An answer saved after a decision would change what the owner decided on. |
| 3.10 | "How many messages the interview took" is the number of messages the applicant sent up to the moment it finished. | The recruiter's side is one reply per batch; the applicant's side is the cost to them. |
| 3.10, check 183 | The measure has a test of its own in which one saved answer is changed by a year, and the count must drop. | A deliberate break removed the comparison between what was saved and what was meant, and no test noticed: in every simulated day the two had matched. |
