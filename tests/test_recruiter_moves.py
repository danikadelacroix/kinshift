"""Spec 008, section 3.5: what the recruiter does next, as a table of cases.

`recruiter.next_move` is plain code with no database in it: the application as
it stands, the checked form and what was said go in, one move comes out.
Checks 163, 165 to 167 and 173.
"""

from dataclasses import replace
from typing import Any

import pytest

from kinshift import recruiter
from kinshift.applications import FACTS as FACT_QUESTIONS
from kinshift.applications import QUESTIONS, Answer, Application
from kinshift.interpreter import NO_FACTS, ApplicantForm
from kinshift.recruiter import Move, Said, next_move

FACTS = recruiter.facts_from(recruiter.DEMO_FACTS | {"areas_served": ["Sector 21", "Sector 45"]})
VALUES: dict[str, Any] = {
    "experience": 5, "skills": ["bedridden"], "areas": ["Sector 45"], "shifts": ["night"],
    "pay": {"amount": 15000, "per": "month"},
}
IDS = (41, 42)


def have(*settled: str, asked: str | None = None, twice: bool = False,
         stage: str = "interviewing", warned: bool = False,
         not_answered: tuple[str, ...] = ()) -> Application:
    """An application with these questions answered, and this one open."""
    answers = {question: Answer(True, VALUES.get(question), (7,)) for question in settled}
    answers |= {question: Answer(False) for question in not_answered}
    return Application(stage=stage, answers=answers, asked=asked, asked_twice=twice,
                       warned=warned)


def form(*questions: str, **facts: Any) -> ApplicantForm:
    return ApplicantForm(facts={**{question: VALUES[question] for question in questions},
                                **facts})


def move(application: Application | None, read: ApplicantForm = NO_FACTS, *, words: int = 2,
         masked: bool = False, stale: bool = False) -> Move:
    return next_move(application, read, FACTS, Said(IDS, words, masked), stale=stale)


def state(made: Move) -> tuple:
    return made.application.stage, made.application.asked, made.application.asked_twice


# --- rule 1: the interview is over ---------------------------------------------------


@pytest.mark.parametrize("stage", ["ready", "shortlisted", "closed"])
def test_check_173_rule_1_after_the_interview_a_message_is_only_received(stage: str) -> None:
    over = have(*QUESTIONS, stage=stage)

    made = move(over, form("experience", "pay"), words=12, masked=True)

    assert made.kind == "received"
    assert made.say == ("recruit_received",) and made.once
    assert made.application == over, "nothing is asked, saved or changed"
    assert made.learned == {} and made.gave_up is None


def test_check_173_rule_1_wins_over_an_open_question() -> None:
    """Shortlisted by the owner part-way through: the interview stops there."""
    stopped = have("experience", stage="shortlisted")

    made = move(stopped, form("skills"))

    assert made.kind == "received" and made.learned == {}
    assert made.application == stopped


# --- rule 2: no application yet ------------------------------------------------------


def test_check_173_rule_2_a_first_message_opens_greets_and_asks() -> None:
    made = move(None)

    assert made.kind == "ask" and made.opened
    assert made.say == ("recruit_hello", "ask experience")
    assert state(made) == ("interviewing", "experience", False)
    assert made.learned == {} and made.application.answers == {}


def test_check_156_a_first_message_with_three_answers_is_asked_the_fourth() -> None:
    made = move(None, form("experience", "skills", "areas"))

    assert made.say == ("recruit_hello", "ask shifts")
    assert made.learned == {question: VALUES[question]
                            for question in ("experience", "skills", "areas")}
    assert state(made) == ("interviewing", "shifts", False)
    assert all(answer == Answer(True, VALUES[question], IDS)
               for question, answer in made.application.answers.items())


def test_check_173_rule_2_a_first_message_with_all_five_goes_to_the_situations() -> None:
    made = move(None, form(*FACT_QUESTIONS), words=30)

    assert made.say == ("recruit_hello", "ask situation_1")
    assert "situation_1" not in made.application.answers, "however long it was"


def test_check_173_rule_2_skips_a_question_answered_out_of_order() -> None:
    made = move(None, form("experience", "areas"))

    assert made.say == ("recruit_hello", "ask skills")


# --- rule 3: the open question was answered ------------------------------------------


@pytest.mark.parametrize("question,following",
                         list(zip(FACT_QUESTIONS, QUESTIONS[1:6], strict=True)))
def test_check_173_rule_3_an_answer_is_saved_and_the_next_question_asked(
        question: str, following: str) -> None:
    before = QUESTIONS[:QUESTIONS.index(question)]

    made = move(have(*before, asked=question), form(question))

    assert made.kind == "ask" and not made.opened
    assert made.learned == {question: VALUES[question]}
    assert made.application.answers[question] == Answer(True, VALUES[question], IDS)
    assert made.say == (f"ask {following}",), "check 165: only the next question"
    assert state(made) == ("interviewing", following, False)


