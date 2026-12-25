"""Spec 008, sections 3.4 to 3.8: an interview from the first message to the
last, through the real job queue, the gateway and the database.
Checks 161 to 169 and 174 to 177.
"""

import asyncio
from uuid import UUID

import pytest

from kinshift import applications, front_desk, owner, recruiter
from kinshift import db as database
from kinshift.applications import QUESTIONS
from kinshift.db import Database
from kinshift.interpreter import ApplicantForm, interpret_applicant
from kinshift.llm import ScriptedApplicantReader
from tests.agency import BOOM, Agency
from tests.recruit import (
    AREAS,
    BREATH,
    FALL,
    HELLO,
    HUH,
    PAY,
    SAVED,
    SHIFTS,
    SHORT,
    SKILLS,
    THREE,
    YEARS,
    answers_of,
    application_of,
    build_recruiter,
    facts_of,
    new_applicant,
    says,
    understood,
)

FIVE = (YEARS, SKILLS, AREAS, SHIFTS, PAY)
RECEIVED = says("recruit_received")


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_recruiter(db, tenant)


async def applicant_at(agency: Agency, *said: str) -> UUID:
    """A new applicant who has sent these messages, one turn each."""
    person = await new_applicant(agency)
    for body in (HELLO, *said):
        await agency.says(person, body)
    return person


async def bodies(agency: Agency, ids: list[int]) -> list[str]:
    rows = await agency.all("SELECT body FROM messages WHERE id = ANY(:ids) ORDER BY id",
                            ids=ids)
    return [row.body for row in rows]


async def steps(agency: Agency, prefix: str = "application.") -> list[tuple[str, str, dict]]:
    return [(event.type, event.reason, event.data) for event in await agency.events()
            if event.type.startswith(prefix)]


# --- the whole interview ---------------------------------------------------------------


async def test_check_165_the_reply_to_each_answer_is_only_the_next_question(
        agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE, FALL, BREATH)

    assert await agency.sent_to(person) == [
        says("recruit_hello", "ask experience"), says("ask skills"), says("ask areas"),
        says("ask shifts"), says("ask pay"), says("ask situation_1"), says("ask situation_2"),
        says("recruit_done"),
    ]


async def test_check_167_after_the_seventh_answer_it_is_ready_for_the_owner(
        agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE, FALL, BREATH)

    application = await application_of(agency, person)
    assert (application.stage, application.asked, application.asked_twice) == (
        "ready", None, False)
    assert application.finished_at is not None and application.decided_at is None
    assert applications.STAGE_WORDS[application.stage] == "Ready for you"
    assert (await agency.sent_to(person))[-1] == says("recruit_done")
    answers = await answers_of(agency, person)
    assert list(answers) == list(QUESTIONS) or set(answers) == set(QUESTIONS)
    assert {question: answers[question].value for question in SAVED} == SAVED
    assert all(answer.answered and answer.message_ids for answer in answers.values())


async def test_check_155_the_same_interview_is_read_by_keywords_with_no_reader_given(
        agency: Agency) -> None:
    """What the app does in this half, whether or not a key is set."""
    agency.recruit = None

    person = await applicant_at(agency, *FIVE, FALL, BREATH)

    answers = await answers_of(agency, person)
    assert {question: answers[question].value for question in SAVED} == SAVED
    assert (await application_of(agency, person)).stage == "ready"


@pytest.mark.parametrize("language,said", [
    ("english", ("Hello, I am looking for work as a caregiver", "5 years", "1 and 3",
                 "Sector 45 and DLF Phase 2", "day and night both", "15000 per month")),
    ("hindi", ("नमस्ते, मुझे काम चाहिए", "5 साल", "1 और 3", "सेक्टर 45 और डीएलएफ फेज 2",
               "दिन और रात दोनों", "15000 महीना")),
])
async def test_check_155_an_interview_in_english_and_one_in_hindi(
        agency: Agency, language: str, said: tuple[str, ...]) -> None:
    agency.recruit = None
    person = await new_applicant(agency)

    for body in said:
        await agency.says(person, body)

    sent = await agency.sent_to(person)
    assert sent[0] == says("recruit_hello", "ask experience", language=language)
    assert sent[1] == says("ask skills", language=language)
    answers = await answers_of(agency, person)
    assert answers["experience"].value == 5
    assert answers["skills"].value == ["bedridden", "post_surgery"]
    assert answers["shifts"].value == ["day", "night"]
    assert answers["pay"].value == {"amount": 15000, "per": "month"}
    assert "Sector 45" in answers["areas"].value


