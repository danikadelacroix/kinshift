# 001: The shift monitor refills a cancelled shift

Status: **approved 14 Dec 2026; section 6 amendments approved 14 Dec 2026.**

## 1. What it does

When a caregiver messages to say they cannot come, the shift monitor finds a
replacement. It works out who is free and suitable, asks a few of them at a time
over chat, confirms the first one who says yes, and tells the family who is
coming. If nobody accepts in time, it hands the shift to the agency owner with
the reason.

## 2. Rules it must never break

- R1. A shift never has two confirmed caregivers.
- R2. The model never changes anything. It fills in a form; code decides.
- R3. The model is never called while a database transaction is open.
- R4. What the model is shown about a person's open items never contains a name or a
  phone number. Runs of 7 or more digits in the person's own messages are masked
  before the model sees them. The rest of their message is passed as typed.
- R5. A caregiver is never asked if they are already working at that time, if
  they are the one who cancelled, or if they fail a hard rule in section 3.2.
- R6. Nothing the model writes is sent to anyone. Every message is a fixed
  template filled in by code.
- R7. One tenant never sees another tenant's shifts, offers or events.

## 3. Behaviour

### 3.1 Reading a message

1. When a person's chat is read, the system lists what they have open:
   - offers waiting for their answer, and
   - their own scheduled shifts that start within the next 36 hours.
   Each item is described by type and time only, for example
   "offer: night shift, today 8 pm" or "your shift: night, today 8 pm".
2. The model gets the person's new messages (read together) and that list. It
   returns a form: `intent` and `item`.

   | Intent | Meaning |
   |---|---|
   | `accept` | Yes to an offer |
   | `decline` | No to an offer |
   | `conditional` | Yes, but with a condition (late, more pay, part of the shift) |
   | `cancel` | Cannot work one of their own shifts |
   | `unclear` | Anything else, or the model cannot tell |

3. A form that is not valid, names an item that is not on the list, or pairs an
   intent with the wrong kind of item (for example `accept` on their own shift)
   is treated as `unclear`.
4. If the person has nothing open, the model is not called. They get a neutral
   "we have your message, the coordinator will reply" and the owner is told.

### 3.2 Choosing who to ask

Hard rules (a caregiver failing any is never asked):

- they cancelled this shift, or already said no to it;
- they have another shift overlapping this one, or one that ends or starts
  within 8 hours of it (nobody is asked to work a day and a night back to back);
- the client wants a female caregiver and they are not;
- they do not work this shift type (day or night);
- it is between 10 pm and 6 am agency time and they have not opted in to
  urgent offers.

Those left are ranked by a score, highest first:

| Factor | Weight |
|---|---|
| Has worked with this client before | 35 |
| Reliability score | 30 |
| Same pin code as the client (half marks for a neighbouring one) | 25 |
| Speaks the family's language | 10 |

Each ranked person carries a one-line reason, shown on the timeline.

### 3.3 The search

1. A `cancel` on a scheduled shift: the canceller gets an acknowledgement, the
   shift becomes **open**, the ranking runs, and the shift becomes **searching**.
2. **Wave 1** asks the top 3. **Wave 2**, ten minutes later, asks the next 5.
   **Wave 3**, ten minutes after that, asks up to 10 more. Offers from earlier
   waves stay open.
3. The search has a deadline: 45 minutes after it started, or the shift's start
   time, whichever is earlier.
4. `accept` on an open offer, while the shift is still searching: that caregiver
   is **confirmed**. All other open offers for the shift are withdrawn and those
   caregivers are told it is filled. The family is told who is coming and when.
5. `decline`: the offer is marked declined. Nothing else changes.
6. `conditional`: nobody is confirmed. The owner is told what the condition was.
   The search carries on for the others.
7. `unclear`: the person gets one clarifying question. A second `unclear` in the
   same chat about the same thing goes to the owner.
8. A reply about an offer that is no longer open (filled, withdrawn, expired):
   the person is told the shift is already filled. Nobody is confirmed.
9. When the deadline passes, or the ranking is empty, or every asked person has
   declined and no wave is left: the shift becomes **escalated**, open offers
   expire, and the owner is told with the reason.

### 3.4 Who is told what

| Moment | Canceller | Asked caregivers | Family | Owner |
|---|---|---|---|---|
| Cancellation | Acknowledged | | | Sees it on the timeline |
| Offer | | The offer | | Timeline |
| Confirmed | | Winner: details. Others: "filled" | Who is coming | Timeline |
| Escalated | | Open offers: "no longer needed" | | Told, with the reason |

The family is **not** told at the moment of cancellation, only once there is
something definite. This is a product choice; say if you want it changed.

