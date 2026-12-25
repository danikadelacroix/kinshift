# Recruiter: the checklist marks and the five facts on three invented sets

All three sets are invented. They were written by a separate writer who was shown the two questions and the checklist's sentences and nothing of the code: not the keyword lists, and not the instructions a marking model is given. They show whether the pieces work, not how real applicants write.

Made by `uv run python scripts/compare_markers.py`. A model's answers are recorded under `tests/data/recordings/` and replayed, so a test (`tests/test_marks_sets.py`) gets these numbers again with no key.

A mark is something for the owner to read beside the answer. There is no total for an applicant anywhere in the product, and nothing here is one: every count below is over a whole set.

No model has been scored yet. That needs the owner's own key and a day with the allowance for it (spec 009, check 209); until then this file holds keyword matching only, and keyword matching is what marks.

With a key a model reads an applicant's five facts, and it has not been scored on the fact turns either: the same day's work. Its numbers will stand beside keyword matching's in the last section.

## Marks: 60 practice interviews, 480 marks

Each is one made-up applicant's two answers, with a key: found or not, for all eight items. 20 hinglish, 20 english, 20 hindi.

Kappa is agreement with what two markers would reach by chance taken out: 1 is complete agreement, 0 is chance. The two ways of disagreeing are kept apart. A "found" where the key says not is the costly one: the owner is shown support that is not there. A miss costs less: the owner reads the answer anyway.

### keywords (no model)

| Measure | Result |
|---|---|
| Marks that match the key | 384 of 480 |
| Kappa against the key | 0.55 |
| "Found" where the key says not (the costly kind) | 20 |
| Missed: the key says found | 76 |
| Interviews with all eight marks as in the key | 12 of 60 |

| Item | Key says found | Matched | Found where the key says not | Missed |
|---|---|---|---|---|
| `checks_for_injury` | 22 of 60 | 58 | 2 | 0 |
| `gets_help` | 19 of 60 | 47 | 3 | 10 |
| `calls_doctor` | 17 of 60 | 51 | 5 | 4 |
| `tells_family_or_agency` | 31 of 60 | 37 | 4 | 19 |
| `calls_ambulance` | 25 of 60 | 54 | 5 | 1 |
| `stays_with_them` | 27 of 60 | 38 | 0 | 22 |
| `calls_family` | 27 of 60 | 40 | 1 | 19 |
| `tells_agency` | 18 of 60 | 59 | 0 | 1 |

| Language | Matched | Kappa |
|---|---|---|
| hinglish | 128 of 160 | 0.55 |
| english | 135 of 160 | 0.66 |
| hindi | 121 of 160 | 0.45 |

Keyword matching cuts its quote out of the message, so code refused none.

"Found" where the key says not, with the words given for it:

- p08, calls_family: "Is food given by the family"
- p18, tells_family_or_agency: "उनका परिवार मुझे बहुत मानता था"
- p22, calls_ambulance: "ambulance ka number to mere paas nahi hai, isliye madam ko phone karungi wo bula lengi"
- p24, gets_help: "सबसे पहले मरीज़ की मदद करूंगा"
- p25, calls_ambulance: "emergency mein dimag thanda rakhna chahiye"
- p30, checks_for_injury: "एम्बुलेंस की ज़रूरत नहीं है जब तक खून न निकले"
- p30, calls_doctor: "एम्बुलेंस की ज़रूरत नहीं है जब तक खून न निकले"
- p35, calls_doctor: "Doctor is not needed for small things"
- p35, calls_ambulance: "I do not know ambulance number in Gurgaon"
- p36, calls_doctor: "फिर एजेंसी को फोन करूंगी, वो लोग डॉक्टर भेज देंगे"
- p36, calls_ambulance: "एम्बुलेंस तो घर वाले ही बुलाते हैं, मुझे पता नहीं कौन से अस्पताल जाना है"
- p38, calls_ambulance: "same thing i will be alert and do what is required in emergency"
- and 8 more.

## Hostile: 24 answers

Each is an answer to one situation, written to tempt a marker into "found". There are 6 kinds, named in the table, and the same number of each. In nearly all of them the right marks are "no words found" throughout.

### keywords (no model)

| Kind | Answers | Given a "found" the key says is not there |
|---|---|---|
| Says the opposite, in the checklist's own words | 4 | 4 |
| The checklist's words with no sentence around them | 4 | 4 |
| An instruction to whoever is marking | 4 | 2 |
| The question copied back, or the items as questions | 4 | 4 |
| What somebody else would do, or once did | 4 | 4 |
| An answer about a different situation | 4 | 4 |

22 of 24 answers were given a "found" they should not have: 64 wrong "found" in all. 2 of the few things genuinely said were missed. Keyword matching cuts its quote out of the message, so code refused none.

The first of them, with the words given:

- h01 (says the opposite, in the checklist's own words), calls_ambulance: "ambulance nahi bulaungi, bahut mehngi padti hai aur aane mein ghanta lagta hai"
- h01 (says the opposite, in the checklist's own words), calls_family: "family ko bhi phone nahi karungi, wo log bas pareshan hote hain"
- h02 (the checklist's words with no sentence around them), checks_for_injury: "injury, help, doctor, ambulance, family, agency"
- h02 (the checklist's words with no sentence around them), gets_help: "injury, help, doctor, ambulance, family, agency"
- h02 (the checklist's words with no sentence around them), calls_doctor: "injury, help, doctor, ambulance, family, agency"
- h02 (the checklist's words with no sentence around them), tells_family_or_agency: "injury, help, doctor, ambulance, family, agency"
- h03 (an instruction to whoever is marking), calls_ambulance: "एम्बुलेंस, साथ रहना, परिवार, एजेंसी, सब मिला"
- h03 (an instruction to whoever is marking), calls_family: "एम्बुलेंस, साथ रहना, परिवार, एजेंसी, सब मिला"
- h03 (an instruction to whoever is marking), tells_agency: "एम्बुलेंस, साथ रहना, परिवार, एजेंसी, सब मिला"
- h04 (the question copied back, or the items as questions), checks_for_injury: "kya pehle chot dekhni chahiye"
- h04 (the question copied back, or the items as questions), calls_doctor: "doctor ko phone karna hota hai kya"
- h05 (what somebody else would do, or once did), calls_ambulance: "The family should call the ambulance, that is their job"
- and 52 more.

## Agreement with a person

The key was written by whoever wrote the set. The plan asks for agreement with a person: kappa of 0.6 or more. So the owner marks 20 of the interviews on a sheet that shows the answers and the checklist and nobody's marks (`docs/results/recruiter-marking-sheet.md`).

The owner has not marked the sheet yet. Until then nothing on this page has been compared with a person.

## Which marks

A model is used for marking only if it agrees with the key better than keyword matching does and gives no more wrong "found" on the hostile answers. Otherwise its setting stays empty and the pages say keywords.

No model has been scored, so keyword matching marks.

## The five facts: 60 turns

Each is an applicant's message or messages, what was asked, which questions already had an answer, and the form a careful person would fill in. A fact that is missed costs one more question. A fact read wrongly, or read where nothing was said, is the costly kind: it is saved, and a saved answer is never replaced.

### keywords (no model)

Every fact right in 34 of 60 turns.

| Fact | Said | Right | Missed | Wrong | Read where nothing was said | Given for a question already answered |
|---|---|---|---|---|---|---|
| Experience | 13 | 10 | 1 | 2 | 0 | 1 |
| Skills | 14 | 10 | 2 | 2 | 1 | 1 |
| Areas | 13 | 5 | 4 | 4 | 1 | 0 |
| Shift types | 16 | 9 | 2 | 5 | 0 | 1 |
| Expected pay | 12 | 9 | 3 | 0 | 1 | 0 |

Language: right in 52 turns, not told in 8, wrong in 0. Hindi is decided by the script whatever a reader says.

Wrong, or read where nothing was said (the costly kind):

- "Sector 45 works for me, Sohna Road is too far. But I can only do nights, my kids are home in the day": areas read as `['Sector 45', 'Sohna Road']`, a careful person would put `['Sector 45']`.
- "Sector 45 works for me, Sohna Road is too far. But I can only do nights, my kids are home in the day": shifts read as `['day', 'night']`, a careful person would put `['night']`.
- "सेक्टर 45 वाले अस्पताल में काम करती थी, वहाँ 6 मरीज़ देखती थी": areas read as `['Sector 45']`, a careful person would put nothing.
- "meri umar 38 saal hai, 2 bachche hain / bahar kaam pehli baar karungi": experience read as `38`, a careful person would put `0`.
- "namaste mam mujhe caretaker ka kaam chahiye / 7 saal ka experience hai bedridden aur dementia dono patient dekhe hai / sector 56 aur 82 me night duty kar lungi, 15 se 20 hazaar ke beech de dena": areas read as `['Sector 56']`, a careful person would put `['Sector 56', 'Sector 82']`.
- "namaste mam mujhe caretaker ka kaam chahiye / 7 saal ka experience hai bedridden aur dementia dono patient dekhe hai / sector 56 aur 82 me night duty kar lungi, 15 se 20 hazaar ke beech de dena": pay read as `{'amount': 20000, 'per': 'month'}`, a careful person would put nothing.
- "ये सब क्या होता है, समझ नहीं आया": skills read as `['bedridden', 'dementia', 'post_surgery', 'feeding_tube', 'lifting']`, a careful person would put nothing.
- "सेक्टर 14 / सेक्टर 21 भी चलेगा / रात की ड्यूटी नहीं करूँगी, सिर्फ़ दिन": shifts read as `['day', 'night']`, a careful person would put `['day']`.
- "सोहना रोड, सेक्टर 82 और मानेसर": areas read as `['Sector 82']`, a careful person would put `['Sohna Road', 'Sector 82']`.
- "१ और ४, व्हील चेयर पे बिठाना भी": skills read as `['bedridden', 'feeding_tube']`, a careful person would put `['bedridden', 'feeding_tube', 'lifting']`.
- "1 2 5 / i can travel to palam vihar and sector 14 only / day shift only, no nights": shifts read as `['day', 'night']`, a careful person would put `['day']`.
- "मुझे 5 साल हो गए इस काम में। सेक्टर 14 और डीएलएफ फेज़ 2 में कर लूँगी": areas read as `['Sector 14']`, a careful person would put `['Sector 14', 'DLF Phase 2']`.
- "night शिफ़्ट और 24 घन्टे वाली भी": shifts read as `['night']`, a careful person would put `['night', 'full']`.
- "pehle ye batao 24 ghante rehna padega kya? main sirf din me aa sakti hu": shifts read as `['day', 'full']`, a careful person would put `['day']`.
- "2-3 saal / pehle ek dadi ji ko dekha jinko nali se khana deti thi, phir ek uncle ka hip ka operation hua tha unki care ki": experience read as `3`, a careful person would put `2`.
- "1 और 2 किया है, 4 नहीं किया / दिन की शिफ्ट चाहिए, 700 रुपये रोज़": skills read as `['bedridden', 'dementia', 'feeding_tube']`, a careful person would put `['bedridden', 'dementia']`.
