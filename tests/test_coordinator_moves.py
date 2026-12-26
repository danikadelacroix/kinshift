"""Spec 010, sections 3.4 to 3.6: what code hears in a reply, and what the
coordinator does next. Nothing here touches a database: the reading rules, the
wording lists and `next_move` are plain functions.

Checks 222 to 225, 227 and 228, each as a table of cases.
"""

import pytest

from kinshift import coordinator, front_desk
from kinshift.coordinator import ALL_FINE, NOTHING, Move, Said, next_move, read_answer
from kinshift.reports import NO, NOT_ANSWERED, QUESTIONS, WRITTEN, YES, Report
from kinshift.templates import TEMPLATES

FACTS = coordinator.facts_from({"care_reports": True})


def report(asked: str | None = "usual", twice: bool = False, state: str = "open",
           case_open: bool = False, **answers: str) -> Report:
    return Report(state=state, asked=asked, asked_twice=twice, answers=answers,
                  case_open=case_open, client="Mr Sharma")


def said(question: str | None = "usual", twice: bool = False, **found: bool) -> Said:
    return Said((1,), question=question, asked_twice=twice, **found)


def move(reading: str, on: Report | None = None, heard: Said | None = None) -> Move:
    on = on or report()
    return next_move(on, reading, FACTS, heard or said(on.asked, on.asked_twice))


# --- reading an answer (section 3.5) -------------------------------------------


@pytest.mark.parametrize("reply", [
    "Haan", "haan ji", "Ji", "Yes", "yes.", "OK", "theek", "sab theek tha", "हाँ", "जी हाँ",
    "हां", "ठीक", "Haan sab theek raha ji",
])
def test_a_plain_yes_is_a_yes_word_and_five_words_or_fewer(reply: str) -> None:
    assert read_answer(reply) == YES


@pytest.mark.parametrize("reply", [
    "Nahi", "nahi ji", "ji nahi", "Na", "No", "no.", "नहीं", "जी नहीं", "ना", "kuch nahi",
    "Nothing",
])
def test_a_plain_no_is_a_no_word_and_five_words_or_fewer(reply: str) -> None:
    assert read_answer(reply) == NO


@pytest.mark.parametrize("reply", ["?", "kya", "kya?", "hmm", "", "...", "क्या"])
def test_two_words_or_fewer_with_neither_is_nothing(reply: str) -> None:
    assert read_answer(reply) == NOTHING


@pytest.mark.parametrize("reply", [
    # Check 222: "haan par" and a long reply that begins "haan" are their own words.
    "Haan par unko neend kam aayi",
    "haan lekin",
    "haan sab theek tha aaj bhi subah",   # seven words
    "yes but he was quiet",
    "theek nahi tha",                      # a yes word and a no word
    "nahi par ek baat hai",                # a "no, but" is never filed as a no
    "unhone khana der se khaya",
    "हाँ पर आज देर से उठे",
    "aaj bahut der tak baithe rahe bahar",
])
def test_everything_else_is_their_own_words(reply: str) -> None:
    assert read_answer(reply) == WRITTEN


# --- the wording lists (section 3.4) -------------------------------------------