def test_check_173_rule_3_wins_over_rule_4_on_the_second_asking() -> None:
    made = move(have(asked="experience", twice=True), form("experience"))

    assert made.say == ("ask skills",) and made.gave_up is None
    assert state(made) == ("interviewing", "skills", False), "the count starts again"


def test_check_173_rule_3_an_answer_may_bring_another_with_it() -> None:
    made = move(have(asked="experience"), form("experience", "skills", "pay"))

    assert set(made.learned) == {"experience", "skills", "pay"}
    assert made.say == ("ask areas",)


def test_check_161_a_situation_is_answered_by_four_words_of_their_own() -> None:
    made = move(have(*FACT_QUESTIONS, asked="situation_1"), words=4)

    assert made.learned == {"situation_1": None}
    assert made.application.answers["situation_1"] == Answer(True, None, IDS)
    assert made.say == ("ask situation_2",)


def test_check_173_a_situation_is_never_answered_by_what_a_reader_found() -> None:
    """Section 3.4: nothing is read while a situation is open."""
    made = move(have("experience", "skills", "areas", "shifts", not_answered=("pay",),
                     asked="situation_1"), form("pay"), words=6)

    assert made.learned == {"situation_1": None}
    assert not made.application.answers["pay"].answered


def test_check_173_an_answer_once_saved_is_not_changed_by_a_later_message() -> None:
    made = move(have("experience", asked="skills"), form("skills", experience=9))

    assert made.learned == {"skills": VALUES["skills"]}
    assert made.application.answers["experience"] == Answer(True, 5, (7,))


def test_check_173_a_question_given_up_on_stays_given_up() -> None:
    made = move(have(not_answered=("experience",), asked="skills"),
                form("skills", "experience"))

    assert made.learned == {"skills": VALUES["skills"]}
    assert made.application.answers["experience"] == Answer(False)


# --- rule 4: not answered, asked once ------------------------------------------------


@pytest.mark.parametrize("question", QUESTIONS)
def test_check_173_rule_4_an_unanswered_question_is_asked_once_more(question: str) -> None:
    before = QUESTIONS[:QUESTIONS.index(question)]

    made = move(have(*before, asked=question), words=1)

    assert made.kind == "ask"
    assert made.say == (f"again {question}",)
    assert state(made) == ("interviewing", question, True)
    assert made.learned == {} and made.gave_up is None
    assert question not in made.application.answers


def test_check_163_a_short_answer_to_a_situation_is_asked_again() -> None:
    assert move(have(*FACT_QUESTIONS, asked="situation_1"), words=3).say == (
        "again situation_1",)


def test_check_173_rule_4_keeps_another_answer_that_came_with_the_miss() -> None:
    made = move(have(asked="experience"), form("pay"))

    assert made.learned == {"pay": VALUES["pay"]}
    assert made.say == ("again experience",)
    assert state(made) == ("interviewing", "experience", True)


# --- rule 5: not answered, asked twice -----------------------------------------------


@pytest.mark.parametrize("question,following", list(zip(QUESTIONS[:6], QUESTIONS[1:], strict=True)))
def test_check_173_rule_5_after_two_askings_it_is_saved_as_not_answered(
        question: str, following: str) -> None:
    before = QUESTIONS[:QUESTIONS.index(question)]

    made = move(have(*before, asked=question, twice=True), words=1)

    assert made.gave_up == question
    assert made.application.answers[question] == Answer(False)
    assert made.say == (f"ask {following}",)
    assert state(made) == ("interviewing", following, False)


def test_check_173_rule_5_then_6_the_last_question_given_up_ends_the_interview() -> None:
    made = move(have(*QUESTIONS[:6], asked="situation_2", twice=True), words=1)

    assert made.kind == "finish" and made.gave_up == "situation_2"
    assert made.say == ("recruit_done",)
    assert state(made) == ("ready", None, False)


# --- rule 6: nothing is left to ask --------------------------------------------------


def test_check_167_after_the_seventh_answer_it_waits_for_the_owner() -> None:
    made = move(have(*QUESTIONS[:6], asked="situation_2"), words=9)

    assert made.kind == "finish"
    assert made.say == ("recruit_done",)
    assert state(made) == ("ready", None, False)
    assert set(made.application.answers) == set(QUESTIONS)


def test_check_167_an_interview_with_every_question_skipped_still_finishes() -> None:
    made = move(have(not_answered=QUESTIONS[:6], asked="situation_2", twice=True), words=1)

    assert made.kind == "finish"
    assert not any(answer.answered for answer in made.application.answers.values())


# --- never more than twice (rule 44) -------------------------------------------------