async def test_check_156_three_answers_in_the_first_message_then_the_fourth_question(
        agency: Agency) -> None:
    person = await new_applicant(agency)

    await agency.says(person, THREE)

    assert await agency.sent_to(person) == [says("recruit_hello", "ask shifts")]
    answers = await answers_of(agency, person)
    assert {question: answer.value for question, answer in answers.items()} == {
        question: SAVED[question] for question in ("experience", "skills", "areas")}
    [first] = {tuple(answer.message_ids) for answer in answers.values()}
    assert await bodies(agency, list(first)) == [THREE]


# --- check 161 to 164: the two situations ----------------------------------------------


async def test_check_161_a_situation_is_saved_as_its_messages_word_for_word(
        agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE, FALL)

    answer = (await answers_of(agency, person))["situation_1"]
    assert answer.answered and answer.value is None, "nothing is copied or reworded"
    assert await bodies(agency, answer.message_ids) == [FALL]
    assert (await agency.sent_to(person))[-1] == says("ask situation_2")


async def test_check_161_no_reader_is_asked_about_a_situation(agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE)
    asked_before = len(agency.recruit.calls)

    await agency.says(person, FALL)
    await agency.says(person, BREATH)

    assert len(agency.recruit.calls) == asked_before
    assert (await application_of(agency, person)).stage == "ready"


async def test_check_162_two_messages_in_quick_succession_are_one_answer(
        agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE)
    first, second = "Pehle dekhungi ki chot kahan lagi hai", "phir family ko call karungi"

    await agency.says(person, first, second)

    answer = (await answers_of(agency, person))["situation_1"]
    assert await bodies(agency, answer.message_ids) == [first, second]
    assert (await agency.sent_to(person))[-1] == says("ask situation_2")
    assert (await agency.sent_to(person)).count(says("ask situation_2")) == 1


async def test_check_162_two_short_messages_together_make_an_answer(agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE)

    await agency.says(person, "Family ko", "call karungi")     # two words each

    assert (await answers_of(agency, person))["situation_1"].answered


async def test_check_162_two_facts_sent_together_are_saved_from_both_messages(
        agency: Agency) -> None:
    person = await applicant_at(agency)

    await agency.says(person, YEARS, SKILLS)

    answers = await answers_of(agency, person)
    assert (answers["experience"].value, answers["skills"].value) == (
        5, ["bedridden", "post_surgery"])
    assert await bodies(agency, answers["experience"].message_ids) == [YEARS, SKILLS]
    assert (await agency.sent_to(person))[-1] == says("ask areas")


async def test_check_163_a_short_answer_is_asked_again_once_then_given_up(
        agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE)

    await agency.says(person, SHORT)
    assert (await agency.sent_to(person))[-1] == says("again situation_1")
    assert "situation_1" not in await answers_of(agency, person)

    await agency.says(person, SHORT)
    answer = (await answers_of(agency, person))["situation_1"]
    assert (answer.answered, answer.value, answer.message_ids) == (False, None, [])
    assert (await agency.sent_to(person))[-1] == says("ask situation_2")
    assert applications.said("situation_1", applications.Answer(False)) == "Not answered"


async def test_check_164_an_answer_full_of_emergency_words_stops_nothing(
        agency: Agency) -> None:
    fell = "Agar woh gir gaye aur behosh ho gaye to turant ambulance bulaungi, 112 par call"
    assert front_desk.sounds_like_emergency([fell]), "a family's chat would stop here"
    assert front_desk.sounds_like_emergency([BREATH])
    person = await applicant_at(agency, *FIVE)

    await agency.says(person, fell)
    await agency.says(person, BREATH)

    assert await agency.cases() == []
    assert await agency.events("owner.notified") == []
    assert (await agency.sent_to(person))[-2:] == [says("ask situation_2"), says("recruit_done")]
    assert await bodies(agency, (await answers_of(agency, person))["situation_1"].message_ids
                        ) == [fell]


async def test_check_164_emergency_words_in_the_first_message_still_open_an_application(
        agency: Agency) -> None:
    person = await new_applicant(agency)

    await agency.says(person, "Mujhe kaam chahiye, pichhle ghar mein mareez gir gaye the")

    assert (await agency.sent_to(person)) == [says("recruit_hello", "ask experience")]
    assert await agency.cases() == []


