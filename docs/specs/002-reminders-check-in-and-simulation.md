# 002: Reminders, arrival check-in, no-shows, and the simulator

Status: **approved 14 Dec 2026.**

## 1. What it does

Spec 001 handles a caregiver who says they cannot come. This spec handles the
caregiver who says nothing. Before each shift the caregiver is reminded and asked
to confirm. If they stay silent, a replacement search starts early, while there
is still time. On arrival they check in; if they have not arrived shortly after
the start, a search starts at once and the family is told.

It also defines the simulator: a way to run thousands of made-up days through the
whole system and check, after each one, a list of rules that must always hold.

## 2. Rules it must never break

Rules R1 to R7 of spec 001 still apply. In addition:

- R8. A timer never acts on old information. Every timer re-checks the shift,
  under lock, before doing anything.
- R9. A caregiver who turns up is never turned away because a search had started,
  unless someone else has already been confirmed.
- R10. The simulator uses the same gateway, worker and handlers as real traffic.
  It never reaches into the database to make a shift change.

## 3. Behaviour

### 3.1 The timetable for one shift

| When | What happens |
|---|---|
| 2 hours before | The booked caregiver gets a reminder asking them to confirm. |
| 1 hour before | If they have not confirmed, the shift opens and a search starts. They are told their shift is being covered and to reply if they are still coming. |
| Start + 15 minutes | If they have not checked in, the shift opens and a search starts. The family is told a replacement is being found. |
| End | If it is still checked in, the shift is marked completed. |

These timers are set when a shift is created and again whenever a shift is
confirmed for someone new.

### 3.2 New things a caregiver can say

| Intent | Meaning | About |
|---|---|---|
| `confirm` | "Yes, I am coming" to a reminder | their own shift |
| `check_in` | "I have arrived" | their own shift |
| `check_out` | "I am leaving, shift done" | their own shift |

A caregiver's own shift now stays on their list of open items from 36 hours
before it starts until it ends, so that "pahunch gayi" has something to refer to.

"Haan" alone is `accept` when the only thing open is an offer and `confirm` when
the only thing open is a reminder they have not answered. If both are open and
the reply does not say which, it is `unclear` and they are asked.

### 3.3 Cases

1. **Confirms the reminder.** The shift is marked confirmed by them. The one-hour
   timer then does nothing.
2. **Silent until one hour before.** Treated as a cancellation for searching
   purposes: spec 001's search starts. The reason on the timeline says "did not
   confirm the reminder".
3. **Turns up or confirms while that search is running** and nobody has been
   confirmed: the search stops, open offers are withdrawn with a message, and the
   shift is theirs again.
4. **Turns up or confirms after a replacement was confirmed:** the replacement
   keeps the shift. The original is told it has been covered, and the owner is told.
5. **Checks in.** The shift is marked checked in. A check-in is accepted from 30
   minutes before the start.
6. **No check-in 15 minutes after the start.** A search starts. Because the family
   is already waiting, they are told now, not only when someone is confirmed. The
   search deadline is 30 minutes, not 45.
7. **Checks out, or the end time passes.** The shift is completed.
8. **A check-in from someone who is not booked for that shift** is `unclear`.

### 3.4 The simulator

A scenario is one made-up agency on a hand-set clock, run from start to finish.

- **Personas.** Each simulated caregiver has fixed habits drawn from a seed: how
  quickly they reply, how likely they are to say yes, no, "yes but", or nothing;
  how likely they are to confirm a reminder, to arrive, and to send a reply in
  two parts. The same seed always gives the same people.
- **Events.** A scenario cancels some shifts at random times and lets others run
  to their reminders and start times.
- **Faults.** A share of messages is delivered twice. Some replies arrive after
  the shift is filled. Some pairs of replies arrive at the same instant.
- **Readers.** The simulator knows what each persona meant, so it supplies the
  reader's answer directly. No model is called.
