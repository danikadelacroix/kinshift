# Care coordinator: simulation results

Run on 26 Dec 2026: 300 simulated agencies (seeds 1000 to 1299), each asking its caregivers how every completed visit went, with the clients' families writing in and a simulated owner dealing with the care cases, three workers, in 204 seconds.

Everything here is simulated. The caregivers and families are made up and their
habits are drawn from a seed: who answers, who answers late, who stops halfway, and
in whose report a problem is planted. Each simulated message carries what it means,
so no reader read anything: these numbers measure the steps the coordinator takes,
not how well it reads. A typed answer is read by counting and matching words, and
how well that reads is not measured here (spec 011 scores it on written reports).

A planted problem's words are one of a few fixed sentences. "Reached the owner"
means those words are on a case for the owner, character for character.

Since spec 011 a family is also sent a note after each completed visit and asked,
once a week, how the care has been. A week in these runs is one day, so that two
days hold two questions. Simulated families thank us for a note, answer the
weekly question in one of four ways or not at all, and each of their messages
carries what it means. How well typed words are read is in
`coordinator-readers.md`, not here.

These runs use three workers, so that the owner, the caregivers and the families
really do act at the same moment. Who goes first at such a moment is the machine's,
not the seed's, so two runs of the same code differ by a few in the lines about
visits and reports (on 26 Dec 2026, 16 to 20 of the 300 agencies against a run with
one worker). No rule may break in any of them. The comparison that must be exact is
made with one worker: with notes and the weekly question on and off, every agency's
report numbers are the same (spec 011, section 7).

| Measure | Result |
|---|---|
| Runs that broke a rule (I1 to I6, I8 to I31) | 0 of 300 |
| Model calls made | 0 |
| Visits completed | 3199 |
| Reports opened, one for each | 3199 |
| Report questions asked a second time | 239 |
| Questions saved as "not answered" (after the second asking, or at the report's closing time) | 1448 |
| Reports the dice planted a problem in | 801 |
| Planted problems the caregiver did say | 801 |
| ... and of those said, reached the owner, word for word | 801 (100.0%) |
| Planted on a caregiver who stopped answering before saying it | 0 |
| Care cases opened (from reports and from families) | 1343 |
| Families sent the one line, because the case was still open when the owner's time ran out | 294 |
| Line not sent: the case was closed first | 283 |
| Messages from clients' families | 2458 |
| Notes sent to a family after a visit | 2605 |
| ... that say the caregiver told us the visit went as usual | 531 |
| ... that say only who came and when | 2074 |
| Notes that waited for a care case | 621 |
| Notes moved to six in the morning by quiet hours | 32 |
| Note not sent: the owner has spoken to the family | 413 |
| Weekly questions asked | 2762 |
| ... asked a second time | 278 |
| Week not asked: a care case for the client was open | 437 |
| Week not asked: no completed visit in the week | 401 |
| Thank-yous kept, with nothing sent and no case | 682 |
| What a family wrote that should reach the owner | 1651 |
| ... and did, word for word | 1651 (100.0%) |

The product plan's measure for this agent is the planted problems line: every one
that was said must reach the owner.

How each report stood at the end of the run:

| Ended as | Reports |
|---|---|
| Finished, every question answered | 1725 |
| Passed to the owner | 801 |
| Finished, some questions not answered | 406 |
| Closed with nothing answered | 267 |

How each care case stood at the end of the run:

| Ended as | Cases |
|---|---|
| The owner has spoken to the family | 640 |
| The owner found that nothing was wrong | 452 |
| Still open at the end of the run | 251 |

What became of each note that waited for a care case:

| Ended as | Notes |
|---|---|
| Not sent: the owner has spoken to the family | 259 |
| Sent once the case was closed | 181 |
| Still held at the end of the run | 181 |

How each weekly question that was asked ended:

| Ended as | Questions |
|---|---|
| Answered: fine | 1435 |
| Not answered | 714 |
| Answered in their own words, to the owner | 349 |
| A problem or a complaint, to the owner | 264 |

What became of each message from a client's family:

| What happened | Messages |
|---|---|
| Told who is booked, from the roster | 685 |
| To the owner, with their words: A client's family complained | 556 |
| Told the check-in time | 550 |
| To the owner, with their words: Answered the weekly question in their own words | 349 |
| To the owner, with their words: Asked to change a visit | 202 |
| To the owner, with their words: Asked a medical question | 198 |
| To the owner, with their words: Asked about money | 175 |
| To the owner, with their words: A client's family wrote something the coordinator does not answer | 154 |
| Told that a caregiver is being arranged | 130 |
| To the owner, with their words: Emergency wording from a client's family | 39 |
| Told that she has not checked in yet | 13 |
