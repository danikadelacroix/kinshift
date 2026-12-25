# Recruiter: simulation results

Run on 24 Dec 2026: 300 simulated agencies (seeds 1000 to 1299), each with 10 simulated applicants, three workers, in 266 seconds.

Everything here is simulated. The applicants are made up and their habits are drawn
from a seed: their five facts, how they answer, whether they send an identity number
nobody asked for, and whether they stop part-way. Each simulated message carries
what it means, so no reader, keyword or model, read anything: these numbers measure
the steps the recruiter takes, not how well it reads. How well answers are read and
marked is measured on written answers, in `recruiter-marks.md`.

A finished interview's two "what would you do if" answers are held against the
agency's checklist by keyword matching, with no model call (spec 009). The simulated
applicants say one of a few fixed sentences, so the marks below say that the marking
ran for every one of them, not that it marks well.

| Measure | Result |
|---|---|
| Runs that broke a rule (I1 to I6, I8 to I21) | 0 of 300 |
| Applicants who wrote in | 3000 |
| Applications opened | 3000 |
| Messages an identity number was taken out of before anything was saved | 546 |
| Questions asked a second time | 1108 |
| ... and saved as "not answered" after the second | 362 |
| Applicants who answer every question, the second time if not the first | 2308 |
| ... and of those, interviews that finished with exactly the five facts they meant | 2308 (100.0%) |
| Messages such an applicant sent to finish: median, fewest, most | 8, 3, 11 |
| Finished interviews, and how many of them were held against the checklist | 2693, 2693 |
| Marks made for an answered situation, and how many of them were "found" | 20768, 10360 |
| Model calls made to mark | 0 |

How each application stood at the end of the run:

| Ended as | Applicants |
|---|---|
| Interview finished, waiting for the owner | 2693 |
| Still being interviewed (the applicant stopped answering) | 307 |
