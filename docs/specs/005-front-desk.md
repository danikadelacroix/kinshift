# 005: The front desk

Status: **approved 23 Dec 2026.**

This is the first half of week 6. It needs no model key. Spec 006 (the second
half) lets a model write the front desk's replies; nothing here depends on it,
and everything here is what 006 falls back to.

## 1. What it does

Today only people already in the agency's records can write in. This spec lets
a stranger write: a family looking for care. The front desk finds out four
things (the hours, the area, the start date and who needs care), tells them the
price from the agency's rate card, and books a time for the coordinator to call
them. The enquiry is saved, and the owner sees it on a new screen.

If the message sounds like an emergency, asks a medical question, argues about
the price or is a complaint, the front desk stops, says one fixed sentence, and
hands the chat to the owner.

## 2. Rules it must never break

Rules R1 to R20 still apply, R6 included: in this spec every sentence the front
desk sends is a fixed one. In addition:

- R21. The front desk never tells a price that is not a line on the agency's
  rate card, and never before it knows the hours the price is for.
- R22. Emergency wording always reaches a person. It is caught by code, not
  only by a reader, so it is caught when the reader is wrong, over its limit or
  down. The reply is the fixed sentence that says to call 112.
- R23. The front desk never gives medical advice, never names a caregiver and
  never promises that care will start. The only thing it promises is a call
  from the coordinator at a time it has booked.
- R24. After a hand-over the front desk asks that person nothing more.
- R25. A person has at most one open enquiry, and a callback time holds at most
  one enquiry. Both are kept by the database itself, like R1.
- R26. What a reader is shown about an enquiry holds no name and no phone
  number (R4, extended), and long numbers in the messages are masked as now.
- R27. A sandbox accepts at most 5 new families (R13, extended).

## 3. Behaviour

### 3.1 A stranger writes in

A new kind of person, the **enquirer**: someone who is not a caregiver, a
client's family or an applicant. On a real channel an unknown sender becomes
one on their first message. In the sandbox the visitor makes one with a button
("Write as a new family"), and then writes through the same chat and the same
gateway as everyone else. An enquirer has no name yet; they are listed as
"New family 1", "New family 2".

Who answers a message is decided by who wrote it:

| Writer | Answered by |
|---|---|
| A caregiver | The shift monitor, exactly as now |
| An enquirer | The front desk (this spec) |
| A client's family | As now: "the coordinator will reply" and a case. The care coordinator is a later week. |

### 3.2 An enquiry

An enquiry is a row of its own. It belongs to one person and is in one stage.

| Stage | Means |
|---|---|
| Collecting details | At least one of the four details is missing |
| Choosing a time | All four are known and two callback times have been offered |
| Callback booked | A time is booked |
| Handed to you | The front desk stopped and opened a case (3.6) |
| Closed | Won, lost, or the area is not served |

The details:

| Detail | Values | Needed |
|---|---|---|
| Hours | Day (12 hours), night (12 hours), or 24 hours | Yes |
| Area | One of the areas the agency serves | Yes |
| Start date | From today to 60 days ahead | Yes |
| Who needs care | Father, mother, husband or wife, themselves, a child, someone else | Yes |
| Caregiver preference | A woman, a man, or no preference | Asked once; no answer is fine |

A message from an enquirer with no open enquiry opens one.

### 3.3 Reading a message

As for caregivers, the new messages in a chat are read together, after the
short wait for follow-ups, with no transaction open (R3).

The reader fills a form. It can do nothing else (R2).

- **Details found**, any number of them, each one of the values above. The
  area is the number of an area on the agency's list, or "somewhere else".
  The start date is a date.
- **Flags:** emergency, medical question, arguing about the price, complaint.
- **Which time**, when two were offered: the first, the second, or neither.
- **Language** of the messages: Hindi, Hinglish or English.

The reader is told what the enquiry already holds and what was last asked, by
kind only ("have: night, area 3. asked: start date"). So a bare "kal se" is the
start date, the same way "Haan" is a yes only because an offer is open.

Code then checks the form. A value it does not know, an area number not on the
list, a date before today or more than 60 days ahead: that detail is dropped,
not saved. A form that is not valid at all is "unclear".

