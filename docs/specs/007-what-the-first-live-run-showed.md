# 007: What the first live run showed

Status: **approved 23 Dec 2026.**

This is the first part of week 7. The recruiter, the third agent, comes after
it in specs 008 and 009.

## 1. What it does

On 23 Dec 2026 a real model read the front desk's two scored sets for the
first time (spec 006, checks 122 and 123). It read better than keywords, and
it made three kinds of mistake that code can prevent. This spec prevents them.

1. **Nobody is turned away for a place they never named.** The model said
   "an area we do not serve" for two families who had named no place at all,
   and the desk believed it. From now on that answer needs the place beside
   it, in the family's own words, and code looks for those words.
2. **Code counts the days.** The model read "from next Monday" as a Thursday.
   A reader now says how the date was said (in so many days, on a weekday, on
   a day of a month) and code works out the date.
3. **A limit never sends a caregiver's reply to the owner.** Past a cap on
   model calls, or when the provider refuses for its own rate limit, a
   caregiver's reply got "the coordinator will reply" and a case. Keywords
   read it now, at once, as they already do for the front desk.

Each of the three is the same idea, from the week 6 debrief, section 5.18:
**what code can see for certain, code decides.**

## 2. Rules it must never break

Rules R1 to R34 still apply. Four are added.

- R35. Nobody is told "we do not serve your area" unless a place is in their
  own message, word for word, and code finds no served area in it.
- R36. Only values that code knows are saved (spec 006, check 123). The place
  a family typed is used for that one check and then dropped: it is not saved,
  not put on the timeline and not sent to anyone.
- R37. A date that can be counted from today is counted by code, on the
  agency's own clock. A reader never has to do that sum.
- R38. A limit on model calls, ours or the provider's, is not by itself a
  reason to give a message to a person. A failure still is (spec 001, H3).

## 3. Behaviour

### 3.1 "Not served" needs the place

The form a reader fills in gains one field.

- `"place"`: when `"area"` is `"elsewhere"`, the name of the place exactly as
  the family wrote it.

Code believes "elsewhere" only when all three hold:

1. `place` is there, and is at least two characters.
2. Those words are in the family's messages for this turn. Capitals, spacing
   and punctuation do not matter; the letters do.
3. Code's own area matching (the one keywords use: "sec 45" for "Sector 45")
   finds no served area in those words.

If any of the three fails, the reading of the area is dropped. Nothing is
learned about the area, so the desk does what it does when an area is
missing: it asks for it. If it had just asked and still learns nothing, that
is the ordinary "still unclear after one more question" and a person takes
over (spec 005, section 3.3).

The keyword reader and the simulator already say "elsewhere" only for a place
they wrote or saw. They now give that place too, and pass the same check.

A model that was told nothing about `place` (every recording made before this
spec) gives none. So with those recordings no family is turned away at all:
the two wrong ones are asked for their area, which is right, and a family that
truly named Noida is asked once more and then reaches a person, which is
slower than before and still safe. Section 3.4 closes that gap.

### 3.2 Code counts the days

`"start"` may now be any of these. Code turns each into a date, counted from
today on the agency's clock.

| What the reader gives | What they said | The date |
|---|---|---|
| `{"days": 3}` | "aaj se" is 0, "kal se" is 1, "parso" is 2, "in three days" is 3 | Today plus that many days |
| `{"weekday": "monday"}` | "Monday se", "from next Monday", "is Shukravar se" | The first such day after today. Said on a Monday, "Monday" is a week away |
| `{"day": 12, "month": 1}` | "12 January se", "1st February" | The next such date, from today on |
| `{"day": 10}` | "10 tareekh se" | The next 10th, from today on |
| `"2026-01-12"` | (anything) | That date, as before |

The last line stays because keywords, the simulator and older recordings
give a full date, and code wrote two of those three.

Every date must still be from today to 60 days ahead (spec 005). Anything
else is dropped and the desk asks: `{"days": -1}`, `{"days": 400}`, a weekday
that is not one, 31 February, two shapes at once, a number written as
anything but digits.

The model reader's instructions change to ask for these shapes and to say:
do not work a date out yourself. "Kal" can mean yesterday or tomorrow, and
that is for the reader to judge from the sentence. How many days tomorrow is
from today is not.

### 3.3 A limit never sends a caregiver's reply to the owner

*Decided by the owner on 23 Dec 2026. This replaces check 13 of spec 001 and,
for caregivers, the "provider's limit" row of spec 006, section 7.*