# One sentence for each heading of the list, in each language. Written for this
# test: the list was written from the headings, never from these.
EXAMPLES = {
    "walking": ("Aaj unse chal nahi pa rahe the theek se", "He was unsteady on his feet today",
                "आज उनको चलने में दिक्कत थी"),
    "toilet": ("Subah se loose motion ho rahe hain", "She has had diarrhoea since morning",
               "सुबह से दस्त लगे हैं"),
    "skin": ("Kamar par ek ghaav dikha", "There is a new rash on her back",
             "कमर पर सूजन दिखी"),
    "weakness": ("Bahut kamzor lag rahe the", "He seemed very weak and dizzy",
                 "बहुत कमज़ोर लग रहे थे"),
    "vital_signs": ("Shaam ko bukhar tha", "She had a fever in the evening", "शाम को बुखार था"),
    "mood": ("Din bhar udaas baithe rahe", "He was upset and withdrawn all day",
             "दिन भर उदास बैठे रहे"),
    "appetite": ("Dopahar ka khana nahi khaya", "She did not eat her lunch",
                 "दोपहर का खाना नहीं खाया"),
    "sleep": ("Raat bhar neend nahi aayi unko", "He could not sleep at night",
              "रात भर नींद नहीं आई"),
    "speech": ("Theek se bol nahi pa rahe the", "Her speech was slurred",
               "ठीक से बोल नहीं पा रहे थे"),
    "confusion": ("Mujhe pehchan nahi rahe the", "He was confused and restless",
                  "बहुत बेचैन थे"),
    "pain": ("Ghutne mein dard bata rahe the", "She says her knee hurts",
             "घुटने में दर्द बता रहे थे"),
    "fall_or_injury": ("Haath par chot lag gayi", "He slipped in the bathroom",
                       "हाथ पर चोट लग गई"),
    "medicine": ("Subah ki dawai nahi di ja saki", "She missed her morning tablet",
                 "सुबह की दवा नहीं दी जा सकी"),
    "money_or_belongings": ("Almari se paise gayab hain", "Her gold chain is missing",
                            "अलमारी से पैसे गायब हैं"),
    "complaint_or_unsafe": ("Unke bete ne mujh par chillaya", "His son shouted at me",
                            "उनके बेटे ने मुझ पर चिल्लाया"),
}


def test_every_heading_of_the_list_has_its_examples() -> None:
    assert set(EXAMPLES) == set(coordinator.PROBLEMS)


@pytest.mark.parametrize("heading", list(coordinator.PROBLEMS))
@pytest.mark.parametrize("language", [0, 1, 2], ids=["hinglish", "english", "hindi"])
def test_check_228_problem_wording_is_found_for_each_heading_in_three_languages(
        heading: str, language: int) -> None:
    sentence = EXAMPLES[heading][language]
    assert heading in coordinator.problem_headings([sentence]), sentence
    assert coordinator.sounds_like_problem([sentence])


@pytest.mark.parametrize("reply", [
    "Haan", "Nahi", "haan sab theek tha", "Sab kaam ho gaye", "Yes everything was done",
    "No, nothing else", "हाँ सब ठीक रहा", "ji bilkul", "Humara din achha raha", "chota sa kaam tha",
])
def test_an_ordinary_reply_is_not_problem_wording(reply: str) -> None:
    assert coordinator.problem_headings([reply]) == []
    assert not front_desk.sounds_like_emergency([reply])


@pytest.mark.parametrize("question", QUESTIONS)
@pytest.mark.parametrize("heading", ["vital_signs", "fall_or_injury", "medicine",
                                     "money_or_belongings", "complaint_or_unsafe"])
def test_check_228_problem_wording_raises_whatever_question_is_open(
        question: str, heading: str) -> None:
    # However the reply would otherwise read: here it would be a plain yes.
    made = move(YES, report(question), said(question, problem=True))

    assert (made.kind, made.why, made.say) == ("raise", "problem", ("care_raised",))
    assert made.save == ((question, WRITTEN),), "never filed as a yes"
    assert made.family_line


@pytest.mark.parametrize("question", QUESTIONS)
def test_emergency_wording_raises_and_the_reply_is_the_112_sentence(question: str) -> None:
    made = move(NOTHING, report(question), said(question, emergency=True, problem=True))

    assert (made.kind, made.why, made.say) == ("raise", "emergency", ("desk_emergency",))
    assert made.family_line