### 3.5 Limits

- Each sandbox may make at most 60 model calls. Past that, no call is made and
  keywords read the message (spec 007, section 3.3; decided by the owner on
  23 Dec 2026). *(Was: the message is treated as `unclear`, which in practice
  gave it to the owner.)*
- Automated tests never call a real model.

## 4. Acceptance checks

Each becomes at least one test, named after the check.

1. A cancel message from the booked caregiver opens the shift and starts a search.
2. The canceller, anyone already working then, anyone failing a hard rule, and
   (at night) anyone not opted in to urgent offers is never asked.
3. Wave 1 asks the top three; with no yes after ten minutes, wave 2 asks the next
   five. Earlier offers stay open.
4. The first yes is confirmed, and the shift has exactly one caregiver.
5. Two caregivers accept at the same moment: exactly one is confirmed, the other
   is told the shift is filled. Run concurrently, many times.
6. After a confirmation the family is told who is coming, and every other open
   offer is withdrawn with a message.
7. "Haan" then "par 9 baje ke baad" is read as one conditional reply. Nobody is
   confirmed and the owner is told.
8. An unclear reply gets one clarifying question; a second unclear reply goes to
   the owner.
9. When time runs out, or nobody is left to ask, the shift is escalated with the
   reason and open offers expire.
10. A yes that arrives after the shift is filled or escalated confirms nobody.
11. The model is never called while a transaction is open.
12. A model answer that is not a valid form is treated as unclear, never acted on.
13. Past the sandbox's model-call limit, no call is made and keywords read the
    message: a "Haan" to an open offer confirms the shift. *(Rewritten by spec
    007, checks 144 to 147. Was: the message goes to the owner.)*
14. Every step is on the timeline with a reason, and another tenant sees none of it.
15. A message from someone with nothing open does not call the model; they get the
    neutral reply and the owner is told.
16. The ranking puts a caregiver who has worked with the client above an otherwise
    equal one who has not, and gives a reason for each person.
17. A caregiver whose own shift ends or starts within 8 hours of this one is never
    asked. (Added 14 Dec 2026 after the first sandbox run offered a 12-hour day
    shift to someone already booked for that night.)

## 5. Out of scope

Reminders, arrival check-in and no-show detection. The replacement also
cancelling. The original caregiver turning up late. A daily limit on offers per
caregiver. Family approval of a replacement. Voice notes. Telegram and WhatsApp.
Replies written by the model. The owner's console (the owner "is told" through
the timeline for now). The full simulator. Deployment.

## 6. Amendments after the week 2 review

A review of the built code found six holes. Each is fixed by changing this spec
first, then adding a failing test, then the code.

| # | What was wrong | New behaviour | Check |
|---|---|---|---|
| H1 | If a confirmed replacement cancelled, their offer stayed accepted, the database refused the next "yes", and the shift was stuck searching. | Cancelling a confirmed shift closes that caregiver's offer (status `cancelled`) and a fresh search starts. People asked in the first search are not asked again. (Changed by spec 004, section 3.5: those who never answered are asked again.) | 18 |
| H2 | "Busy" and the 8-hour rest rule were checked when asking, not when accepting, so one caregiver could accept two clashing shifts. | At the moment of accepting, the caregiver's other shifts are checked again. If they clash, nobody is confirmed by that reply, the offer is withdrawn, and they are told it is no longer available. | 19 |
| H3 | A job that failed on every attempt was silent: the message went unanswered and nobody was told. | A job that gives up is recorded on the timeline. If it was reading a chat, the person gets the "coordinator will reply" message and the owner is told. If it was a search timer, the shift is escalated. | 20 |
| H4 | A caregiver who once lost an offer got "this shift is filled" in reply to any later message, for ever. | That reply is given only within 12 hours of the offer closing and before the shift ends. After that they are treated as having nothing open. | 21 |
| H5 | Rule 4 claimed more than the code did. | Rule 4 is reworded above, and long digit runs are masked. | 22 |
| H6 | With no model configured, keyword matching used up the sandbox's model-call limit. | Only real model calls are counted. | 23 |

New acceptance checks:

18. A confirmed replacement cancels; a second replacement is confirmed for the same
    shift.
19. One caregiver accepts two clashing offers at the same moment: they are confirmed
    for exactly one shift.
20. A chat that cannot be read after every retry is answered with the neutral
    message and the owner is told; a search timer that keeps failing escalates the
    shift. Neither is silent.
21. "Haan" within 12 hours of losing an offer gets "already filled". The same
    message a day later gets the neutral reply.
22. A phone number typed in a message does not reach the reader.
23. With the keyword reader, the model-call count stays at zero.