# --- check 166: never more than twice ---------------------------------------------------


async def test_check_166_no_question_is_asked_a_third_time_whatever_they_send(
        agency: Agency) -> None:
    person = await new_applicant(agency)

    for _ in range(20):
        await agency.says(person, HUH)

    sent = await agency.sent_to(person)
    for question in QUESTIONS:
        asked = sum(says(f"ask {question}") in body for body in sent)
        again = sum(says(f"again {question}") in body for body in sent)
        # The two situations share one "please write a little more".
        assert (asked, again) == (1, 2 if question in applications.SITUATIONS else 1), question
    answers = await answers_of(agency, person)
    assert set(answers) == set(QUESTIONS)
    assert not any(answer.answered for answer in answers.values())
    assert (await application_of(agency, person)).stage == "ready"
    # Fifteen turns made the interview. The other five are only received, and
    # they are told so once: all five came within a minute.
    assert sent[14] == says("recruit_done")
    assert sent[15:] == [RECEIVED]


async def test_check_166_a_miss_then_an_answer_goes_on_with_the_next_question(
        agency: Agency) -> None:
    person = await applicant_at(agency, HUH, YEARS, HUH)

    assert await agency.sent_to(person) == [
        says("recruit_hello", "ask experience"), says("again experience"), says("ask skills"),
        says("again skills")]
    application = await application_of(agency, person)
    assert (application.asked, application.asked_twice) == ("skills", True)


# --- check 168: never a decision ---------------------------------------------------------


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
async def test_check_168_no_sentence_tells_a_decision_a_date_or_an_amount(
        agency: Agency, language: str) -> None:
    facts = await facts_of(agency)

    sentences = recruiter.sentences(facts, language)

    # Four fixed ones, two forms of each of the five facts, the two situations,
    # and the one "please write a little more" they share.
    assert len(sentences) == 4 + 10 + 2 + 1
    for sentence in sentences:
        assert not recruiter.promises(sentence), sentence
        assert "₹" not in sentence
    for part in ("ask pay", "again pay"):
        pay = recruiter.reply((part,), facts, language)
        assert not any(char.isdigit() for char in pay), "the pay question names no amount"


@pytest.mark.parametrize("words", [
    "You are selected.", "Congratulations, the job is yours", "Unfortunately you are rejected",
    "You have been shortlisted", "You can start on Monday", "Aap select ho gaye hain",
    "Aapko chun liya gaya hai", "Kal se aa jaiye", "Aapko ₹15,000 milenge",
    "Salary 15000 rupaye hogi", "Rs. 800 per shift", "आपको चुन लिया गया है",
    "आपकी नौकरी पक्की है", "बधाई हो", "15000 रुपये मिलेंगे", "Joining somvar ko hai",
])
def test_check_168_the_check_itself_catches_a_decision_a_date_and_an_amount(words: str) -> None:
    assert recruiter.promises(words)


# --- check 169: after the interview ------------------------------------------------------


async def test_check_169_a_message_after_the_interview_goes_to_the_owners_case(
        agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE, FALL, BREATH)
    saved = await answers_of(agency, person)

    await agency.says(person, "Kab tak call aayega?")
    await agency.says(person, "Hello?")                    # within the same minute

    assert (await agency.sent_to(person))[-2:] == [says("recruit_done"), RECEIVED]
    [case] = await agency.cases(kind="chat")
    assert case.person_id == person
    assert case.reason == "A message arrived after the interview"
    assert [note["messages"] for note in case.notes] == [["Kab tak call aayega?"], ["Hello?"]]
    assert await answers_of(agency, person) == saved
    assert (await application_of(agency, person)).stage == "ready"

    await agency.advance(61)
    await agency.says(person, "Ji?")
    assert (await agency.sent_to(person))[-2:] == [RECEIVED, RECEIVED]


async def test_check_169_the_owner_can_take_an_applicants_chat_and_write(
        agency: Agency) -> None:
    person = await applicant_at(agency, YEARS)

    await agency.act(owner.take_over, person)
    await agency.act(owner.write, person, "Namaste, main coordinator hoon.", "m-1")
    await agency.deliver()

    assert await agency.held(person)
    assert (await agency.sent_to(person))[-1] == "Namaste, main coordinator hoon."


# --- check 174 to 177: saving -------------------------------------------------------------