def test_check_253_nothing_the_coordinator_says_is_on_the_problem_list() -> None:
    """Rule 60: it tells nobody what happened and never comments on health."""
    blanks = {"client": "Mrs Kapoor", "caregiver": "Neelam W.", "when": "26 Dec, 8:00 am",
              "time": "8:05 am", "arrived": "8:05 am", "left": "7:55 pm", "end": "8:00 pm"}
    sentences = [text.format(**blanks) for key, versions in TEMPLATES.items()
                 if key.startswith("care_") or key == "coordinator_will_reply"
                 for text in versions.values()]
    for asked in coordinator.DEMO_FACTS["care_questions"]:
        for language in ("english", "hinglish", "hindi"):
            sentences += [asked[language].format(**blanks), asked["again"][language]]
    # Spec 011 added the note's four sentences and the two weekly replies.
    assert len(sentences) == 3 * 18 + 18

    for sentence in sentences:
        assert coordinator.problem_headings([sentence]) == [], sentence
        assert not front_desk.sounds_like_emergency([sentence]), sentence


# --- the move (section 3.6) -----------------------------------------------------


def test_a_plain_yes_saves_and_asks_the_next_question() -> None:
    first = move(YES)
    assert (first.kind, first.save, first.ask, first.again) == (
        "ask", (("usual", YES),), "tasks", False)

    second = move(YES, report("tasks", usual=YES))
    assert (second.kind, second.save, second.ask) == ("ask", (("tasks", YES),), "more")


@pytest.mark.parametrize("question", ["usual", "tasks"])
def test_check_221_a_plain_no_to_the_first_or_second_question_raises(question: str) -> None:
    made = move(NO, report(question))

    assert (made.kind, made.why, made.save) == ("raise", "no", ((question, NO),))
    assert made.say == ("care_raised",) and made.family_line and made.ask is None


@pytest.mark.parametrize("question", QUESTIONS)
def test_check_222_their_own_words_go_to_the_owner_and_set_no_line(question: str) -> None:
    made = move(WRITTEN, report(question))

    assert (made.kind, made.why, made.save) == ("raise", "words", ((question, WRITTEN),))
    assert not made.family_line, "nothing says yet that the family should be told"


def test_check_223_a_plain_no_to_the_third_question_finishes_with_no_case() -> None:
    made = move(NO, report("more", usual=YES, tasks=YES))

    assert (made.kind, made.save, made.say) == ("finish", (("more", NO),), ("care_thanks",))
    assert made.why is None


def test_check_223_a_plain_yes_to_the_third_question_is_asked_again() -> None:
    made = move(YES, report("more", usual=YES, tasks=YES))
    assert (made.kind, made.ask, made.again, made.save) == ("ask", "more", True, ())

    # And a second bare yes is "not answered": it never said what.
    twice = move(YES, report("more", twice=True, usual=YES, tasks=YES))
    assert (twice.kind, twice.save) == ("finish", (("more", NOT_ANSWERED),))


@pytest.mark.parametrize("question,following", [("usual", "tasks"), ("tasks", "more")])
def test_check_224_nothing_in_it_is_asked_again_once_then_given_up(
        question: str, following: str) -> None:
    once = move(NOTHING, report(question))
    assert (once.kind, once.ask, once.again, once.save) == ("ask", question, True, ())

    twice = move(NOTHING, report(question, twice=True))
    assert (twice.kind, twice.save, twice.ask, twice.again) == (
        "ask", ((question, NOT_ANSWERED),), following, False)


def test_check_224_no_sequence_of_replies_asks_a_question_a_third_time() -> None:
    """Whatever is said, each question is asked at most twice and every report
    ends."""
    for replies in ([NOTHING] * 9, [YES] * 9, [NOTHING, YES] * 5, [YES, NOTHING, NOTHING] * 4):
        on, asked = report(), {"usual": 1}
        for reading in replies:
            made = move(reading, on)
            answers = {**on.answers, **dict(made.save)}
            if made.kind != "ask":
                break
            asked[made.ask] = asked.get(made.ask, 0) + 1
            on = report(made.ask, made.again, **answers)
        assert made.kind == "finish", replies
        assert max(asked.values()) <= 2, (replies, asked)
        assert set(answers) == set(QUESTIONS)