- **Fillable.** Because each persona's willingness is fixed by the seed, the
  simulator knows in advance whether anyone suitable would have said yes in time.
  A shift that was fillable but ended escalated is the agent's miss.
  (Narrowed by spec 004, section 3.6: only the shift's last search counts.)

### 3.5 Rules checked after every scenario

- I1. No shift has two accepted offers, and a confirmed shift's caregiver is the
  one whose offer was accepted.
- I2. No caregiver holds two shifts that overlap or sit within 8 hours of each other.
- I3. Every shift that was cancelled or missed ends confirmed, checked in,
  completed or escalated. None is left open or searching.
- I4. Nobody barred by a hard rule was ever sent an offer.
- I5. Every confirmation has a message to the family, and every escalation has a
  reason.
- I6. No job is left failed, queued or running at the end.
- I7. No message was sent to a chat a person had taken over.
- I8. Nobody was sent the same message twice within one minute.

## 4. Acceptance checks

1. Two hours before a shift the booked caregiver gets a reminder.
2. A confirmed reminder means the one-hour timer starts no search.
3. Silence until one hour before starts a search, with the reason on the timeline.
4. A caregiver who confirms or checks in while that search runs gets the shift
   back, and open offers are withdrawn with a message.
5. A caregiver who turns up after a replacement was confirmed does not displace
   them; the owner is told.
6. "Pahunch gayi" from the booked caregiver marks the shift checked in.
7. No check-in 15 minutes after the start opens the shift, starts a search with a
   30-minute deadline, and tells the family at once.
8. A check-out, or the end time, completes the shift.
9. A reminder timer that fires after the shift was cancelled or reassigned does
   nothing.
10. A newly confirmed replacement gets their own reminder and no-show timers.
11. "Haan" with both an offer and an unanswered reminder open is unclear.
12. The same seed gives the same scenario and the same outcome, twice.
13. A scenario with duplicate deliveries, late replies and simultaneous replies
    breaks none of I1 to I8.
14. Three hundred seeded scenarios break none of I1 to I8.
15. The scenario runner reports, for the shifts that needed cover: how many were
    fillable, how many of those were filled, and the time taken.

## 5. Out of scope

Arrival by phone location. Reminders to families. Lateness ("10 minute late ho
jaungi") as its own intent; it stays `unclear` and reaches the owner. Pay and
attendance records. The owner's console. The Next.js front end and deployment.
A real model: the simulator does not call one.

## 6. Amendments: what the simulator found

The first twelve simulated days broke two of the rules in section 3.5. Each
finding became a failing test, then a fix.

| Found by | What was wrong | New behaviour |
|---|---|---|
| I2 | A caregiver whose shift was being covered took another shift, then turned up for the first and was given it back, leaving them with both. | A shift is not given back if the caregiver now holds another one overlapping it or within 8 hours. The owner is told. |
| I2 | The rest rule ignored shifts that had already finished, so someone ending a 12-hour day shift could be given the night shift that followed. | A shift completed less than 8 hours earlier counts for the rest rule. |
| I2 trace | A replacement confirmed after the shift had started was declared a no-show within the same minute. | A newly confirmed replacement has 45 minutes to arrive, or until 15 minutes after the start if that is later. |
| I8 | A caregiver whose offer was withdrawn, and who then said yes, was told "filled" twice within seconds. | "Filled" and "no longer needed" name the shift, and are not repeated to the same person within a minute. |
| I8 | Two shifts starting at the same hour in the same area produced two identical offer messages to one caregiver (3 of 300 runs). | An offer names the client as well as the time and area, so separate offers read differently. |
| I8 | Two messages a few seconds apart each got the same holding reply, "the coordinator will get back to you" (1 of 2,000 runs). | The holding reply is not repeated to the same person within a minute. The owner is still told about both messages. |
| The clock (the suite, run at 7:26 pm on 23 Dec 2026) | The demo's "a caregiver cancels" message was left to a reader, and a reader takes "Aaj nahi aa paungi" to be about that caregiver's first shift. From seven to eight, morning and evening, the next shift more than an hour away belongs to someone who is on a shift now. The shift under way cannot be cancelled, so the button, the landing page's demo and the console's hard case did nothing but call the owner. Eleven tests through a sandbox failed in that hour and passed in every other. | The demo's message carries what it means, like every simulated message: a cancellation of the shift the button names. No reader is asked, so it also costs no model call. The test puts the caregiver on a shift first, so it fails at any hour without the fix. |
| The same seed, run on a busy machine (24 Dec 2026) | Two of 300 agencies came out differently (one shift filled ten minutes later, one not filled), with no rule broken and no job failed. Jobs due at the same moment run in the order they were made, and the timers for a whole agency (reminder, confirmation, no-show, end, and the simulated arrival) were made in whatever order the database handed back its shifts: the order the rows sit in, which changes when the database reuses space. Measured afterwards: any two runs of the old code differed in the order of same-moment events in 23 to 27 of 300 agencies. The counts usually agreed, which is how check 12 ("the same seed, twice") passed for three weeks. | Those three queries name their order: the shift's start, then the booked caregiver's phone, then the id (`shift_monitor._IN_ONE_ORDER`). With it, a quiet run and a run with the database's clean-up forced every second give the same timeline, event for event, in all 300 agencies, and no agency's counts moved from the old code's. |
| The same seed, compared more closely (25 Dec 2026, while checking spec 010) | The comparison of 24 Dec read each event's type, time and reason. It did not read whose chat a message was for, so two people told the same thing at the same moment in the other order looked the same. Read chat for chat, 91 of 300 agencies came out with same-moment messages in a different order between a quiet run and a run with the database's clean-up forced every second. No count differed, and with the events of each moment put in one order all 97,129 agreed. When a shift is filled, or its search ends, everyone else who was asked is told at once, and they were told in the order an `UPDATE ... RETURNING` handed back their offers: the order the rows sit in. | That statement names its order: the caregiver's phone, then the id (`shift_monitor._close_other_offers`). With it a quiet run and a run with the clean-up forced every second give the same timeline, event for event and chat for chat, in all 300 agencies, with the reports of spec 010 off (97,129 events) and on (173,083). Against the code before it, only the order inside a moment moved. |
| I8, once in about 3,000 agencies run with three workers (26 Dec 2026, while checking spec 011) | A caregiver was told "your attendance is marked" twice within a minute. It did not happen again in 1,248 more runs (48 of that seed, four of all 300), so how the simulated caregiver's arrival came to be answered twice there is not known. What reading the code showed: the three lines said back to "coming", "arrived" and "arrived" long before the shift were not on the say-once list, so anyone who wrote one of them twice within a minute, read as two batches, got the same line twice. The test is that plain case, seen failing first. | Those three lines are not repeated to the same person within a minute. Nothing else changes: the second "arrived" finds her checked in already, and none of the three names a shift, so a second one within the minute is always a repeat. With one worker nothing moved: the 2,000 plain agencies gave every published line again (648,176 timeline events), and 300 agencies with reports and notes on gave the same 206,719 events, event for event and chat for chat, before the change run quietly and after it beside a `VACUUM` loop. |