async def test_check_174_a_chat_the_owner_holds_is_not_read_and_nothing_is_sent(
        agency: Agency) -> None:
    person = await applicant_at(agency)
    await agency.act(owner.take_over, person)
    before = (await agency.sent_to(person), len(agency.recruit.calls))

    await agency.says(person, YEARS)

    assert (await agency.sent_to(person), len(agency.recruit.calls)) == before
    assert await answers_of(agency, person) == {}
    application = await application_of(agency, person)
    assert (application.stage, application.asked, application.asked_twice) == (
        "interviewing", "experience", False)
    [message] = await agency.all(
        "SELECT m.status FROM messages m WHERE m.body = :b AND m.direction = 'in'", b=YEARS)
    assert message.status == "held"


async def test_check_174_a_takeover_while_the_message_is_being_read(agency: Agency) -> None:
    person = await applicant_at(agency)

    class TakenOverWhileReading:
        uses_model = True

        async def read_applicant(self, messages: list[str], context: dict) -> str:
            await agency.act(owner.take_over, person)
            return understood(messages, context)

    agency.recruit = TakenOverWhileReading()
    await agency.says(person, YEARS)

    assert await agency.sent_to(person) == [says("recruit_hello", "ask experience")]
    assert await answers_of(agency, person) == {}


async def test_check_175_closed_by_the_owner_while_the_message_was_being_read(
        agency: Agency) -> None:
    person = await applicant_at(agency)
    application = await application_of(agency, person)

    class ClosedWhileReading:
        uses_model = True

        async def read_applicant(self, messages: list[str], context: dict) -> str:
            assert context["asked"] == "experience"
            await agency.act(owner.close_application, application.id)
            return understood(messages, context)

    agency.recruit = ClosedWhileReading()
    await agency.says(person, YEARS)

    assert (await agency.sent_to(person))[-1] == RECEIVED
    assert await answers_of(agency, person) == {}
    assert (await application_of(agency, person)).stage == "closed"
    [case] = await agency.cases(kind="chat")
    assert case.notes[-1]["messages"] == [YEARS]


async def test_check_176_the_reader_is_asked_with_no_transaction_open(agency: Agency) -> None:
    open_at_the_time: list[bool] = []

    def watching(messages: list[str], context: dict) -> str:
        open_at_the_time.append(database.in_transaction())
        return understood(messages, context)

    agency.recruit = ScriptedApplicantReader(watching)
    await applicant_at(agency, YEARS)

    assert open_at_the_time == [False, False]


async def test_check_176_reading_inside_a_transaction_is_refused(agency: Agency) -> None:
    async with agency.db.transaction(agency.tenant):
        with pytest.raises(RuntimeError, match="transaction is open"):
            await interpret_applicant(ScriptedApplicantReader("{}"), ["5 saal"], {})


async def test_check_177_two_turns_at_the_same_moment_save_each_answer_once(
        agency: Agency) -> None:
    """Both were read while "experience" was open, and both say "5 saal"."""
    person = await applicant_at(agency)
    await agency.say(person, YEARS)
    await agency.say(person, "5 saal ka kaam kiya hai")
    rows = await agency.all(
        "SELECT m.id, m.body, m.conversation_id FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'in' "
        "AND m.status = 'received' ORDER BY m.id", p=person)
    form = ApplicantForm(facts={"experience": 5})

    async def turn(row) -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await recruiter.handle_turn(conn, agency.tenant, row.conversation_id, person,
                                        [row.id], [row.body], form,
                                        read_as=("experience", False))

    await asyncio.gather(*(turn(row) for row in rows))
    await agency.deliver()

    answers = await answers_of(agency, person)
    assert list(answers) == ["experience"]
    assert answers["experience"].message_ids in ([rows[0].id], [rows[1].id])
    sent = await agency.sent_to(person)
    assert sent == [says("recruit_hello", "ask experience"), says("ask skills")]
    application = await application_of(agency, person)
    assert (application.asked, application.asked_twice) == ("skills", False), (
        "the second turn is not held against the skills question")
    saved = [step for step in await steps(agency) if step[0] == "application.answered"]
    assert len(saved) == 1