@pytest.mark.parametrize("words", [0, 1, 3])
def test_check_166_no_question_is_asked_a_third_time_whatever_they_send(words: int) -> None:
    application, asked, turns = None, [], 0
    while application is None or application.stage == "interviewing":
        made = move(application, words=words)
        asked += [part.split()[1] for part in made.say if part.startswith(("ask ", "again "))]
        application, turns = made.application, turns + 1
        assert turns < 40, "the interview must end"

    assert {question: asked.count(question) for question in QUESTIONS} == dict.fromkeys(
        QUESTIONS, 2)
    assert turns == 15, "the first message, then two tries at each of seven questions"
    assert not any(answer.answered for answer in application.answers.values())
    # And once it is over, nothing is asked at all.
    assert move(application, words=words).say == ("recruit_received",)


def test_check_166_an_applicant_who_answers_everything_is_asked_each_question_once() -> None:
    application, said = None, []
    for question in (None, *QUESTIONS):
        read = form(question) if question in FACT_QUESTIONS else NO_FACTS
        made = move(application, read, words=8)
        said += list(made.say)
        application = made.application

    assert said == ["recruit_hello", *(f"ask {question}" for question in QUESTIONS),
                    "recruit_done"]
    assert application.stage == "ready"


# --- rule 43: every answer has its messages -------------------------------------------


def test_check_173_every_answer_a_move_saves_names_its_messages() -> None:
    for application, read, words in [
        (None, form(*FACT_QUESTIONS), 10),
        (have(asked="experience"), form("experience", "pay"), 3),
        (have(*FACT_QUESTIONS, asked="situation_1"), NO_FACTS, 12),
    ]:
        made = move(application, read, words=words)
        for question in made.learned:
            assert made.application.answers[question].message_ids == IDS


def test_check_173_a_message_with_no_id_can_answer_nothing() -> None:
    with pytest.raises(ValueError, match="no message"):
        next_move(have(asked="experience"), form("experience"), FACTS, Said((), 2, False))


# --- an identity number that was replaced (section 3.7) ------------------------------


def test_check_171_they_are_told_once_before_the_question() -> None:
    made = move(have(asked="experience"), form("experience"), masked=True)

    assert made.say == ("recruit_no_ids", "ask skills")
    assert made.application.warned

    again = move(made.application, form("skills"), masked=True)
    assert again.say == ("ask areas",), "once in an application"


def test_check_171_the_first_message_and_the_last_can_carry_it_too() -> None:
    assert move(None, masked=True).say == ("recruit_hello", "recruit_no_ids", "ask experience")
    assert move(have(*QUESTIONS[:6], asked="situation_2"), words=9, masked=True).say == (
        "recruit_no_ids", "recruit_done")


# --- read under a question that is no longer the open one -----------------------------


def test_check_177_a_stale_reading_asks_nothing_and_counts_nothing() -> None:
    """Two of one person's chats were read at the same moment. The second was
    read as an answer to a question that has since been answered: it is not
    held against the question that is open now."""
    now = have("experience", asked="skills")

    made = move(now, form("experience"), stale=True)

    assert made.kind == "nothing" and made.say == ()
    assert made.application == now
    assert made.learned == {}


def test_check_177_a_stale_reading_still_gives_what_it_holds() -> None:
    made = move(have("experience", asked="skills"), form("pay"), stale=True)

    assert made.kind == "nothing" and made.learned == {"pay": VALUES["pay"]}
    assert state(made) == ("interviewing", "skills", False)

    answered = move(have("experience", asked="skills"), form("skills"), stale=True)
    assert answered.kind == "ask" and answered.say == ("ask areas",)


def test_check_177_a_stale_reading_never_answers_a_situation() -> None:
    now = have(*FACT_QUESTIONS, asked="situation_1")

    made = move(now, words=20, stale=True)

    assert made.kind == "nothing" and made.application == now


def test_check_177_a_stale_reading_after_the_interview_is_still_only_received() -> None:
    assert move(have(*QUESTIONS, stage="ready"), stale=True).kind == "received"


# --- the sentences themselves ---------------------------------------------------------


def test_every_part_a_move_can_say_is_a_sentence_the_recruiter_has() -> None:
    for language in ("hinglish", "english", "hindi"):
        known = recruiter.sentences(FACTS, language)
        for part in ("recruit_hello", "recruit_no_ids", "recruit_done", "recruit_received",
                     *(f"ask {question}" for question in QUESTIONS),
                     *(f"again {question}" for question in QUESTIONS)):
            assert recruiter.reply((part,), FACTS, language) in known


def test_a_question_holds_the_agencys_own_lists() -> None:
    skills = recruiter.reply(("ask skills",), FACTS, "english")
    areas = recruiter.reply(("ask areas",), FACTS, "english")

    assert all(f"{number}) {skill.english}" in skills
               for number, skill in enumerate(FACTS.skills, start=1))
    assert "Sector 21, Sector 45" in areas
    assert recruiter.reply(("ask situation_1",), FACTS, "hindi") == FACTS.situations[0]["hindi"]
    assert replace(FACTS) == FACTS
