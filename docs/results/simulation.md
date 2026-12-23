# Simulation results

Run on 22 Dec 2026: 2000 simulated agencies (seeds 1000 to 2999), 24000 shifts, 648175 timeline events, in 650 seconds.

Everything here is simulated. The caregivers are made up, their habits are drawn from
a seed, and no model read any message. The numbers show how the system behaves under
its own rules, not how real caregivers behave.

| Measure | Result |
|---|---|
| Runs that broke a rule (spec 002, section 3.5) | 0 of 2000 |
| Shifts that needed cover | 10778 |
| ... that ended with a caregiver | 8098 (75.1%) |
| ... where, in the last search, someone askable would have said yes | 8352 |
| ... and of those, how many were covered | 8047 (96.3%) |
| Time from search start to confirmation, median | 7 min |
| Time to confirmation, 90th percentile | 14 min |
| Duplicate deliveries injected and ignored | 15917 |

Final state of every shift: 21320 completed, 2680 escalated.

## Earlier runs

**14 Dec 2026**, before the agent asked anyone a second time (spec 002): 2000
agencies, seeds 1000 to 2999, 0 runs broke a rule.

| Measure | Result |
|---|---|
| Shifts that needed cover | 10778 |
| ... that ended with a caregiver | 7965 (73.9%) |
| ... where someone askable would have said yes, in any search | 8534 |
| ... and of those, how many were covered | 7913 (92.7%) |
| Time from search start to confirmation, median | 7 min |
| Time to confirmation, 90th percentile | 14 min |

Two things changed on 22 Dec 2026 (spec 004), and they must not be confused:

- **What the agent does.** When a replacement is lost, people who never got to
  answer the first time are asked again. Only the "ended with a caregiver" row
  measures this fairly, because its meaning has not changed.
- **How "fillable" is counted.** It used to count a shift if someone in any of
  its searches would have said yes. That counted the replacement who said yes
  and was then lost. It now looks only at the shift's last search. The two
  "askable" rows above are therefore not comparable with the new ones.
