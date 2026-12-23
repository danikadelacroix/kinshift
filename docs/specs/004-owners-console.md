# 004: The owner's console, and asking again

Status: **approved 22 Dec 2026.**

## 1. What it does

Today, when the shift monitor cannot finish something, it "tells the owner" by
writing a line on the timeline. Nobody can act on that line, so the demo ends
there. This spec gives the owner a screen with an inbox of the things handed to
them and a few actions for each: search again, put a caregiver on the shift by
hand, accept or turn down a "yes, but", take over a chat and write to the person.

It also makes two changes that the look at uncovered shifts asked for
(`docs/results/uncovered-shifts.md`): when a replacement is lost, people who
never got to answer are asked again; and the "fillable" measure stops counting
a caregiver who was tried and failed.

## 2. Rules it must never break

Rules R1 to R14 still apply. In addition:

- R15. An owner's action goes through the same locks and checks as the agent's:
  the person, then the shift. It can never leave a shift with two caregivers, or
  a caregiver with two shifts that overlap or sit within 8 hours of each other.
- R16. An action taken on a screen that is out of date changes nothing. If the
  case or the shift has changed since it was shown, the action is refused with a
  sentence saying what changed.
- R17. While the owner holds a chat, the agent sends nothing to it and acts on
  nothing in it. Only the owner's own words go out.
- R18. A case is opened in the same transaction as the decision that caused it,
  and every case and every owner action is on the timeline with its reason.
- R19. A caregiver who said no to a shift, gave it up, or did not turn up for
  it is never asked about that shift again by the agent. Only people who never
  answered may be asked again.
- R20. The owner's words are the only free text that is ever sent. Everything
  the agent sends is still a fixed template (R6).

## 3. Behaviour

### 3.1 Cases

A case is one thing waiting for the owner. It is a row of its own, with a kind,
what it is about, the reason, and whether it is open or closed. The timeline
stays the record of what happened; cases are the list of what is still waiting.

| Kind | Opened when | Closed when |
|---|---|---|
| Uncovered shift | A shift is escalated, for any reason | The owner searches again, assigns someone, or closes it as unfilled |
| Yes, with a condition | A caregiver's reply to an offer is read as conditional | The owner accepts or turns it down, or the shift stops needing anyone |
| Chat needs a person | Any moment the agent records "owner told" about a chat (list below), or the owner takes a chat over | The owner presses "Done" |

"Owner told" about a chat happens today when: a message arrives from someone
with nothing open; a reply is still unclear after one clarifying question; the
model-call limit was reached; a chat could not be read after every retry; a
caregiver tries to cancel a shift that has already changed; or a caregiver
confirms, arrives for or leaves a shift in a way that does not fit (turned up
after it was covered, turned up but now holds another shift, not their shift).

There is at most one open case per shift, per offer and per chat. A second
"owner told" about a chat that already has an open case adds its reason and
messages to that case.

Cases do not close by themselves when a shift's time passes (see section 5).

### 3.2 An uncovered shift

The case shows the shift, why it was escalated, and who was asked and what each
said. The owner can do one of three things.

1. **Search again.** Allowed while the shift is escalated and has not ended. A
   new search starts exactly as in spec 001, section 3.3, asking whoever may
   still be asked (3.5). The case closes. If nobody can be asked, the shift is
   escalated again at once and a new case says so.
2. **Assign a caregiver.** Allowed while the shift is searching or escalated and
   has not ended. The console lists every caregiver, in ranking order, each
   with one line:
   - can be assigned, with the ranking reason; or
   - cannot be assigned: holds a shift that overlaps or is within 8 hours; or
   - can be assigned, but the agent would not have asked them, and why (the
     client wants a female caregiver, they do not work nights, they said no).

   Only the clash is a hard stop for the owner. The rest are the owner's call,
   because the owner may have settled it by phone. This is a product choice; say
   if you want it stricter.

   On assigning: the shift is confirmed for that caregiver. They are told they
   have been booked and to reply if they cannot come. The family is told who is
   coming. Every other open offer is withdrawn with the usual "filled" message.
   They get the usual reminder and arrival timers. The case closes, and so does
   any open "yes, with a condition" case for the same shift.