def test_check_225_a_question_that_has_an_answer_is_never_the_one_saved() -> None:
    """The move saves only the open question. With an answer already there the
    database refuses a second (`reports.save_answer`); this is the first half."""
    on = report("tasks", usual=YES)
    for reading in (YES, NO, WRITTEN, NOTHING):
        assert all(question == "tasks" for question, _ in move(reading, on).save)


def test_a_simulated_all_fine_saves_every_question_left_and_finishes() -> None:
    made = move(ALL_FINE)
    assert (made.kind, made.save) == (
        "finish", (("usual", YES), ("tasks", YES), ("more", NO)))

    later = move(ALL_FINE, report("tasks", usual=YES))
    assert later.save == (("tasks", YES), ("more", NO))


# --- a stale read (rule 3) -------------------------------------------------------


@pytest.mark.parametrize("reading", [YES, NOTHING, ALL_FINE])
def test_check_227_a_stale_batch_asks_nothing_and_gives_up_on_nothing(reading: str) -> None:
    # Read while "usual" was open; another batch has answered it since.
    made = move(reading, report("tasks", usual=YES), said("usual"))

    assert (made.kind, made.save, made.ask) == ("nothing", (), None)


def test_check_227_a_batch_read_before_the_second_asking_does_not_count_as_one() -> None:
    made = move(NOTHING, report("usual", twice=True), said("usual", twice=False))
    assert (made.kind, made.save) == ("nothing", ())

    # But an answer to the question that is still open is an answer.
    answered = move(YES, report("usual", twice=True), said("usual", twice=False))
    assert (answered.kind, answered.save, answered.ask) == ("ask", (("usual", YES),), "tasks")


@pytest.mark.parametrize("reading,found,why", [
    (NO, {}, "no"), (WRITTEN, {}, "words"), (YES, {"problem": True}, "problem"),
    (NOTHING, {"emergency": True}, "emergency"),
])
def test_check_227_what_a_stale_batch_holds_beyond_a_yes_still_reaches_the_owner(
        reading: str, found: dict, why: str) -> None:
    made = move(reading, report("tasks", usual=YES), said("usual", **found))

    assert (made.kind, made.why) == ("raise", why)
    assert made.save == (), "the question it answered has moved on"


# --- after the report (rules 1 and 2) --------------------------------------------


@pytest.mark.parametrize("reading", [YES, NO, WRITTEN, NOTHING])
def test_check_230_after_a_problem_everything_is_added_and_nothing_is_asked(
        reading: str) -> None:
    over = report(None, state="problem", case_open=True, usual=NO)

    made = move(reading, over, said(None))

    assert (made.kind, made.say, made.ask, made.save) == ("add", ("care_added",), None, ())


def test_an_emergency_written_after_the_problem_still_gets_the_112_sentence() -> None:
    over = report(None, state="problem", case_open=True, usual=NO)
    assert move(WRITTEN, over, said(None, emergency=True)).say == ("desk_emergency",)


def test_a_problem_written_after_their_own_words_starts_the_wait_for_the_familys_line() -> None:
    """A case raised by "their own words" has no timer (check 244). If what
    they add is on the lists, it is now a case the family should hear of."""
    over = report(None, state="problem", case_open=True, usual=WRITTEN)

    assert not move(WRITTEN, over, said(None)).family_line
    assert move(WRITTEN, over, said(None, problem=True)).family_line
    assert move(WRITTEN, over, said(None, emergency=True)).family_line


@pytest.mark.parametrize("state", ["problem", "finished"])
def test_a_report_that_is_over_with_no_open_case_is_not_the_coordinators(state: str) -> None:
    made = move(NO, report(None, state=state, usual=YES), said(None))
    assert made.kind == "not_ours"


# --- whose turn it is (section 3.3) ----------------------------------------------


class Message:
    def __init__(self, id: int, body: str, sim: dict | None = None) -> None:
        self.id, self.body, self.sim = id, body, sim


