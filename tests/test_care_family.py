"""Spec 010, section 3.10: a client's family writes in. Checks 248 to 256.

Who is coming and whether she has arrived are looked up in the shifts table.
A problem or a complaint goes to the owner with their words. Everything else
is handed over. Nothing is told to a family about what happened on a visit.
"""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from kinshift import care_family, shift_monitor
from kinshift.care_family import FamilyMove, Visit, family_move
from kinshift.db import Database
from tests.agency import ARRIVED, CANCEL, COMING, Agency
from tests.care import ENDS, START, arrive, at, care_agency, visit

WILL_REPLY = "Aapka message mil gaya hai. Coordinator aapse jald baat karenge."
OTHER = (WILL_REPLY + " Yahan aap pooch sakte hain ki kaun aa raha hai, "
         "aur caregiver aa gaye ya nahi.")
TOLD = "Batane ke liye dhanyavaad. Coordinator is baare mein aapko call karenge."
EMERGENCY = ("Yeh emergency lag rahi hai. Kripya abhi 112 par call kijiye. "
             "Coordinator ko bata diya gaya hai.")
LINE = "Mr Sharma ki 5 Jan, 8:30 pm ki visit ke baare mein coordinator aapko call karenge."


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Meena is booked for Mr Sharma tonight at 8:30. Amit is his family."""
    return await care_agency(db, tenant)


async def asks(agency: Agency, *bodies: str, person: UUID | None = None) -> list[str]:
    person = person or agency.family
    before = len(await agency.sent_to(person))
    await agency.says(person, *bodies)
    return (await agency.sent_to(person))[before:]


# --- the move, with no database (section 3.10) ----------------------------------

BOOKED = Visit(uuid4(), "scheduled", START, uuid4(), "Meena")
HERE = Visit(uuid4(), "checked_in", START, uuid4(), "Meena", START)
NOBODY = Visit(uuid4(), "searching", START)


def made(*bodies: str, clients: int = 1, visit: Visit | None = BOOKED) -> tuple[str, str]:
    move: FamilyMove = family_move(bodies, clients=clients, visit=visit)
    return move.kind, move.say


@pytest.mark.parametrize("words", [
    "Kaun aa rahi hai?", "who is coming tonight", "aaj kon aayega", "Kab aayegi nurse?",
    "What time is the visit", "कौन आ रही है", "कितने बजे आएगी",
])
def test_who_or_when_is_a_lookup(words: str) -> None:
    assert made(words) == ("lookup", "care_who_booked")
    assert made(words, visit=HERE) == ("lookup", "care_who_now")
    assert made(words, visit=NOBODY) == ("lookup", "care_who_arranging")
    assert made(words, visit=None) == ("hand_over", "coordinator_will_reply")
    assert made(words, clients=2) == ("hand_over", "coordinator_will_reply")


@pytest.mark.parametrize("words", [
    "Pahunch gayi kya", "has she arrived", "Aa gayi kya nurse", "पहुँच गई क्या",
])
def test_has_she_arrived_is_a_lookup(words: str) -> None:
    assert made(words) == ("lookup", "care_not_arrived")
    assert made(words, visit=HERE) == ("lookup", "care_arrived")
    assert made(words, visit=NOBODY) == ("lookup", "care_who_arranging")


@pytest.mark.parametrize("words,kind,say", [
    ("Papa gir gaye hain aur saans nahi le rahe", "emergency", "desk_emergency"),
    ("Kal nurse ne papa par chillaya", "problem", "care_family_told"),
    ("Mummy ko kal se bukhar hai, kisi ne bataya nahi", "problem", "care_family_told"),
    ("I am not happy with the service", "problem", "care_family_told"),
    ("Nurse roz der se aati hai", "problem", "care_family_told"),
    ("Kal ki visit cancel kar dijiye", "hand_over", "coordinator_will_reply"),
    ("Is mahine ka bill kitna hua?", "hand_over", "coordinator_will_reply"),
    ("Doctor ne diet ke baare mein kya kaha tha?", "hand_over", "coordinator_will_reply"),
    ("Namaste, aap kaise hain", "hand_over", "care_family_other"),
])
def test_the_first_rule_that_applies_wins(words: str, kind: str, say: str) -> None:
    assert made(words) == (kind, say)


def test_a_problem_beside_a_question_is_a_problem() -> None:
    """The order of the rules: what must reach a person comes before a lookup."""
    assert made("Kaun aa rahi hai? Kal wali ne papa par chillaya tha") == (
        "problem", "care_family_told")
    assert made("Pahunch gayi kya? Papa behosh ho gaye hain") == (
        "emergency", "desk_emergency")


def test_every_sentence_a_family_can_be_sent_is_on_the_list() -> None:
    from kinshift import care_notes
    from kinshift.care_weekly import Weekly

    said = {family_move([words], clients=clients, visit=seen).say
            for words in ("Kaun aa rahi hai", "Pahunch gayi kya", "bukhar hai", "behosh",
                          "bill", "namaste")
            for clients in (1, 2) for seen in (BOOKED, HERE, NOBODY, None)}
    # Spec 011: the two replies to a weekly answer. A thank-you, and a reply
    # with nothing in it, say no fixed sentence of this list.
    said |= {family_move([words], clients=1, visit=BOOKED, weekly=Weekly(last=True)).say
             for words in ("Theek hai", "Theek hai par subah thoda jaldi aa jayein")}
    assert family_move(["Thank you"], clients=1, visit=BOOKED).say == ""

    assert said <= set(care_family.SENTENCES)
    # The family's line and the note after a visit are sent by their timers.
    assert said | {"care_family_line", *care_notes.SENTENCES.values()} == set(
        care_family.SENTENCES)


# --- through the read job ---------------------------------------------------------


async def test_check_248_who_is_coming_is_answered_from_the_shifts_table(
        agency: Agency) -> None:
    assert await asks(agency, "Kaun aa rahi hai?") == [
        "5 Jan, 8:30 pm se shuru hone wali visit ke liye Meena booked hain."]
    assert await asks(agency, "who is coming tonight") == [
        "Meena is booked for the visit starting 5 Jan, 8:30 pm."]

    assert agency.reader.calls == [] and agency.desk.calls == [], "code reads a family"
    assert await agency.cases() == []


async def test_check_248_a_shift_with_nobody_yet_says_a_caregiver_is_being_arranged(
        agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    assert (await agency.shift_row()).caregiver_id is None

    assert await asks(agency, "Kaun aa rahi hai?") == [
        "5 Jan, 8:30 pm se shuru hone wali visit ke liye caregiver ka intezaam ho raha hai. "
        "Kaun aayega, yeh coordinator aapko batayenge."]


async def test_check_248_a_visit_being_covered_names_nobody_whatever_its_row_still_holds(
        agency: Agency) -> None:
    """Whether somebody is booked is the visit's status, not whether a name is
    still written on its row. Every step that opens a visit clears the
    caregiver today, so this row is put in place by hand: it is the second
    line for the day one of them does not. (Found by a deliberate break,
    26 Dec 2026: nothing noticed the status being ignored.)"""
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE shifts SET status = 'searching' WHERE id = :s"),
                           {"s": agency.shift})
    assert (await agency.shift_row()).caregiver_id == agency.meena

    assert await asks(agency, "Kaun aa rahi hai?") == [
        "5 Jan, 8:30 pm se shuru hone wali visit ke liye caregiver ka intezaam ho raha hai. "
        "Kaun aayega, yeh coordinator aapko batayenge."]
    (step,) = await agency.events("care.answered_family")
    assert step.data["caregiver_id"] is None and step.data["sentence"] == "care_who_arranging"


async def test_check_248_a_visit_whose_time_is_over_is_not_the_one_they_are_told_about(
        agency: Agency) -> None:
    """Nobody was found for last night. The morning after, "who is coming?"
    is about tonight's visit. Only a visit somebody checked in to is ever
    marked completed, so a visit nobody covered keeps its status for good:
    it is over because its end time has passed. (Found by a deliberate break,
    26 Dec 2026.)"""
    await agency.says(agency.meena, CANCEL)
    tonight = await agency.add_shift(START + timedelta(hours=27), agency.spare[0])
    await at(agency, ENDS + 1)
    assert (await agency.shift_row()).status != "completed"
    name = (await agency.one("SELECT name FROM people WHERE id = :p", p=agency.spare[0])).name

    assert await asks(agency, "Kaun aa rahi hai?") == [
        f"6 Jan, 8:30 pm se shuru hone wali visit ke liye {name} booked hain."]
    (step,) = await agency.events("care.answered_family")
    assert step.data["shift_id"] == str(tonight)


async def test_check_248_a_caregiver_who_is_there_now(agency: Agency) -> None:
    await arrive(agency)

    assert await asks(agency, "Kaun aayi hai aaj?") == [
        "Meena abhi Mr Sharma ke saath hain, check-in 8:30 pm par hua tha."]


async def test_check_249_has_she_arrived_is_the_check_in_time_or_not_yet(
        agency: Agency) -> None:
    assert await asks(agency, "Pahunch gayi kya?") == [
        "Meena ka check-in abhi tak hua nahi hai."]

    await arrive(agency)

    assert await asks(agency, "Pahunch gayi kya?") == ["Meena ka check-in 8:30 pm par hua."]
    # In the language on file for them, when code cannot tell it from the words.
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE people SET language = 'english' WHERE id = :p"),
                           {"p": agency.family})
    assert await asks(agency, "Has she arrived yet?") == ["Meena checked in at 8:30 pm."]


async def test_check_249_the_time_given_is_when_she_checked_in_not_when_the_visit_starts(
        agency: Agency) -> None:
    """In the other tests she arrives as the visit starts, so the two times
    are the same and either would pass. Here she is ten minutes late. (Found
    by a deliberate break, 26 Dec 2026.)"""
    await at(agency, 1)
    await agency.says(agency.meena, COMING)
    await at(agency, 3 + 10 / 60)
    await agency.says(agency.meena, ARRIVED)
    assert (await agency.shift_row()).status == "checked_in"

    assert await asks(agency, "Pahunch gayi kya?") == ["Meena ka check-in 8:40 pm par hua."]
    assert await asks(agency, "Kaun aayi hai aaj?") == [
        "Meena abhi Mr Sharma ke saath hain, check-in 8:40 pm par hua tha."]


async def test_check_248_a_lookup_is_answered_every_time_it_is_asked(agency: Agency) -> None:
    """"A person will be in touch" is not said twice within a minute. An
    answer from the roster is: the roster may have changed, and silence would
    read as nobody knowing. (Found by a deliberate break, 26 Dec 2026.)"""
    booked = "5 Jan, 8:30 pm se shuru hone wali visit ke liye Meena booked hain."
    not_yet = "Meena ka check-in abhi tak hua nahi hai."

    assert await asks(agency, "Kaun aa rahi hai?") == [booked]
    assert await asks(agency, "Kaun aa rahi hai?") == [booked]
    assert await asks(agency, "Pahunch gayi kya?") == [not_yet]
    assert await asks(agency, "Pahunch gayi kya?") == [not_yet]
    assert len(await agency.events("care.answered_family")) == 4


TABLES = ("shifts", "offers", "cases", "clients", "people", "shift_reports",
          "shift_report_answers", "enquiries")


async def rows(agency: Agency) -> dict[str, list]:
    return {table: [tuple(row) for row in await agency.all(
        f"SELECT * FROM {table} ORDER BY id")] for table in TABLES}  # noqa: S608


async def test_check_250_a_lookup_changes_nothing_but_the_message_the_reply_and_one_step(
        agency: Agency) -> None:
    await arrive(agency)
    before, steps = await rows(agency), await agency.events()
    jobs = len(await agency.all("SELECT 1 FROM jobs WHERE tenant_id = :t AND kind NOT IN "
                                "('read_conversation', 'send_message')", t=agency.tenant))

    await asks(agency, "Kaun aayi hai?")
    await asks(agency, "Pahunch gayi kya?")

    assert await rows(agency) == before
    new = [step for step in (await agency.events())[len(steps):]
           if not step.type.startswith(("message.", "conversation."))]
    assert [step.type for step in new] == ["care.answered_family"] * 2
    assert new[0].data["shift_id"] == str(agency.shift)
    assert new[0].data["caregiver_id"] == str(agency.meena)
    assert new[0].data["family_id"] == str(agency.family)
    assert jobs == len(await agency.all(
        "SELECT 1 FROM jobs WHERE tenant_id = :t AND kind NOT IN "
        "('read_conversation', 'send_message')", t=agency.tenant))


@pytest.mark.parametrize("words,reason", [
    ("Kal nurse ne papa par chillaya, yeh bilkul theek nahi hai", "reported a problem"),
    ("I am not happy, she came late again", "complained"),
])
async def test_check_251_a_complaint_opens_a_care_case_on_the_latest_visit_with_their_words(
        agency: Agency, words: str, reason: str) -> None:
    await visit(agency)

    assert await asks(agency, words) in ([TOLD], [
        "Thank you for telling us. The coordinator will call you about this."])

    (case,) = await agency.cases(kind="care")
    assert (case.shift_id, case.person_id) == (agency.shift, agency.family)
    assert reason in case.reason
    assert case.notes == [{**case.notes[0], "by": str(agency.family), "messages": [words]}]
    told = await agency.one("SELECT family_told_at AS told, family_line_due_at AS due "
                            "FROM cases WHERE id = :c", c=case.id)
    assert told.told is not None and told.due is None, "told now: no timer is needed"
    assert await agency.cases(kind="chat") == []


async def test_check_251_a_complaint_is_not_put_on_a_visit_nobody_has_arrived_for(
        agency: Agency) -> None:
    """The next visit has started on paper and nobody has checked in. What
    the family complains about happened on the last visit somebody was at.
    (Found by a deliberate break, 26 Dec 2026: with one visit in every test,
    "the latest visit" could not be the wrong one.)"""
    await visit(agency)
    later = await agency.add_shift(START + timedelta(hours=ENDS + 1), agency.spare[0])
    await at(agency, ENDS + 1.1)
    assert (await agency.shift_row(later)).status == "scheduled"

    assert await asks(agency, "Kal nurse ne papa par chillaya, yeh bilkul theek nahi hai") == [
        TOLD]

    (case,) = await agency.cases(kind="care")
    assert case.shift_id == agency.shift


async def test_check_251_an_earlier_timer_for_that_case_then_sends_nothing(
        agency: Agency) -> None:
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    (case,) = await agency.cases(kind="care")

    assert await asks(agency, "Papa bata rahe hain ki nurse ne unhe daanta") == [TOLD]
    await at(agency, ENDS + 6)

    assert await agency.sent_to(agency.family) == [TOLD], "the line would say it twice"
    assert LINE not in await agency.sent_to(agency.family)
    assert await agency.events("care.family_told") == []
    (still,) = await agency.cases(kind="care")
    assert still.id == case.id and len(still.notes) == 2


async def test_check_252_emergency_wording_from_a_family_the_112_sentence_and_a_case(
        agency: Agency) -> None:
    await arrive(agency)

    assert await asks(agency, "Papa gir gaye hain aur saans nahi le rahe") == [EMERGENCY]

    (case,) = await agency.cases(kind="care")
    assert case.shift_id == agency.shift and "Emergency wording" in case.reason
    assert case.notes[0]["messages"] == ["Papa gir gaye hain aur saans nahi le rahe"]


async def test_check_252_an_emergency_with_no_visit_to_put_it_on_still_gets_a_case(
        agency: Agency) -> None:
    # Nothing has started yet: there is no visit a care case could be about.
    assert await asks(agency, "Papa behosh ho gaye hain") == [EMERGENCY]

    (case,) = await agency.cases(kind="chat")
    assert "Emergency wording" in case.reason
    assert case.notes[-1]["messages"] == ["Papa behosh ho gaye hain"]


@pytest.mark.parametrize("words,reason", [
    ("Kal ki visit cancel kar dijiye", "Asked to change a visit"),
    ("Is mahine ka bill kitna hua?", "Asked about money"),
    ("Doctor ne diet ke baare mein kya kaha tha?", "Asked a medical question"),
])
async def test_check_253_a_change_money_and_a_medical_question_are_handed_over(
        agency: Agency, words: str, reason: str) -> None:
    before = await agency.shift_row()

    assert await asks(agency, words) == [WILL_REPLY]

    (case,) = await agency.cases(kind="chat")
    assert case.reason == reason and case.person_id == agency.family
    assert case.notes[-1]["messages"] == [words]
    assert await agency.shift_row() == before, "a visit is not changed by chat"
    assert await agency.cases(kind="care") == []


async def test_check_254_anything_else_is_handed_over_and_told_what_can_be_asked(
        agency: Agency) -> None:
    assert await asks(agency, "Namaste, aap kaise hain") == [OTHER]

    (case,) = await agency.cases(kind="chat")
    assert case.notes[-1]["messages"] == ["Namaste, aap kaise hain"]
    # Within a minute it is not said again; the words still reach the owner.
    assert await asks(agency, "Hello?") == []
    (case,) = await agency.cases(kind="chat")
    assert [note["messages"] for note in case.notes][-1] == ["Hello?"]


async def test_check_255_a_family_is_answered_only_about_its_own_client(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant, spares=1)
    other_family, other_client = uuid4(), uuid4()
    async with db.transaction(tenant) as conn:
        await conn.execute(
            text("INSERT INTO people (id, tenant_id, role, name, phone) "
                 "VALUES (:p, :t, 'family', 'Bina', '+919800000777')"),
            {"p": other_family, "t": tenant})
        await conn.execute(
            text("INSERT INTO clients (id, tenant_id, name, pincode, family_id) "
                 "VALUES (:c, :t, 'Mrs Kapoor', '122016', :p)"),
            {"c": other_client, "t": tenant, "p": other_family})
        await conn.execute(
            text("INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at, ends_at) "
                 "VALUES (:t, :c, :g, :s, :e)"),
            {"t": tenant, "c": other_client, "g": agency.spare[0],
             "s": START + timedelta(hours=1), "e": START + timedelta(hours=9)})
    spare = (await agency.one("SELECT name FROM people WHERE id = :p", p=agency.spare[0])).name

    (amit,) = await asks(agency, "Kaun aa rahi hai?")
    (bina,) = await asks(agency, "Kaun aa rahi hai?", person=other_family)

    assert "Meena" in amit and spare not in amit and "8:30 pm" in amit
    assert spare in bina and "Meena" not in bina and "6:30 pm" in bina


async def test_check_255_a_family_on_file_for_two_clients_is_handed_over(
        agency: Agency) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(
            text("INSERT INTO clients (tenant_id, name, pincode, family_id) "
                 "VALUES (:t, 'Mrs Sharma', '122016', :p)"),
            {"t": agency.tenant, "p": agency.family})

    assert await asks(agency, "Kaun aa rahi hai?") == [WILL_REPLY]

    (case,) = await agency.cases(kind="chat")
    assert "2 clients" in case.reason


async def test_a_question_with_no_visit_in_the_next_36_hours_is_handed_over(
        agency: Agency) -> None:
    await visit(agency)

    assert await asks(agency, "Kal kaun aayega?") == [WILL_REPLY]

    (case,) = await agency.cases(kind="chat")
    assert "none is on the roster" in case.reason


async def test_check_256_a_family_that_is_nobodys_contact_is_answered_as_before(
        agency: Agency) -> None:
    stranger = uuid4()
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(
            text("INSERT INTO people (id, tenant_id, role, name, phone) "
                 "VALUES (:p, :t, 'family', 'Chetan', '+919800000778')"),
            {"p": stranger, "t": agency.tenant})

    assert await asks(agency, "Kaun aa rahi hai?", person=stranger) == [WILL_REPLY]

    (case,) = await agency.cases(kind="chat")
    assert case.reason == "A message arrived from someone with nothing open"
    assert await agency.events("care.answered_family") == []


async def test_while_the_owner_holds_a_familys_chat_nothing_is_answered(agency: Agency) -> None:
    from kinshift import owner

    await agency.act(owner.take_over, agency.family)

    assert await asks(agency, "Kaun aa rahi hai?") == []
    assert await agency.events("care.answered_family") == []


async def test_the_owner_takes_a_familys_chat_between_the_read_and_the_save(
        agency: Agency) -> None:
    """The job looks first and saves afterwards. A chat the owner took over in
    between is found held under the person's lock, and nothing is answered.
    (Found by a deliberate break, 26 Dec 2026.)"""
    from kinshift import owner

    await agency.say(agency.family, "Kaun aa rahi hai?")
    typed = await agency.one(
        "SELECT m.id, m.conversation_id FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'in' "
        "ORDER BY m.id DESC LIMIT 1", p=agency.family)
    await agency.act(owner.take_over, agency.family)
    sent = len(await agency.sent_to(agency.family))

    async with agency.db.transaction(agency.tenant) as conn:
        move = await care_family.handle_family(
            conn, agency.tenant, typed.conversation_id, agency.family, [typed.id],
            ["Kaun aa rahi hai?"])

    assert move is None
    assert await agency.events("care.answered_family") == []
    assert (await agency.sent_to(agency.family))[sent:] == []
    assert (await agency.one("SELECT status FROM messages WHERE id = :m",
                             m=typed.id)).status == "held"


async def test_an_answer_from_the_roster_waits_for_whoever_holds_the_visit(
        agency: Agency) -> None:
    """One lock order, the person and then the shift (`locks.py`). A cancel
    and "who is coming?" at the same moment happen one at a time, so "Meena is
    booked" can never land on the timeline after her cancellation. Rule I27
    reads the timeline's order as the truth and depends on this."""
    async def ask() -> None:
        await agency.says(agency.family, "Kaun aa rahi hai?")

    async with agency.db.transaction(agency.tenant) as holder:
        await shift_monitor.lock_shift(holder, agency.shift)
        asking = asyncio.create_task(ask())
        finished, _ = await asyncio.wait({asking}, timeout=0.5)
        assert not finished, "it waits while the visit is held"
        assert await agency.events("care.answered_family") == []
    await asyncio.wait_for(asking, timeout=10)

    assert len(await agency.events("care.answered_family")) == 1


async def test_a_hand_over_does_not_wait_for_the_visit(agency: Agency) -> None:
    """Only an answer from the roster needs the visit. A question about money
    is handed over while the visit is held by something else."""
    async with agency.db.transaction(agency.tenant) as holder:
        await shift_monitor.lock_shift(holder, agency.shift)
        await asyncio.wait_for(agency.says(agency.family, "Bill kitna hua?"), timeout=10)

    assert (await agency.sent_to(agency.family))[-1] == WILL_REPLY