3. **Close as unfilled.** Allowed while the shift is escalated. The shift
   becomes **unfilled**, the family is told that no caregiver could be arranged
   and that the coordinator will call, and the case closes. The button says that
   the family will be told.

### 3.3 A yes, with a condition

The case shows who said it, about which shift, their own words, and the shift's
state now.

1. **Accept.** Allowed while the shift is searching or escalated, has not ended,
   and the caregiver does not hold a shift that clashes. They are confirmed for
   the shift and told so. The family is told who is coming and that the
   coordinator will confirm the details. The shift's times do not change:
   whatever was agreed about the condition is between the owner and the
   caregiver (see section 5). Other open offers are withdrawn; open cases about
   the shift close.
2. **Turn down.** The caregiver is told it cannot be arranged this time. Nobody
   is confirmed. A running search is not affected. The case closes.
3. **The shift stops needing anyone** (someone else is confirmed, the original
   caregiver takes it back, or it is closed as unfilled): the case closes by
   itself, and that caregiver is told the shift is no longer open. If the shift
   is escalated instead, the case stays open: it may be the owner's best option.

### 3.4 Chats

1. The console can open the chat of any caregiver or family member, with or
   without a case.
2. **Take over.** One button. The chat is now held by the owner, and a case is
   opened for it if there is none. While a chat is held:
   - anything the agent had queued for it is cancelled, as now;
   - the agent sends nothing new to it;
   - messages that arrive are saved, shown, and added to the case. The agent
     does not read them and nothing is decided from them;
   - that caregiver is not sent new offers;
   - timers still run. A held chat does not stop a search from starting.
3. **Write.** Only while the owner holds the chat. The owner's text (1 to 1,000
   characters) goes through the outbox like any reply, and is marked as the
   owner's in the chat.
4. **Done.** Closes the case. If the chat was held, it is handed back: the
   agent answers the next message. Messages that arrived while it was held are
   never acted on afterwards.

### 3.5 Asking again (amends spec 001, amendment H1)

Found by the simulator: about a third of the fillable shifts that went uncovered
had been filled once, and when that replacement was lost, a willing caregiver
who had been told "this shift is filled" was never asked again.

| What was wrong | New behaviour | Check |
|---|---|---|
| A new search for the same shift asked nobody from an earlier search. | A new search may ask again anyone whose earlier offer ended without an answer from them: it was withdrawn because someone else was confirmed or the original caregiver came back, or it ran out when the search ended. They are asked in different words ("this shift is open again"). | 51 |

Still never asked again (R19): anyone who said no, anyone who gave the shift up
or failed to turn up for it, and anyone whose "yes, but" is waiting for the
owner or was turned down. Every hard rule is checked afresh at the new search.
A person is asked at most once in each search.

### 3.6 The "fillable" measure (amends spec 002, section 3.4)

Now: a shift counts as fillable if anyone who could be asked in any of its
searches would have said yes. That counts the replacement who said yes and then
cancelled or did not turn up.

New: a shift is fillable if, in its **last** search, someone who could be asked
would have said yes. The results page is regenerated with the new measure, and
the old figure is kept beside it with its date, so the two are not confused.

### 3.7 The simulated owner

The scenario runner can add an owner who acts on a share of the cases, at
moments drawn from the seed: searching again, assigning, accepting or turning
down a condition, holding a chat and handing it back. The simulated owner calls
the same action code as the console; it never changes a row itself (R10). It is
there to test R15 and R16 against replies arriving at the same instant. The
published results stay agent-only, with no simulated owner.

Two rules are added to those checked after every scenario:

- I9. No open case is about something already settled. An open uncovered-shift
  case means the shift is escalated. An open condition case means the shift is
  searching or escalated. Every held chat has an open case.