OFFER = coordinator.OpenItem("offer", None, None, "offer: night shift, 6 Jan, 8:00 pm")
TOMORROW = coordinator.OpenItem("own_shift", None, None, "your shift: day shift, 6 Jan, 8:00 am")
REMINDED = coordinator.OpenItem(
    "own_shift", None, None, "your shift (reminder not yet answered): day shift, 6 Jan, 8:00 am")
TAKEN = coordinator.OpenItem(
    "own_shift", None, None, "your earlier shift (being covered): day shift, 6 Jan, 8:00 am")
SEEN = coordinator.Seen(report())


def test_with_no_report_everything_is_the_shift_monitors() -> None:
    turn = coordinator.split(None, [Message(1, "Haan")], [OFFER])
    assert (turn.ours, turn.shifts) == ((), (1,))


@pytest.mark.parametrize("item", [OFFER, REMINDED, TAKEN])
def test_check_232_a_waiting_shift_question_comes_first(item) -> None:
    turn = coordinator.split(SEEN, [Message(1, "Haan")], [TOMORROW, item])
    assert (turn.ours, turn.shifts) == ((), (1,))


def test_check_232_an_offer_closed_after_the_question_was_asked_comes_first() -> None:
    newer = coordinator.Seen(report(), closed_offer_is_newer=True)
    assert coordinator.split(newer, [Message(1, "Haan")], []).ours == ()
    # An offer that closed before the coordinator asked is older than its question.
    assert coordinator.split(SEEN, [Message(1, "Haan")], []).ours == (1,)


def test_check_233_a_shift_on_the_roster_is_not_a_question() -> None:
    turn = coordinator.split(SEEN, [Message(1, "Nahi")], [TOMORROW])
    assert (turn.ours, turn.shifts, turn.shift_words) == ((1,), (), False)


@pytest.mark.parametrize("words", ["Kal nahi aa paungi", "Pahunch gayi", "Nikal rahi hoon"])
def test_check_234_words_about_a_shift_are_given_to_the_shift_monitor_too(words: str) -> None:
    turn = coordinator.split(SEEN, [Message(1, words)], [TOMORROW])
    assert (turn.ours, turn.shifts, turn.shift_words) == ((1,), (1,), True)

    heard = coordinator.hear(turn, [Message(1, words)], shift_handles=True)
    assert heard.just_shift, "nothing is left for the report once they are taken out"
    assert heard.reading == NOTHING


def test_check_234_the_nahi_in_cannot_come_is_never_a_no_to_the_report() -> None:
    messages = [Message(1, "Haan sab theek"), Message(2, "Kal nahi aa paungi")]
    turn = coordinator.split(SEEN, messages, [TOMORROW])

    heard = coordinator.hear(turn, messages, shift_handles=True)

    assert (heard.reading, heard.just_shift) == (YES, False)
    assert heard.bodies == ("Haan sab theek", "Kal nahi aa paungi"), "a case would carry both"


def test_words_the_shift_monitor_found_nothing_in_are_read_whole() -> None:
    message = Message(1, "Doctor aa gaye the dopahar mein")   # "aa gaye" is on the arrived list
    turn = coordinator.split(SEEN, [message], [])

    heard = coordinator.hear(turn, [message], shift_handles=False)

    assert (heard.reading, heard.just_shift) == (WRITTEN, False)


def test_wording_on_the_lists_is_the_coordinators_even_with_an_offer_waiting() -> None:
    turn = coordinator.split(SEEN, [Message(1, "Unko bukhar tha")], [OFFER])
    assert turn.ours == (1,)


def test_a_simulated_message_goes_where_it_is_meant() -> None:
    messages = [Message(1, "Haan, aa jaungi", {"intent": "accept", "shift_id": "x"}),
                Message(2, "Haan", {"kind": "report", "answer": YES})]

    turn = coordinator.split(SEEN, messages, [OFFER])

    assert (turn.ours, turn.shifts) == ((2,), (1,))
    assert coordinator.hear(turn, messages, shift_handles=True).reading == YES