When a caregiver's typed reply is due to be read by a model and

- the sandbox's cap is spent, or
- the site's cap for the day is spent, or
- the provider refuses the call for its rate limit (HTTP 429),

then the keyword reader reads the same messages at once. No model call is
made or made again, no job is retried, and no case is opened because of the
limit. The timeline says once which limit it was (`model.limit_reached`, the
same step and sentences as the front desk's). What happens next is whatever
the reply means: a "Haan" to an open offer confirms the shift.

A reply that keywords cannot read is "unclear", as it always was: one
clarifying question, then a person. A reader that fails for any other reason
is still tried again and then given to a person (spec 001, H3).

Keywords are a weaker reader. In particular they take "I can't come" to be
about the caregiver's first shift (week 6 debrief, weakness 12). That errs
toward the owner, so it is accepted here.

### 3.4 Recording again

A recording belongs to its prompt, so changing the reader's instructions
(3.1 and 3.2) means the 95 readings are asked again with a key. On the free
plan that is one day's allowance for the reading model.

- The code for 3.1 and 3.2 is built and tested against scripted readers
  first. The instructions do not change until the day the recording is made,
  so the tests that replay the recording never fail in between.
- **In between, the model's published score goes down, and the sheet says
  why.** The old recording was never asked for a place, so every "elsewhere"
  in it is now dropped, the right ones with the wrong. The score sheet gains
  one count for each reader: how many times it said "somewhere else" without
  giving the place, so the desk asked for the area instead. That line stays
  for good: it is how often R35 costs a family a question.
- One live call is made before the long recording (the lesson of 23 Dec).
- On that day these lines of the reader's instructions replace the two there
  now, and nothing else in them changes:

  ```
  - "area": the number of their area on the list, or "elsewhere" if they name a place not on it
  - "place": only with "elsewhere": the name of that place, copied exactly as they wrote it
  - "start": when care should begin. Say how they said it; never work out a date yourself:
      {"days": 1} for today (0), tomorrow (1), the day after (2), or "in N days"
      {"weekday": "monday"} for a day of the week they named, in English
      {"day": 12} or {"day": 12, "month": 1} for a day of the month, as numbers
      "YYYY-MM-DD" only if they wrote the full date themselves
  ```
- The new recording replaces the old one. The results file then shows the
  new scores, and the debrief says what moved.
- **If the model reads worse with the new form** (fewer of the 61 messages
  with every field right, or more of the costly kind), the instructions go
  back to what they were and the old recording is kept. The code keeps
  accepting the new shapes, which costs nothing. A prompt change has to earn
  its place on the scored set.

## 4. Acceptance checks

"Not served" needs the place:

133. A form that says "elsewhere" with no place turns nobody away: no area is
     learned and the desk asks for the area.
134. A form that says "elsewhere" with a place that is not in the family's
     messages turns nobody away.
135. A form that says "elsewhere" with a place in which code finds a served
     area ("sec 45") turns nobody away.
136. A family that does name a place nobody serves is still told so, once,
     and the enquiry is closed as not served: with the keyword reader, with a
     scripted reader, and for a simulated family. Capitals and spacing in the
     place do not matter.
137. The place is not saved, not on the timeline and not in any message sent.
138. Over the whole reading set, and for every reader there is (keywords, and
     each recorded model): no message whose careful reading holds no
     "elsewhere" ends in "we do not serve your area".

Code counts the days:

139. `{"days": n}` is today plus n days for 0 to 60, and is dropped otherwise.
140. `{"weekday": ...}` is the first such day after today, a week away when
     today is that day. Hindi names in Latin letters count ("somvar").
141. `{"day": d}` and `{"day": d, "month": m}` are the next such date from
     today on. A date that does not exist, or is more than 60 days away, is
     dropped.
142. A full date is still accepted, and a form that gives a shape code does
     not know reads as no start date.
143. Today is the agency's clock's today, not the laptop's: the same form
     gives a different date in a sandbox whose clock has been moved.

A limit and a caregiver (decided; replaces check 13):

144. Past the sandbox's cap, a caregiver's typed "Haan" to an open offer
     confirms the shift. No model call is made and no case is opened.
145. The same when the site's daily cap is spent, and when the provider
     refuses with 429. The model is asked once, not again.
146. The timeline says which limit it was, once for each kind.
147. A reader that fails for another reason is still tried again, and a
     simulated reply still costs no call.

With a key (measured, not promised):

148. The score sheet counts, for each reader, the times it said "somewhere
     else" with no place. The two sets are recorded again with the new
     instructions, after one live call. The results file is regenerated and
     a test checks it against a replay. The debrief gives the model's scores
     before and after, date by date.
149. The rule of section 3.4 is applied: if the new form reads worse, the
     instructions are taken back, and the spec says so in its amendments.

Nothing else moves:

150. With the app stopped, 300 simulated agencies of each kind (shifts, and
     the front desk's families) break no rule, and the front desk's counts
     are the same as before, number for number.

## 5. Out of scope

- Saving the place a family named, for the owner. It is free text from a
  stranger; showing it needs its own decision.
- Dates the form cannot hold: "the Monday after next", "month end", "after
  Diwali". They are left out and the desk asks.
- Growing the code's emergency list (week 6 debrief, weakness 1). Still the
  owner's decision.
- The browser checks 130 and 131 of spec 006, and the caregivers' 42 sample
  replies. They need the same daily allowance and come after the recording.
- The recruiter (spec 008).

## 6. Decisions, and what was turned down

**Why not let code find the date itself?** Code can see "Monday" in a
message. It cannot see that Monday is the start: "Monday ko discharge hoga,
uske agle din se chahiye" names Monday and means Tuesday. Reading what a
sentence means is the model's half. Counting is code's half. So the model
says "a weekday: Tuesday" and code finds the date.

**Why not just tell the model to count more carefully?** A prompt is a
request. The count is something code never gets wrong, so there is nothing
to ask for.

**Why not also drop a date that disagrees with a weekday in the message?**
It would have caught "next Monday" read as a Thursday with no new recording.
It would also drop the right date for "Monday ko discharge, uske agle din
se", and that family would be asked again for something they had said
clearly. With the new shapes a weekday never reaches the model's arithmetic,
so the check would guard a path that is no longer used.

**Why does "elsewhere" need the family's own words, and not just any place
name?** Because the mistake was a model saying a thing nobody wrote. Code
cannot know what a message means, but it can know whether a word is in it.
A place that is in the message cannot have been invented.

**What this costs.** A model that writes the place in other letters than the
family used ("Noida" for "नोएडा") fails the check, and that family is asked
again and then reaches a person. That is slower for them. It is the side
this spec chooses to err on, and the scored set has such a message, so the
new recording will show how often it happens.

**Why keywords at a limit, and not a case for the owner?** With no key the
live site reads every caregiver's reply by keywords today. A limit should
make the product behave as it does with no key, not worse than that.

## 7. Amendments made while building

| Section | What changed | Why |
|---|---|---|
| 3.1 | The check lives in `interpreter.check_form`, which is now given the messages the form was read from. Every caller has to pass them: a reader's form, and the simulator's own meaning. | One place, so no path can believe "elsewhere" without looking. |
| 3.1 | A checked form also says when a reader's "elsewhere" was not believed (`unplaced`). Nothing acts on it; the score sheet counts it. | Check 148 needs the count, and the checked form is the only thing the sheet sees. |
| 3.1 | R36, made exact: the place is not saved as a detail, not in any decision's step and not in any reply. The family's own message is still shown on the timeline word for word, as every message is. | The first test for check 137 failed on the family's own message. That is not the place being saved; it is their message. |
| 3.1 | The keyword reader gives the place in the letters the family used. It reads "सेक्टर 99" by turning the word into "sector" first, so the place it saw had to be found again in the message as written. | A deliberate break showed it: with the Latin spelling handed back, a family who wrote in Hindi was asked for their area instead of being told it is not served. |
| 3.2 | A shape is exactly one of `days`, `weekday`, `day`, or `day` with `month`. Any other name beside them drops the whole start. | "Two shapes at once" is the case the spec names; an unknown name beside a known one is the same doubt. |
| 3.2 | A weekday is an English name or one of the Hindi names in Latin letters that the keyword reader already knows. Three-letter short forms are not accepted. | The instructions ask for the English name. A short list is easier to be sure of. |
| 3.4 | With the code in and the old recording still there, the model's sheet reads: every field right in 53 of 61 (was 55), area 13 of 16 (was 16). Five messages are listed as "somewhere else, with no place": the two families wrongly turned away on 23 Dec, and three who did name a place nobody serves ("Noida mein", "Dwarka, Delhi", "नोएडा में"). | As section 3.4 said: the old recording was never asked for the place. The new recording should bring the three back and leave the two asked. |