- I10. Nothing from the agent was sent to a chat while the owner held it, and
  no message that arrived while it was held was acted on. (This replaces I7,
  which did not allow for the owner's own messages.)

### 3.8 The screen (`/console`)

In a sandbox the visitor is the owner; there is no sign-in. The sandbox screen
links to the console and back.

| Part | Shows | Comes from |
|---|---|---|
| Inbox | Open cases, newest first: what it is, who or which shift, the reason, how long ago | `GET /api/cases`, reloaded on `case.` events |
| Case | The facts of the selected case, its trail (every timeline step about that shift or chat), and only the actions allowed now | `GET /api/cases/{id}` |
| Chat | The person's chat, the "Take over" button, and the message box while held | `GET /api/chat/messages`, the chat calls in 3.9 |
| Settled | The last few closed cases and how each ended | `GET /api/cases?state=closed` |

Cases:

1. **Empty inbox:** a sentence saying nothing is waiting and what brings a case
   here, with the demo button (3.10).
2. **An action is refused (409):** the page shows the API's sentence and reloads
   the case. Nothing else changes.
3. **No sandbox, or expired (401):** the page offers to start one, as on
   `/sandbox`.
4. **Phone width:** inbox, case and chat stack in one column.

The screen follows `DESIGN.md`: compact density, one filled button (the first
allowed action of the selected case), states as words. Its real words, its
priority line and any new component are added to `DESIGN.md` before layout.

### 3.9 Changes to the API

All need the sandbox cookie. The page decides nothing (R14): each case comes
with the list of actions allowed at that moment.

| Call | Does |
|---|---|
| `GET /api/cases` | Open cases, or recently closed ones, each with its facts and allowed actions |
| `GET /api/cases/{id}` | One case, its trail, and for a shift the caregivers and whether each can be assigned |
| `POST /api/cases/{id}/search-again`, `/assign`, `/close-unfilled`, `/accept`, `/turn-down`, `/done` | One owner action. 409 with a sentence if it is no longer allowed |
| `POST /api/chats/{person_id}/take-over` | Hold a chat |
| `POST /api/chats/{person_id}/messages` | The owner's message, with an id made up by the browser so a retry is saved once |
| `POST /api/demo/hard-case` | The demo in 3.10 |

Limits (R13): a sandbox accepts at most 200 owner actions and 100 owner
messages. Past that the call is refused with 429 and a plain sentence.

### 3.10 Seeing it in the sandbox

A visitor has about a minute, and most cancelled shifts in the sandbox are
simply filled, so the inbox would usually be empty. `POST /api/demo/hard-case`
cancels the next scheduled shift, as the cancel button does, and marks that
shift as a hard one: the first simulated caregiver asked answers "yes, but
only after 9", and the others say no. A condition case appears within a few
seconds, and an uncovered-shift case when everyone has declined. The simulator
still only sends messages (R10).

## 4. Acceptance checks

Cases

31. An escalated shift has exactly one open case with the escalation reason,
    however the escalation happened.
32. A conditional reply opens a case that quotes the caregiver's own words and
    names the shift.
33. Each "owner told" moment about a chat opens a chat case; a second one in the
    same chat adds to the open case and opens no other.
34. Another tenant sees none of these cases.

An uncovered shift

35. Search again starts a new search and closes the case; with nobody left to
    ask, the shift is escalated again and a new case says so.
36. Assign confirms the chosen caregiver, tells them and the family, withdraws
    other open offers with a message, sets their timers, and closes the case.
37. Assign is refused for a caregiver holding a shift that overlaps or is within
    8 hours, and nothing changes.
38. Close as unfilled marks the shift unfilled, tells the family, and closes the
    case.
39. The owner assigns at the same moment a caregiver's yes arrives: exactly one
    of them has the shift and the other is told. Run concurrently, many times.

A yes, with a condition

40. Accept confirms that caregiver on a searching or an escalated shift, tells
    them and the family, and closes every open case about the shift.
41. Turn down tells the caregiver, confirms nobody, and leaves a running search
    as it was.
42. When someone else is confirmed first, the condition case closes by itself,
    that caregiver is told, and a later accept is refused with a sentence.

Chats

43. Take over holds the chat and opens a case if there was none.
44. A reply the agent queued before the takeover is cancelled, not sent.
45. "Haan" arriving in a held chat confirms nobody, is not read, and shows in
    the case.
46. A caregiver whose chat is held is not sent an offer.
47. The owner's message is delivered once, marked as the owner's, and only
    while the chat is held.
48. After "Done" the agent answers the next message, and nothing that arrived
    during the takeover is acted on.

Out-of-date screens and limits

49. Any action on a closed case, or on a case whose shift has changed, returns
    409 with a sentence and changes nothing.
50. The 201st owner action and the 101st owner message in a sandbox are refused
    with 429.

Asking again

51. `test_found_by_the_simulator_...`: a replacement is confirmed and then
    cancels; a caregiver whose first offer was withdrawn unanswered is asked
    again, in different words, says yes, and is confirmed.
52. Someone who said no, gave the shift up, or did not turn up is not asked
    again in any later search of that shift.
53. A caregiver who would be asked again but now fails a hard rule is not.

The measure and the simulator

54. A scenario in which the only willing caregiver was confirmed and then lost
    is not counted as fillable.
55. The same seed gives the same scenario and outcome with a simulated owner,
    twice.
56. Three hundred seeded scenarios with a simulated owner break none of I1 to
    I6, I8, I9 and I10.
57. Three hundred seeded scenarios without one still break none, and the runner
    reports the new measure.

The demo and the screen

58. After `POST /api/demo/hard-case`, a condition case and then an uncovered-shift
    case appear, and the simulator changed nothing except by sending messages.
59. `GET /api/cases` lists for each case only the actions allowed now.
60. (Web, unit) Each kind of case renders its sentence and reason, and shows
    exactly the actions the API lists.
61. (Browser) On `/console`, the demo button brings a case into the inbox;
    accepting the condition shows the shift confirmed and the family's message.
62. (Browser) With no sandbox cookie, `/console` offers to start one.
63. (By hand, from screenshots) The console passes the seven verification steps
    in `DESIGN.md` at 390, 1280 and 1440 wide, light and dark, with real, empty,
    error and long content.

## 5. Out of scope

Sign-in for owners, and more than one owner. The rulebook (wave sizes, waits,
quiet hours, offer limits). Changing a shift's times, so a condition such as
"after 9" is not recorded anywhere but in the chat. Cases closing by themselves
when a shift's time passes. Telling the owner outside the console (a message or
a call). Pipelines for enquiries and applicants. The front desk. A live model
call. Telegram and WhatsApp. A results page.