There are two readers in this spec: a scripted one for tests, and keyword
matching. Keyword matching reads guided answers well ("raat", "kal se",
"Sector 45") and a long first message only partly; the front desk then simply
asks for what is still missing. If a reader that costs money is over the
sandbox's limit, the message is read by keywords instead and the person still
gets an answer.

### 3.4 What the front desk does next

One function decides, from the enquiry as it now stands and the checked form.
It is plain code with no database in it. The first line that applies wins.

1. **Emergency wording** in the messages (3.6): hand over.
2. **A flag** for a medical question, arguing about the price, or a complaint:
   hand over.
3. **The area is somewhere the agency does not serve:** say so, and close the
   enquiry as "not served".
4. **The hours are known and the rate card has no line for them:** hand over.
5. **A time is already booked:** anything new in the message is saved, and the
   person is told the coordinator will call at the booked time.
6. **Two times were offered and the reply picks one:** book it. If that time
   has passed or been taken, say so and offer two new ones.
7. **Something was asked and the reply answered nothing** (no new detail, no
   time picked): say so and ask the same thing once more; if the next reply
   also answers nothing, hand over. This is the rule caregivers already get.
   The preference question is the exception: no answer to it is fine.
8. **A needed detail is missing:** ask for the first missing one, in the order
   hours, area, start date, who. Never ask for one already known.
9. **The preference has not been asked:** ask once.
10. **Otherwise** all four are known: offer two callback times.

**The price.** The first time the hours are known, the reply also tells the
price: the rate-card line for those hours, in the same message as the next
question. If the hours later change, the new price is told. If the rate card
has no line for the hours, nothing is quoted and the enquiry is handed over
(R21).

**Callback times.** The agency's office hours and the tenant clock give the
times: the first two half-hour slots that are inside office hours, at least 30
minutes away, and not already booked. If the chosen time is taken in the moment
between offering and booking (R25), the person is told and offered two new
ones.

### 3.5 The agency's facts

Three settings on the agency, filled in for the demo agency when a sandbox is
made. They are invented, like everything else in the sandbox, and the screen
says so.

| Setting | Demo value |
|---|---|
| Rate card | Day, 12 hours: ₹900 a day. Night, 12 hours: ₹1,000 a day. 24 hours: ₹1,700 a day. |
| Office hours | 9 am to 7 pm, every day |
| Areas served | The eight areas the demo agency's clients already live in |

### 3.6 Handing over

| When | The person is told (fixed, in their language) | The case says |
|---|---|---|
| Emergency wording | "This sounds like an emergency. Please call 112 now. The coordinator has been told." | Emergency wording in an enquiry |
| A medical question | "We cannot give medical advice. Please ask a doctor. The coordinator will get back to you." | A medical question |
| Arguing about the price | "These are the agency's rates. The coordinator will talk to you about it." | Asked for a different price |
| A complaint | "We have your message. The coordinator will get back to you soon." | A complaint |
| Still unclear after asking once | The same | A reply was still unclear after one clarifying question |
| No rate-card line | The same | No rate for the hours asked |

Each opens (or adds to) the person's chat case from spec 004, with their own
words, in the same transaction (R18). The enquiry moves to "Handed to you". The
owner can then take the chat over and write, as for anyone.

Emergency wording is a list of words and phrases in the three languages
(not breathing, unconscious, chest pain, has fallen, bleeding, ambulance, and
their Hindi and Hinglish forms), matched by code on the person's own words
before any reader is asked. It errs on the side of a person: "Papa gir gaye
the, ab attendant chahiye" is handed over too. That is the intended price.

After a hand-over (R24) the front desk asks nothing more. A later message is
added to the case, and the person is told "we have your message" at most once
a minute.

### 3.7 Saving

One transaction, after the reading: lock the person, look again, then save the
details, the timeline steps with their reasons and the reply together.

- If the owner holds the chat, nothing is read, decided or sent (R17).
- If the enquiry changed while the message was being read (the owner closed
  it), the next step is decided again from the enquiry as it is now.
- An enquiry is only ever touched while its person is locked, so the lock
  order stays: the person, then the shift, then the case.

On the timeline, each with its reason: enquiry opened; what was learned; the
price told, and which rate-card line it is; times offered; callback booked;
handed over and why; closed and how.

### 3.8 The owner

