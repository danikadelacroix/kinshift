"""Spec 010, sections 3.4 to 3.7: a caregiver answers their report.

Checks 220 to 225, 227 and 229 to 231, through the real read job and a real
database. The reading rules and the move itself are tested as plain functions
in `test_coordinator_moves.py`.
"""

from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import coordinator, owner, reports
from kinshift.db import Database
from tests.agency import Agency
from tests.care import (
    ADDED,
    MORE,
    MORE_AGAIN,
    RAISED,
    TASKS,
    THANKS,
    USUAL,
    USUAL_AGAIN,
    answers,
    care_agency,
    report,
    visit,
)

EMERGENCY = ("Yeh emergency lag rahi hai. Kripya abhi 112 par call kijiye. "
             "Coordinator ko bata diya gaya hai.")


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Meena has just finished her visit and been asked the first question."""
    agency = await care_agency(db, tenant)
    await visit(agency)
    agency.reader.calls.clear()   # what was read during the visit itself
    return agency


async def new_for(agency: Agency, *bodies: str) -> list[str]:
    """Meena says these, together, and this is what she is then sent."""
    before = len(await agency.sent_to(agency.meena))
    await agency.says(agency.meena, *bodies)
    return (await agency.sent_to(agency.meena))[before:]


async def asked(agency: Agency) -> list[tuple[str, int]]:
    return [(step.data["question"], step.data["time"])
            for step in await agency.events("report.asked")]


QUESTIONS_IN = {
    "hinglish": ("Haan", "Na", "Dhanyavaad, aapki report mil gayi."),
    "english": ("Yes", "No", "Thank you, we have your report."),
    "hindi": ("हाँ", "ना", "धन्यवाद, आपकी रिपोर्ट मिल गई।"),
}


@pytest.mark.parametrize("language", list(QUESTIONS_IN))
async def test_check_220_three_plain_answers_finish_the_report_with_the_thanks(
        db: Database, tenant: UUID, language: str) -> None:
    agency = await care_agency(db, tenant)
    async with db.transaction(tenant) as conn:
        await conn.execute(text("UPDATE people SET language = :l WHERE id = :p"),
                           {"l": language, "p": agency.meena})
    await visit(agency)
    agency.reader.calls.clear()
    yes, no, thanks = QUESTIONS_IN[language]
    facts = coordinator.facts_from({})
    first, second, third = (coordinator.question(facts, key, language, "Mr Sharma")
                            for key in reports.QUESTIONS)
    assert (await agency.sent_to(agency.meena))[-1] == first

    assert await new_for(agency, yes) == [second]
    assert await new_for(agency, yes) == [third]
    assert await new_for(agency, no) == [thanks]

    done = await report(agency)
    assert (done.state, done.asked, done.case_id) == ("finished", None, None)
    assert await answers(agency) == {"usual": "yes", "tasks": "yes", "more": "no"}
    assert await asked(agency) == [("usual", 1), ("tasks", 1), ("more", 1)]
    assert await agency.cases(kind="care") == []
    assert agency.reader.calls == [], "no reader is asked about a report"


@pytest.mark.parametrize("before,question", [((), "usual"), (("Haan",), "tasks")])
async def test_check_221_a_plain_no_opens_a_care_case_and_asks_nothing_more(
        agency: Agency, before: tuple[str, ...], question: str) -> None:
    for reply in before:
        await agency.says(agency.meena, reply)

    assert await new_for(agency, "Nahi") == [RAISED]

    over = await report(agency)
    (case,) = await agency.cases(kind="care")
    assert (over.state, over.asked, over.case_id) == ("problem", None, case.id)
    assert (await answers(agency))[question] == "no"
    assert (case.shift_id, case.person_id) == (agency.shift, agency.meena)
    assert "Answered no" in case.reason
    (note,) = case.notes
    assert note["messages"] == ["Nahi"] and note["by"] == str(agency.meena)
    (step,) = await agency.events("report.problem")
    assert (step.data["why"], step.data["case_id"]) == ("no", str(case.id))
    assert len(await asked(agency)) == len(before) + 1, "nothing more was asked"


@pytest.mark.parametrize("words", [
    "Haan par aaj unhone baat kam ki",
    "haan sab theek tha aaj bhi subah",        # seven words that begin "haan"
    "Aaj unke bete aaye the milne",
])
async def test_check_222_a_reply_in_their_own_words_goes_to_the_owner_whole(
        agency: Agency, words: str) -> None:
    assert await new_for(agency, words) == [RAISED]

    (case,) = await agency.cases(kind="care")
    assert case.notes[0]["messages"] == [words]
    assert "own words" in case.reason
    assert await answers(agency) == {"usual": "written"}
    assert (await agency.one("SELECT family_line_due_at AS due FROM cases WHERE id = :c",
                             c=case.id)).due is None, "their own words set no timer (check 244)"


async def test_check_223_the_third_question_a_no_finishes_and_a_yes_is_asked_again(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "Haan")

    assert await new_for(agency, "Haan") == [MORE_AGAIN]
    assert await new_for(agency, "Kuch nahi") == [THANKS]

    assert await answers(agency) == {"usual": "yes", "tasks": "yes", "more": "no"}
    assert await agency.cases(kind="care") == []


async def test_check_224_nothing_in_it_is_asked_again_once_and_never_a_third_time(
        agency: Agency) -> None:
    assert await new_for(agency, "kya?") == [USUAL_AGAIN]
    assert await new_for(agency, "hmm") == [TASKS]

    assert await answers(agency) == {"usual": "not_answered"}
    assert await asked(agency) == [("usual", 1), ("usual", 2), ("tasks", 1)]
    assert (await agency.sent_to(agency.meena)).count(USUAL) == 1


async def test_check_225_a_saved_answer_is_never_changed(agency: Agency, db: Database) -> None:
    await agency.says(agency.meena, "Haan")
    opened = await report(agency)

    async with db.transaction(agency.tenant) as conn:
        again = await reports.save_answer(conn, agency.tenant, opened.id, "usual", "no", [1])

    assert again is False
    assert await answers(agency) == {"usual": "yes"}
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "Na")
    assert await answers(agency) == {"usual": "yes", "tasks": "yes", "more": "no"}


async def test_check_227_two_batches_read_at_the_same_moment(agency: Agency) -> None:
    """Both were read while the first question was open. The second is saved
    for what it holds, asks nothing and gives up on nothing."""
    seen = coordinator.Seen(await _as_read(agency))
    first, second = await _typed(agency, "Haan"), await _typed(agency, "Haan")

    await _turn(agency, seen, first, "Haan")
    await _turn(agency, seen, second, "Haan")

    now = await report(agency)
    assert (now.asked, now.asked_twice) == ("tasks", False)
    assert await answers(agency) == {"usual": "yes"}, "the second yes answered nothing new"
    assert await asked(agency) == [("usual", 1), ("tasks", 1)]


async def test_check_227_a_stale_batch_with_a_problem_in_it_still_reaches_the_owner(
        agency: Agency) -> None:
    seen = coordinator.Seen(await _as_read(agency))
    first, second = await _typed(agency, "Haan"), await _typed(agency, "Shaam ko bukhar tha")

    await _turn(agency, seen, first, "Haan")
    await _turn(agency, seen, second, "Shaam ko bukhar tha")

    (case,) = await agency.cases(kind="care")
    assert case.notes[0]["messages"] == ["Shaam ko bukhar tha"]
    assert await answers(agency) == {"usual": "yes"}
    assert (await report(agency)).state == "problem"


async def test_check_236_the_owner_takes_the_chat_between_the_read_and_the_save(
        agency: Agency) -> None:
    """The messages were read with no lock held. If the owner took the chat
    over in that moment, the save finds out under the person's lock and keeps
    the words for the owner: nothing is answered, raised, asked or sent.
    (Found by a deliberate break, 26 Dec 2026: the check made before reading
    was tested, and this second one was not.)"""
    seen = coordinator.Seen(await _as_read(agency))
    typed = await _typed(agency, "Na")
    await agency.act(owner.take_over, agency.meena)
    sent = len(await agency.sent_to(agency.meena))

    await _turn(agency, seen, typed, "Na")

    still = await report(agency)
    assert (still.state, still.asked) == ("open", "usual")
    assert await answers(agency) == {} and await agency.cases(kind="care") == []
    assert (await agency.sent_to(agency.meena))[sent:] == []
    assert (await agency.one("SELECT status FROM messages WHERE id = :m", m=typed)).status == "held"
    (chat,) = await agency.cases(kind="chat")
    assert chat.notes[-1]["messages"] == ["Na"], "the owner has her words"


async def _as_read(agency: Agency) -> reports.Report:
    async with agency.db.transaction(agency.tenant) as conn:
        found = await reports.of_caregiver(conn, agency.meena)
    assert found is not None
    return found


async def _typed(agency: Agency, body: str) -> int:
    """A message of Meena's that has arrived and has not been read yet."""
    await agency.say(agency.meena, body)
    return (await agency.one(
        "SELECT max(m.id) AS id FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in'", p=agency.meena)).id