async def test_check_177_a_late_turn_still_adds_a_fact_nobody_had(agency: Agency) -> None:
    person = await applicant_at(agency, YEARS)             # skills is open now
    await agency.say(person, PAY)
    [row] = await agency.all(
        "SELECT m.id, m.body, m.conversation_id FROM messages m WHERE m.body = :b", b=PAY)

    async with agency.db.transaction(agency.tenant) as conn:
        await recruiter.handle_turn(
            conn, agency.tenant, row.conversation_id, person, [row.id], [row.body],
            ApplicantForm(facts={"pay": {"amount": 15000, "per": "month"}}),
            read_as=("experience", False))
    await agency.deliver()

    answers = await answers_of(agency, person)
    assert answers["pay"].value == {"amount": 15000, "per": "month"}
    assert (await agency.sent_to(person))[-1] == says("ask skills"), "and nothing new is said"
    application = await application_of(agency, person)
    assert (application.asked, application.asked_twice) == ("skills", False)


# --- the timeline (section 3.8) ------------------------------------------------------------


async def test_every_step_is_on_the_timeline_with_its_reason(agency: Agency) -> None:
    person = await applicant_at(agency, HUH, YEARS)

    timeline = await steps(agency)

    assert [(type, reason) for type, reason, _ in timeline] == [
        ("application.opened", "Someone applied to work as a caregiver"),
        ("application.asked", "Asked about experience"),
        ("application.asked",
         "Asked about experience a second time: the answer could not be read"),
        ("application.answered", "Saved the answer about experience"),
        ("application.asked", "Asked about skills"),
    ]
    assert [(data["question"], data["time"]) for type, _, data in timeline
            if type == "application.asked"] == [("experience", 1), ("experience", 2),
                                                 ("skills", 1)]
    [answered] = [data for type, _, data in timeline if type == "application.answered"]
    assert answered["said"] == "5 years"
    assert await bodies(agency, answered["message_ids"]) == [YEARS]
    assert all(data["person_id"] == str(person) for _, _, data in timeline)


async def test_a_question_given_up_on_and_the_finish_are_on_the_timeline(
        agency: Agency) -> None:
    await applicant_at(agency, *FIVE, FALL, SHORT, SHORT)

    timeline = [(type, reason) for type, reason, _ in await steps(agency)]

    assert timeline[-4:] == [
        ("application.asked",
         "Asked about the second situation a second time: the answer was too short"),
        ("application.gave_up", "Asked about the second situation twice and it was not answered"),
        ("application.finished", "The interview is finished and waits for the owner"),
        # Spec 009: the one answered situation is then held against the checklist.
        ("application.checked",
         "Held the answers against the checklist: 2 of 4 found, by keyword matching"),
    ]


async def test_each_reply_carries_the_reason_it_was_sent(agency: Agency) -> None:
    await applicant_at(agency, YEARS)

    queued = [event.reason for event in await agency.events("message.queued")]

    assert queued == ["Asked about experience", "Asked about skills"]


# --- the language ---------------------------------------------------------------------------


async def test_the_reply_follows_the_language_of_the_latest_message(agency: Agency) -> None:
    agency.recruit = None
    person = await new_applicant(agency)

    await agency.says(person, "Hello, I am looking for caregiver work")
    await agency.says(person, "मुझे 5 साल का अनुभव है")
    await agency.says(person, "1 aur 3 kiye hain maine")
    await agency.says(person, "kahin bhi")                 # too little to change it on

    assert await agency.sent_to(person) == [
        says("recruit_hello", "ask experience", language="english"),
        says("ask skills", language="hindi"),
        says("ask areas", language="hinglish"),
        says("ask shifts", language="hinglish"),
    ]


async def test_a_situation_answer_in_hindi_is_answered_in_hindi(agency: Agency) -> None:
    person = await applicant_at(agency, *FIVE)

    await agency.says(person, "पहले देखूँगी कि चोट कहाँ लगी है, फिर परिवार को फ़ोन करूँगी")

    assert (await agency.sent_to(person))[-1] == says("ask situation_2", language="hindi")


# --- a reader that is down ------------------------------------------------------------------


async def test_a_reader_that_is_down_gives_the_message_to_the_owner(agency: Agency) -> None:
    person = await applicant_at(agency)
    await agency.say(person, BOOM)                   # the reader fails every time
    for _ in range(8):                               # let every retry happen
        await agency.advance(120)
        await agency.worker().run_until_idle()

    assert (await agency.sent_to(person))[-1] == RECEIVED, "a fixed sentence of the recruiter's"
    [case] = await agency.cases(kind="chat")
    assert case.reason == "A message could not be read after several attempts"
    application = await application_of(agency, person)
    assert (application.stage, application.asked) == ("interviewing", "experience")