The owner can close an enquiry as **won** or **lost**, from any stage. Like
every owner action it is checked again under the lock, refused with a sentence
if the enquiry is already closed, and counted against the sandbox's 200
actions. Closing an enquiry does not close its chat case; that is still "Done"
in the console.

### 3.9 Simulated families

The scenario runner can add families who write in (R10: they only send
messages). Each has fixed habits drawn from the seed and keyed on their phone
number: what they want, their language, whether they say it all at once, one
answer at a time or in two quick messages, and whether they raise an emergency,
a medical question, the price or a complaint part-way through. Their messages
carry what they mean, so no reader is asked and a simulated day still costs
nothing.

Four rules are added to those checked after every scenario:

- I11. Every price told is the rate-card line for the hours on that enquiry at
  that moment.
- I12. Every emergency, medical question, price argument and complaint has a
  case, opened in the same step, and nothing was asked of that person after it.
- I13. No callback is outside office hours, in the past when it was booked, or
  shared by two enquiries; a booked enquiry has all four details; nobody has
  two open enquiries.
- I14. No message sent to an enquirer names a caregiver.

One measure, reported in `docs/results/front-desk.md`: of the simulated
families who answer every question and raise nothing, the share whose enquiry
ends with a callback booked and the details they meant. This measures the
steps, not the reading: reading is measured in spec 006, on written messages.

`scripts/run_simulation.py --front-desk` adds the families. The plain run is
untouched, so the published shift numbers stay comparable.

### 3.10 The screens

**`/sandbox`.** The chat's "Write as" list gains a third group, New families,
and a button, "Write as a new family". The note beside the chat says the rate
card is invented.

**`/enquiries`**, a new screen, linked beside Sandbox and Console.

| Part | Shows | Comes from |
|---|---|---|
| Open | Open enquiries, newest first: who, the stage, what is known, how long ago | `GET /api/enquiries`, reloaded on `enquiry.` steps |
| Enquiry | The details, the price told and its rate-card line, the callback time, the trail, and the actions allowed now | `GET /api/enquiries/{id}` |
| Chat | That person's chat, with take over and write, as in the console | the chat calls from spec 004 |
| Closed | The last few closed enquiries and how each ended | `GET /api/enquiries?state=closed` |

Cases: an empty list (a sentence, and the demo button below); a refused action
(the API's sentence, and the enquiry is reloaded); no sandbox (offer to start
one); phone width (one column).

The screen follows `DESIGN.md`. Its real words, its one filled button and any
new component are added to `DESIGN.md` before layout.

**Seeing it in a minute.** `POST /api/demo/enquiry`: a simulated family writes
in and answers each question within a few sandbox minutes, so the visitor
watches an enquiry go from the first message to a booked callback. The
simulator still only sends messages.

### 3.11 Changes to the API

All need the sandbox cookie. The pages decide nothing (R14).

| Call | Does |
|---|---|
| `POST /api/front-desk/visitors` | A new enquirer in this sandbox. The sixth is refused with 429. |
| `GET /api/people?role=enquirer` | The new families, for the chat's list |
| `GET /api/enquiries` | Open enquiries, or recently closed ones, each with its allowed actions |
| `GET /api/enquiries/{id}` | One enquiry, its trail and its allowed actions |
| `POST /api/enquiries/{id}/won`, `/lost` | Close it. 409 with a sentence if it is already closed |
| `POST /api/demo/enquiry` | The demo in 3.10 |

Migration `0007`: the `enquirer` role; the `enquiries` table with the
`tenant_isolation` policy; the two unique rules of R25.

## 4. Acceptance checks

Strangers and routing

64. `POST /api/front-desk/visitors` makes an enquirer in this sandbox; the
    sixth is refused with 429.
65. An enquirer's first message opens one enquiry and is answered. Their next
    message adds to it and opens no other.
66. A family member of an existing client with nothing open is still told "the
    coordinator will reply" and gets a case. Caregivers are handled as before.
67. Another tenant sees none of these enquiries.

Reading

68. A form with an hours value we do not know, an area number not on the list,
    or a date before today or more than 60 days ahead saves nothing for that
    detail.
69. A bare "kal se", after the start date was asked, is saved as tomorrow's
    date (keyword reader). A bare "2" picks the second time only when two
    times were offered.
