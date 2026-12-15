# Simulation results

Run on 14 Dec 2026: 2000 simulated agencies (seeds 1000 to 2999), 24000 shifts, 630935 timeline events, in 524 seconds.

Everything here is simulated. The caregivers are made up, their habits are drawn from
a seed, and no model read any message. The numbers show how the system behaves under
its own rules, not how real caregivers behave.

| Measure | Result |
|---|---|
| Runs that broke a rule (spec 002, section 3.5) | 0 of 2000 |
| Shifts that needed cover | 10778 |
| ... that ended with a caregiver | 7965 (73.9%) |
| ... where someone askable would have said yes | 8534 |
| ... and of those, how many were covered | 7913 (92.7%) |
| Time from search start to confirmation, median | 7 min |
| Time to confirmation, 90th percentile | 14 min |
| Duplicate deliveries injected and ignored | 15786 |

Final state of every shift: 21187 completed, 2813 escalated.