async def _turn(agency: Agency, seen: coordinator.Seen, message_id: int, body: str) -> None:
    conversation = (await agency.one(
        "SELECT conversation_id AS id FROM messages WHERE id = :m", m=message_id)).id
    heard = coordinator.Heard(
        (message_id,), (body,), coordinator.read_answer(body),
        problem=coordinator.sounds_like_problem([body]))
    async with agency.db.transaction(agency.tenant) as conn:
        await coordinator.handle_turn(conn, agency.tenant, conversation, agency.meena, seen, heard)


async def test_check_228_problem_wording_raises_a_problem_and_no_reader_is_asked(
        agency: Agency) -> None:
    assert await new_for(agency, "Haan", "Shaam ko bukhar tha") == [RAISED]

    (case,) = await agency.cases(kind="care")
    assert case.notes[0]["messages"] == ["Haan", "Shaam ko bukhar tha"], "the batch, whole"
    assert "Problem wording" in case.reason
    (step,) = await agency.events("report.problem")
    assert (step.data["why"], step.data["headings"]) == ("problem", ["vital_signs"])
    assert await answers(agency) == {"usual": "written"}, "never filed as a yes"
    assert agency.reader.calls == []


async def test_check_229_emergency_wording_raises_and_the_reply_is_the_112_sentence(
        agency: Agency) -> None:
    assert await new_for(agency, "Woh gir gaye aur behosh hain") == [EMERGENCY]

    (case,) = await agency.cases(kind="care")
    assert "Emergency wording" in case.reason
    assert case.notes[0]["messages"] == ["Woh gir gaye aur behosh hain"]
    assert (await report(agency)).state == "problem"
    assert (await agency.events("report.problem"))[0].data["why"] == "emergency"