## 6. Amendments made while building

Each row that says "found by" became a failing test before the code changed.

What the simulated owner and the load runs found:

| Found by | What was wrong | New behaviour |
|---|---|---|
| I8, simulated owner (3 of 120 days) | A caregiver the owner put back on her own shift was reminded twice, and the no-show timer of her first booking fired during the 45 minutes she had to travel. The timers of a booking outlived it. | A shift counts its bookings (`shifts.booking`, migration 0006). Every timer carries the number of the booking that set it and does nothing if the shift has been booked again since. |
| A failed job, simulated owner (300 days) | Two first messages to one person at the same moment each tried to open that person's chat; the second failed on the unique rule and the job was retried. | Opening a chat is one statement that either makes the chat or finds the one just made (`gateway.conversation_for`). |
| I8, simulated owner, three workers (1 of 144 days under load) | Two shifts starting at the same hour were closed in the same moment by two workers. Each told the same caregiver "that shift no longer needs cover" in the same words. The "not twice in a minute" check is made while deciding, and neither decision could see the other's unsaved message. | The send job checks again. One person's messages go out one at a time, so the second is cancelled there, with the reason on the timeline. The check while deciding stays, because it keeps the common case quiet. |
| I5, load run (false alarm) | The rule looked for the family's message within forty steps of the confirmation. Steps are numbered across all agencies, so ten agencies running at once pushed it past forty. | The family's message records which shift it is about, and the rule matches the two by shift. |

What was decided or added while building:

| Section | What changed | Why |
|---|---|---|
| 3.2 | Assigning is only offered through the case of an escalated shift. Check 39's race is tested three ways: the owner accepting a condition against another caregiver's yes, two assignments at once, and one caregiver assigned to two clashing shifts at once. | "Assign anyone" needs a shift that is waiting for the owner. A shift still being searched has the agent working on it. |
| 3.4 | Sending a message takes the person's lock, as a takeover does. | A reply could slip out between a takeover starting and being saved. |
| 3.4 | A chat case closed without a takeover is recorded as `owner.marked_done`. | "Handed back" would have been untrue. |
| 3.8 | The case shows what the family was told. The family's messages are recorded as part of the shift's story (`shift_id` on the step). | Check 61 asks for it, and the owner should not have to open the family's chat to read it. |
| 3.8 | A settled case is headed by how it ended, with what it was as one line below. The outcomes lost their "Closed:" prefix. | The heading "Nobody has taken the shift" was untrue once someone had. |
| 3.8 | Each caregiver in the assign list comes with a standing ("the agent would ask them", "would not ask them", "cannot be assigned") and a short reason. The list is grouped by standing. | Every row repeated the same long prefix. |
| 3.8 | Dialogs are Radix primitives wrapped with the tokens in `DESIGN.md`. The shadcn installer was not run. | It writes its own palette and CSS variables, which `DESIGN.md` forbids. |
| 3.9 | One more read: `GET /api/chats/{person_id}` (is the chat held, can it be taken over, can the owner write). | The chat panel needs it for a person with no case. |
| 3.7 | `scripts/run_simulation.py --owner` runs with a simulated owner and three workers and prints its counts without rewriting the results file. | The results file reports the agent alone, so its numbers stay comparable with earlier weeks. |

What using the console in a browser found (each has a test, shown failing first):

| Found by | What was wrong | New behaviour |
|---|---|---|
| A sandbox that had run for a while | A case would not open ("Something went wrong") when a replacement had said yes and then dropped out. The screen had no words for that answer. | It says "Said yes, then dropped out". A test reads the answers the database allows and fails if any has no words. |
| Rebuilding while the page was open | The browser kept yesterday's page, which named script files the build had since renamed. | A page is checked with the server on every visit; the files a build names may be kept for good. |
| Reading a case's trail | "Caregiver said no" eight times, with no names. | Each step about a person carries their name (`who`). A chat's case, which is one person's story, does not repeat it. |
| A shift that had ended | Only "Close without a caregiver" was offered, with no reason. | One line under it: "This shift has ended, so it can only be closed." |
| Handing a chat back | "Waiting for you" stayed under a message after the owner had answered it, and after the chat was handed back. | Only the last unanswered message says it; once handed back it says "Kinshift did not answer this". |
| A long chat on a wide screen | The whole page scrolled by the length of the chat: the hidden labels for screen readers were escaping the scrolling panel. | Every scrolling box is positioned, which holds them in. A test checks every scrolling box in the app. |
| Opening the console on a phone | The page jumped down to the chat's last message as soon as it loaded. The sandbox screen did the same. | A chat scrolls inside its own panel and never moves the page. |
| The header | The link to the other screen was underlined in the accent colour and the current screen was plain, so it read backwards. | A line under a name means "you are here". The other name is a quiet link. |
| The screenshot of a failed list | "Try again" was said twice with no way to do it, and the Settled list looked as if it were still loading. | The API's sentence and a "Try again" button; the list under it says it was not loaded. |
| Keyboard only | After Escape, focus was on nothing, so the next Tab began at the top of the page. | Closing a dialog returns focus to the button that opened it. |

Known and not fixed here:

- The app's own worker takes any agency's jobs. If the app is running against
  the database a simulation is using, it picks up simulated jobs, and under load
  a simulated day can stop early. Stop the app before running a simulation.
- A sandbox's clock keeps running while the app is stopped. After a
  13-minute stop with 31 sandboxes alive, the worker needed about five minutes
  to work through their overdue timers, and a new visitor's first message was
  read after 98 seconds. Older than this spec; seen while finishing it.
- On a wide screen the Tab key reaches the Settled list after the chat,
  because the page is written in the order a phone shows it.
- "Filled" and "no longer needed" name a shift by its time only. When two shifts
  at the same hour close within a minute, the caregiver hears it once and cannot
  tell that both are gone.
