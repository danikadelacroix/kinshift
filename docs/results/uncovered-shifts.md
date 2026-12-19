# Why fillable shifts went uncovered

Checked on 19 Dec 2026 with `uv run python scripts/explain_misses.py --runs 300`
(seeds 1000 to 1299, the first 300 of the 2,000 in `simulation.md`).

The simulation counts a shift as "fillable" when at least one caregiver who
could be asked would have said yes. In the 2,000-run result, 621 fillable shifts
(7.3%) still ended with the owner being told. This sample holds 83 of them. It
is a sample, not all 621, and like everything here it is simulated behaviour.

| What happened | Shifts | Share | Verdict |
|---|---|---|---|
| Filled once; the replacement then did not turn up or cancelled, and the second search could not ask anyone from the first. A willing caregiver had been told "this shift is filled" and was never asked again. | about 30 | 36% | A limit of the design. Spec 001, amendment H1, says people asked in the first search are not asked again. |
| Filled once; the only willing caregiver was the replacement who then failed. Nobody else would have said yes. | about 20 | 24% | Not really fillable. The measure counts the person who was tried and failed. |
| Never filled; the willing caregiver was asked, but their yes had not arrived when the search ended. | 33 | 40% | The rules working as written. See below. |

The third row has two causes that this script does not separate:

- The simulator makes one reply in ten arrive six times later than usual (up to
  90 minutes), on purpose, to test late replies. A search lasts 45 minutes.
- A search stops at the shift's start, and a caregiver may cancel as late as ten
  minutes before it, while replies take 1 to 15 minutes. A no-show search lasts
  30 minutes, and its third wave goes out at minute 20.

## What this means

- No bug was found: nothing here breaks a rule in spec 002, section 3.5.
- The 92.7% figure is too harsh by roughly a quarter of the misses, because of
  the second row. The measure should not count a caregiver who was confirmed
  and then failed.
- The first row is worth fixing in the product: when a replacement is lost, ask
  again the people whose offers were withdrawn only because someone else was
  faster. That needs a spec amendment and a failing test first.

Neither change has been made. Both are proposed for week 5.