70. "Papa ke liye kal se raat ka attendant chahiye, Sector 45" saves all four
    details from one message (scripted reader), and the hours and the date at
    least (keyword reader).
71. The reader is shown no name and no phone number, and is never called with a
    transaction open.
72. With the model-call limit spent, an enquirer's message is read by keywords
    and answered.

What it does next (the deciding function, as a table of cases)

73. With details missing it asks for the first missing one in the order hours,
    area, start date, who, and never for one it has.
74. The price is told the first time the hours are known, it is the rate-card
    line for those hours, and a change of hours tells the new price.
75. With no rate-card line for the hours, no price is told and the enquiry is
    handed over.
76. The preference is asked once, and "koi bhi" or no answer does not hold the
    enquiry up.
77. With all four details, two times are offered: inside office hours, at
    least 30 minutes ahead, not already booked.
78. Picking one books it, and the reply names that time.
79. Two families pick the same time at the same moment: one has it, the other
    is told and offered two new times. Run concurrently, many times.
80. An area that is not served: the person is told, the enquiry closes as "not
    served", and nothing more is asked.
81. After a booking, a message that changes the start date is saved and the
    callback stays.

Handing over

82. Emergency wording gets the 112 sentence, a case with the person's words,
    and "Handed to you", when the reader's form says nothing about an
    emergency, and when the reader fails altogether.
83. A medical question, an argument about the price and a complaint each get
    their fixed sentence and a case with its reason.
84. After a hand-over, a later message is added to the case, nothing is asked,
    and "we have your message" is said at most once a minute.
85. A reply still unclear after one clarifying question is handed over.
86. While the owner holds an enquirer's chat, nothing is read, saved to the
    enquiry or sent.

Saving and the timeline

87. The owner closes an enquiry while its person's message is being read: the
    answer is decided from the enquiry as it is under the lock.
88. Every step is on the timeline with its reason, and the price step names
    its rate-card line.

The owner

89. `GET /api/enquiries` gives each enquiry's stage, details, price, callback
    time and only the actions allowed now.
90. Won and lost close an enquiry. On one already closed they return 409 with a
    sentence and change nothing.

Simulated families

91. The same seed gives the same families and the same outcomes, twice.
92. Three hundred seeded scenarios with families break none of I1 to I6 and I8
    to I14.
93. The plain run gives the same counts as before this spec for seeds 1000 to
    1299.
94. The runner reports the measure in 3.9. The product plan's target is 95%.

The demo and the screens

95. After `POST /api/demo/enquiry` an enquiry reaches "Callback booked", and
    the simulator changed nothing except by sending messages.
96. (Web, unit) Each stage renders its words and exactly the actions the API
    lists; the price shows its rate-card line.
97. (Browser) On `/sandbox`, "Write as a new family", then an enquiry typed in
    Hinglish: the missing detail is asked, the price told, two times offered,
    one booked.
98. (Browser) That enquiry is on `/enquiries` with its details and time;
    closing it as won moves it to Closed.
99. (Browser) Emergency wording in the chat shows the 112 sentence, and a case
    on `/console`.
100. (By hand, from screenshots) `/enquiries` and the changed chat pass the
     seven verification steps in `DESIGN.md` at 390, 1280 and 1440 wide, light
     and dark, with real, empty, error and long content.

## 5. Out of scope

A model writing the replies, the first live model call, spending limits for
the whole site and the wording about an outside model on the pages: all spec
006. Booking a home visit (there is no calendar to book against; the
coordinator arranges it on the call). Turning an enquiry into a client with
shifts. Asking the enquirer's name. Reminding the owner when a callback is due.
Nudging a family that went quiet. Existing families asking about their care.
Editing the rate card or office hours on a screen. Voice notes. Applicants.
The landing page. The slow catch-up after a long stop (spec 004, section 6).

## 6. Amendments made while building

What was decided or added while building:

| Section | What changed | Why |
|---|---|---|
| 3.4 | The list was reordered and made complete: booking comes before offering, "answered nothing" comes before asking for the next detail, and a booked enquiry has its own line. | Read top to bottom, the first draft could never book (offering always won) and would have asked the same question for ever after a reply it could not use. Found while writing the tests for the deciding function, before any code. |
| Check 69 | Its second sentence is now about a bare "2". | It said "kal se" with nothing asked is not saved, which contradicted check 70, where a first message gives the date. |
| 3.4, 3.5 | How much notice a callback needs is a setting, `callback_lead_seconds`: 30 minutes for an agency, and in a sandbox three real minutes stretched by its clock. | A sandbox hour passes in a minute. With 30 sandbox minutes of notice, the time a visitor picked had passed while they were typing. |
| 3.3 | Once code sees emergency wording, no reader is asked at all; after a hand-over no reader is asked either. | R22 says an emergency is caught by code. Asking a reader as well could only cost money or disagree. After a hand-over nothing a reader says can change what is done (R24). |
| 3.6 | An emergency written after a hand-over still gets the 112 sentence, and the owner's case is noted again. Nothing is saved from that message. | "Asks nothing more" must not become "says nothing" to someone whose father has just collapsed. Found by a test for rule I12: the first version saved details after a hand-over on this path. |
| 3.6 | When a family's message cannot be read after every attempt, the enquiry is handed over, not only a case opened. A hand-over step names its case (`case_id`). | Otherwise the front desk would go on asking questions under a case that says the owner has the chat. The case's id on the step lets rule I12 find the two together without comparing times (see the last row). |
| 3.3 | The language changes only on a batch of three words or more. | "Ok" or "2" from a Hindi writer was switching the replies to English. |
| 3.3 | The keyword reader says "elsewhere" for a sector number that is not served or one of a short list of nearby cities; it flags a medical question only for a medicine word together with a question; "we live in Sector 45" is not a live-in caregiver. | Each was found by a test. The last was found by checking every phrase a simulated family can say against the keyword reader: the price told was the 24-hour one. Test: `test_found_by_the_simulated_phrases_we_live_in_is_not_a_live_in_caregiver`. |
| 3.5 | A booked callback survives a hand-over. | The owner still needs to know when the family expects the call. |
| 3.2 | A message after an enquiry is closed, or after "not served", opens a new enquiry. | R25 allows one open enquiry, not one for ever. A family that moves, or writes again next month, is a new enquiry. |
| 3.9 | The measure counts a family only if it also wants an area the agency serves, and "the details they meant" is what the family said in its messages, folded in order. A simulated family answers only the latest message it was sent. | A family in Noida cannot end with a callback, so counting it would measure the dice. Folding the messages lets a family that changes its start date after booking be checked against what it last said. |
| 3.10, 3.11 | Added `GET /api/front-desk/facts` (the rate card's lines, office hours and areas, already in words). The demo is limited to 3 simulated families a sandbox, counted apart from the 5 a visitor makes. | The sandbox chat shows the invented prices beside a new family's chat, so a price told can be checked by eye, and the page formats none of them (R14). A button a stranger can press needs a limit (R13). |
| 3.10 | Both closing actions ask first, in a dialog. The filled button is the first action the API lists for the selected enquiry; with none, the demo button. | Closing cannot be taken back here, and `DESIGN.md` asks for a dialog then. Same rule as the console, so the two screens behave alike. |
| 3.10 | Three wordings changed after reading the screenshots: a closed enquiry says "Not known", "Not told" and "Not booked" without "yet", and its area, when it ended as not served, says "Outside the areas served"; the question before closing mentions a callback time only when one is held or on offer; the refusal to add a sixth family is shown under that button, not under the message field. | "Yet" promises more is coming, and a closed enquiry promises nothing. On a phone the refusal appeared a full screen below the button that was pressed. Both are now rules in `DESIGN.md`. |
| Check 97 | The browser test's conversation is three exchanges, not five: the first message also gives the caregiver preference. | A browser started on the owner's laptop lasts thirty seconds, and each answer waits three seconds for a follow-up message. The five-exchange version is covered without a browser by the turn tests. |
| 3.9, I12 | "A case opened in the same step" is checked by the case the hand-over names, not by looking for a case step with the same time. | **Found by the simulator** (seed 62, about one run in a hundred with three workers). An idle worker moves a hand-set clock on to the next timer while another worker is in the middle of a step, so two steps written in one transaction can carry different times. The product was right; the rule was wrong. Test: `test_found_by_the_simulator_the_hand_over_rule_does_not_compare_clocks`. |