async def test_check_230_what_is_written_after_a_problem_is_added_to_the_open_case(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")

    assert await new_for(agency, "Unko chakkar aa raha tha") == [ADDED]
    # Within the same minute it is not said again; the words are still added.
    assert await new_for(agency, "Haan") == []
    await agency.advance(120)
    assert await new_for(agency, "Aur kal bhi aisa hua tha, maine bataya tha") == [ADDED]

    (case,) = await agency.cases(kind="care")
    assert [note["messages"] for note in case.notes] == [
        ["Nahi"], ["Unko chakkar aa raha tha"], ["Haan"],
        ["Aur kal bhi aisa hua tha, maine bataya tha"]]
    assert all(note["by"] == str(agency.meena) for note in case.notes)
    assert len(await asked(agency)) == 1, "no question after a problem"
    assert await answers(agency) == {"usual": "no"}
    assert len(await agency.cases(kind="chat")) == 0


async def test_check_231_the_words_on_a_case_are_character_for_character_what_was_sent(
        agency: Agency) -> None:
    said = ["  Haan par...  aaj THODA alag tha!! ", "unko  (shayad)  neend nahi aayi 😴"]

    await agency.says(agency.meena, *said)
    await agency.says(agency.meena, "bas yahi")

    (case,) = await agency.cases(kind="care")
    received = [row.body for row in await agency.all(
        "SELECT m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in' ORDER BY m.id", p=agency.meena)]
    on_case = [body for note in case.notes for body in note["messages"]]
    assert on_case == said + ["bas yahi"]
    assert all(body in received for body in on_case)


async def test_the_reply_follows_the_language_the_caregiver_writes_in(agency: Agency) -> None:
    """Section 3.6: the language of their latest message. Devanagari is Hindi
    for certain, whatever language is on file for them."""
    assert await new_for(agency, "हाँ") == [
        "Mr Sharma के लिए जो काम बताए गए थे, क्या सब हो गए? हाँ या ना लिख दीजिए।"]
    # One word in Latin letters is too little to change on: the language on file.
    assert await new_for(agency, "Yes") == [MORE]
