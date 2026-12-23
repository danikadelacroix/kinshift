# Front desk: simulation results

Run on 23 Dec 2026: 300 simulated agencies (seeds 1000 to 1299), each with 12 simulated families writing in, three workers, in 182 seconds.

Everything here is simulated. The families are made up and their habits are drawn
from a seed. Each simulated message carries what it means, so no reader, keyword or
model, read anything: these numbers measure the steps the front desk takes, not how
well it reads. Reading is measured separately, on written messages (spec 006).

| Measure | Result |
|---|---|
| Runs that broke a rule (I1 to I6, I8 to I15) | 0 of 300 |
| Families who wrote in | 3600 |
| Enquiries opened | 3600 |
| Prices told, every one checked against the rate card | 3335 |
| Enquiries offered callback times more than once | 157 |
| Families who want something the agency serves, answer every question and raise nothing | 2016 |
| ... and of those, ended with a callback booked and exactly the details they gave | 2016 (100.0%) |

The product plan's target for the last line is 95%.

How each family's enquiry stood at the end of the run:

| Ended as | Families |
|---|---|
| Callback booked | 2143 |
| Closed: the area is not served | 247 |
| Handed to the owner: Asked for a different price | 232 |
| Still collecting details (the family stopped answering) | 225 |
| Handed to the owner: Emergency wording in an enquiry | 217 |
| Handed to the owner: A complaint | 213 |
| Handed to the owner: A medical question | 203 |
| Handed to the owner: A reply was still unclear after one clarifying question | 85 |
| Offered times, none picked (the family stopped answering) | 35 |
