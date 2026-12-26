"""Spec 011, sections 3.3 and 3.4: the weekly question to a client's family,
and a thank-you that opens nothing. Checks 282 to 294.

Once a week a family is asked how the care has been. "Fine" is saved; their
own words go to the owner whole; wording on a list is handled as before. A
family that only says thank you gets no reply and makes no case.
"""

import asyncio
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from kinshift import care_family, care_weekly, cases, jobs, owner, shift_monitor, tenants
from kinshift.care_family import Visit, Weekly, family_move
from kinshift.care_weekly import AskSeen, ask_move, is_acknowledgement, read_reply
from kinshift.db import Database
from kinshift.templates import TEMPLATES
from tests.agency import ARRIVED, COMING, LEAVING, Agency
from tests.care import HOUR, START, at, care_agency, settings, visit

ASKED = ("Is hafte Mr Sharma ki dekhbhaal kaisi rahi? Theek likh dijiye, ya jo hamein pata "
         "hona chahiye woh yahin likh dijiye.")
AGAIN = "Ek shabd kaafi hai: Theek. Ya jo hamein pata hona chahiye woh likh dijiye."
NOTED = "Dhanyavaad, humne note kar liya hai."
WORDS = "Batane ke liye dhanyavaad. Coordinator ise padhenge."
TOLD = "Batane ke liye dhanyavaad. Coordinator is baare mein aapko call karenge."
WILL_REPLY = "Aapka message mil gaya hai. Coordinator aapse jald baat karenge."
OTHER = (WILL_REPLY + " Yahan aap pooch sakte hain ki kaun aa raha hai, "
         "aur caregiver aa gaye ya nahi.")
EMERGENCY = ("Yeh emergency lag rahi hai. Kripya abhi 112 par call kijiye. "
             "Coordinator ko bata diya gaya hai.")
# The agency was set up on 5 Jan at 5:30 pm. With a week of three days the
# first question is due on 8 Jan at 11:00: 65.5 hours on.
DAYS = 3
DUE = 65.5
OPEN_HOURS = 48


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Mr Sharma has had one visit, and his family's first weekly question is
    due on 8 Jan at 11:00."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True, care_weekly_days=DAYS)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await visit(agency)
    return agency


@pytest.fixture
async def asked(agency: Agency) -> Agency:
    """The same, a few minutes after the question went."""
    await at(agency, DUE + 0.1)
    assert await agency.sent_to(agency.family) == [ASKED]
    return agency


async def questions(agency: Agency) -> list:
    return await agency.all(
        "SELECT id, client_id, family_id, week, state, why, asked_twice, message_id, "
        "answer_message_ids, case_id, asked_at, closes_at, ended_at FROM weekly_questions "
        "ORDER BY seq")


async def question(agency: Agency):
    (row,) = await questions(agency)
    return row


async def timers(agency: Agency) -> list[dict]:
    return [row.payload for row in await agency.all(
        "SELECT payload FROM jobs WHERE tenant_id = :t AND kind = 'weekly_question' "
        "AND status = 'queued' ORDER BY id", t=agency.tenant)]


async def says(agency: Agency, *bodies: str) -> list[str]:
    before = len(await agency.sent_to(agency.family))
    await agency.says(agency.family, *bodies)
    return (await agency.sent_to(agency.family))[before:]


async def another_visit(agency: Agency, starts: float) -> UUID:
    """Meena is booked for a second visit, `starts` hours after START."""
    shift = await agency.add_shift(START + timedelta(hours=starts), agency.meena)
    async with agency.db.transaction(agency.tenant) as conn:
        await shift_monitor.schedule_shift_timers(conn, agency.tenant, shift)
    return shift


# --- reading a reply by counting (section 3.4, rule 7) ----------------------------


@pytest.mark.parametrize("said", [
    "Fine", "fine.", "Theek", "theek hai", "Theek hai ji", "Sab theek hai", "ठीक", "ठीक है",
    "सब ठीक है", "It was good", "Bahut accha raha", "badhiya", "All good", "बढ़िया",
])
def test_a_fine_word_in_five_words_or_fewer_is_a_fine(said: str) -> None:
    assert read_reply(said) == "fine"


@pytest.mark.parametrize("said", [
    "Theek hai par ek baat hai",            # a "but", and six words
    # A "but" in five words or fewer, so that only the "but" makes it words.
    # (The line above is also too long: no test noticed the "but" being dropped.)
    "Theek hai par", "Fine but late", "Accha hai magar der se", "ठीक है लेकिन",
    "theek nahi", "Not good", "ठीक नहीं",     # a "no"
    "Sab theek hai, bas subah thoda jaldi aa jaye",   # more than five words
    "Nurse bahut baat karti hai phone par",
    "nahi",
])
def test_anything_else_with_something_in_it_is_their_own_words(said: str) -> None:
    assert read_reply(said) == "words"


@pytest.mark.parametrize("said", ["kya?", "hmm", "ji", "?", "kaun", "hello ji"])
def test_two_words_or_fewer_and_no_fine_is_nothing(said: str) -> None:
    assert read_reply(said) == "nothing"


# --- a thank-you (section 3.4, rule 8, and checks 292 and 293) ----------------------


@pytest.mark.parametrize("said", [
    "Thank you", "thanks", "ok", "Okay", "theek hai ji", "Theek hai", "धन्यवाद", "शुक्रिया",
    "Thank you so much", "Bahut dhanyavaad", "ok thanks", "🙏", "👍", "Thanks 🙏",
    "thanks🙏🙏", "Noted", "जी धन्यवाद", "Shukriya ji", "ठीक है",
])
def test_check_292_every_word_on_the_list_is_an_acknowledgement(said: str) -> None:
    assert is_acknowledgement([said])


@pytest.mark.parametrize("said", [
    "Ok but she came late", "thanks?", "Thank you so much ji", "thanks for nothing",
    "ok kal kaun aayega", "", "theek nahi", "thank you she was rude", "haan",
])
def test_check_293_anything_more_is_not_an_acknowledgement(said: str) -> None:
    assert not is_acknowledgement([said])


def test_two_messages_are_an_acknowledgement_only_together() -> None:
    assert is_acknowledgement(["ok", "thanks"])
    assert not is_acknowledgement(["ok", "but she came late"])
    assert not is_acknowledgement(["thank you", "so much", "ji ok"])     # six words


# --- whether to ask (section 3.3) ---------------------------------------------------

CAN = AskSeen(completed_visit=True, family=True, clients=1)


def test_the_question_is_asked_when_nothing_stands_in_the_way() -> None:
    assert ask_move(CAN) == (None, "Asked the family how the care has been this week")


def test_the_first_reason_not_to_ask_wins() -> None:
    from dataclasses import replace

    nothing = AskSeen(completed_visit=False, open_case=True, chat_held=True, family=True,
                      clients=2, quiet=True)
    assert ask_move(nothing)[0] == "no_visit"
    assert ask_move(replace(nothing, completed_visit=True))[0] == "care_case"
    assert ask_move(replace(nothing, completed_visit=True, open_case=False))[0] == "chat_held"
    assert ask_move(replace(CAN, clients=2))[0] == "two_clients"
    assert ask_move(replace(CAN, family=False, clients=0))[0] == "no_family"
    assert ask_move(replace(CAN, quiet=True))[0] == "quiet_hours"


# --- the family's move with a weekly question open (section 3.4) ---------------------

BOOKED = Visit(uuid4(), "scheduled", START, uuid4(), "Meena")
LAST = Weekly(last=True)
STANDS = Weekly(last=False)


def made(*bodies: str, weekly: Weekly | None = LAST, visit: Visit | None = BOOKED,
         ) -> tuple[str, str, str | None]:
    move = family_move(bodies, clients=1, visit=visit, weekly=weekly)
    return move.kind, move.say, move.weekly


def test_a_fine_with_the_question_last_said_is_saved() -> None:
    assert made("Theek hai") == ("fine", "care_weekly_noted", "fine")


def test_check_294_the_same_words_with_something_said_since_are_an_acknowledgement() -> None:
    assert made("Theek hai", weekly=STANDS) == ("acknowledged", "", None)
    assert made("Theek hai", weekly=None) == ("acknowledged", "", None)


def test_their_own_words_go_to_the_owner() -> None:
    assert made("Theek hai par ek baat kehni thi") == ("words", "care_weekly_words", "words")
    assert made("Sab chal raha hai lekin subah thoda jaldi aa jayein to accha") == (
        "words", "care_weekly_words", "words")


def test_nothing_in_it_is_asked_again_once_and_then_given_up_on() -> None:
    assert made("kya?") == ("ask_again", "", None)
    assert made("kya?", weekly=Weekly(last=True, asked_twice=True)) == (
        "not_answered", "", "not_answered")


def test_wording_on_a_list_settles_the_week_as_a_problem_whatever_was_last_said() -> None:
    for weekly in (LAST, STANDS):
        assert made("Nurse ne papa par chillaya", weekly=weekly) == (
            "problem", "care_family_told", "problem")
        assert made("Papa gir gaye hain aur saans nahi le rahe", weekly=weekly) == (
            "emergency", "desk_emergency", "problem")
    assert made("Nurse ne papa par chillaya", weekly=None)[2] is None


def test_a_question_about_the_roster_is_answered_and_the_question_stands() -> None:
    assert made("Kaun aa rahi hai?") == ("lookup", "care_who_booked", None)
    assert made("Pahunch gayi kya") == ("lookup", "care_not_arrived", None)
    assert made("Kal ki visit cancel kar dijiye") == ("hand_over", "coordinator_will_reply", None)
    assert made("Bill kitna hua") == ("hand_over", "coordinator_will_reply", None)
    assert made("Kya unhe doctor ko dikhana chahiye") == (
        "hand_over", "coordinator_will_reply", None)


def test_with_nothing_of_ours_last_said_anything_else_is_handed_over_as_before() -> None:
    assert made("Ek baat poochni thi aapse", weekly=None) == (
        "hand_over", "care_family_other", None)
    assert made("Ek baat poochni thi aapse", weekly=STANDS) == (
        "hand_over", "care_family_other", None)


# --- asking (checks 282 and 283) ------------------------------------------------------


async def test_check_282_the_family_is_asked_once_at_the_weekly_time(agency: Agency) -> None:
    (timer,) = await timers(agency)
    assert (timer["client_id"], timer["week"]) == (str(agency.client), 1)
    await at(agency, DUE - 0.1)
    assert await agency.sent_to(agency.family) == []

    await at(agency, DUE + 0.1)

    assert await agency.sent_to(agency.family) == [ASKED]
    row = await question(agency)
    assert (row.client_id, row.family_id, row.week, row.state) == (
        agency.client, agency.family, 1, "open")
    assert (row.closes_at - row.asked_at).total_seconds() == OPEN_HOURS * HOUR
    (step,) = await agency.events("care.weekly_asked")
    assert step.data["message_id"] == row.message_id
    # Next week's timer is set, three days on.
    (following,) = await timers(agency)
    assert following["week"] == 2


async def test_check_282_the_same_timer_run_twice_asks_once(agency: Agency) -> None:
    (timer,) = await timers(agency)
    await agency.advance(DUE * HOUR - 14 * HOUR)     # `visit` left the clock at 14 hours

    async def run() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_weekly.due(conn, agency.tenant, agency.client, 1, timer["due_at"])

    await asyncio.gather(run(), run(), run())
    await agency.worker().run_until_idle()

    assert await agency.sent_to(agency.family) == [ASKED]
    assert len(await questions(agency)) == 1
    assert len(await agency.events("care.weekly_asked")) == 1
    weeks = sorted(timer["week"] for timer in await timers(agency))
    assert weeks == [2], "one timer for next week, however often this week's ran"


async def test_check_282_with_the_weekly_question_off_nothing_is_asked(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await visit(agency)

    await at(agency, DUE + 30)

    assert await timers(agency) == []
    assert await questions(agency) == []
    assert await agency.sent_to(agency.family) == []


async def not_asked(agency: Agency, why: str, said: str) -> None:
    await at(agency, DUE + 0.1)

    row = await question(agency)
    assert (row.state, row.why, row.asked_at, row.message_id) == ("not_asked", why, None, None)
    (step,) = await agency.events("care.weekly_not_asked")
    assert said in step.reason
    assert await agency.events("care.weekly_asked") == []
    (following,) = await timers(agency)
    assert following["week"] == 2, "next week's timer is set whatever happened"


async def test_check_283_no_completed_visit_in_the_week(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True, care_weekly_days=DAYS)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    # Nobody arrives: the visit is never completed.

    await not_asked(agency, "no_visit", "no completed visit")
    assert [body for body in await agency.sent_to(agency.family) if "hafte" in body] == []


async def test_check_283_a_care_case_for_the_client_is_open(agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")

    await not_asked(agency, "care_case", "a care case")
    # The family has the one line about the case, and no question.
    assert ASKED not in await agency.sent_to(agency.family)


async def test_check_283_another_clients_care_case_does_not_stop_the_question(
        agency: Agency) -> None:
    """The case that stops a family's question is one about their own
    client's visit. (An agency with one client cannot get "whose case" wrong,
    and no test noticed any client's open case stopping every question.)"""
    other = (await agency.one(
        "INSERT INTO clients (tenant_id, name, pincode) VALUES (:t, 'Mrs Rao', '560001') "
        "RETURNING id", t=agency.tenant)).id
    theirs = (await agency.one(
        "INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at, ends_at, status, "
        "checked_in_at, checked_out_at) SELECT tenant_id, :c, caregiver_id, starts_at, ends_at, "
        "status, checked_in_at, checked_out_at FROM shifts WHERE id = :s RETURNING id",
        c=other, s=agency.shift)).id
    async with agency.db.transaction(agency.tenant) as conn:
        await cases.note_care(conn, agency.tenant, theirs, agency.meena,
                              "Problem wording in a report after a visit", ["Woh gir gaye"])
    (case,) = await agency.cases(kind="care")
    assert case.shift_id == theirs and case.status == "open"

    await at(agency, DUE + 0.1)

    assert await agency.sent_to(agency.family) == [ASKED]
    assert (await question(agency)).state == "open"


async def test_check_283_the_owner_holds_the_familys_chat(agency: Agency) -> None:
    await agency.act(owner.take_over, agency.family)

    await not_asked(agency, "chat_held", "the owner holds their chat")
    assert await agency.sent_to(agency.family) == []


async def test_check_283_a_family_with_two_clients(agency: Agency) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(
            text("INSERT INTO clients (tenant_id, name, pincode, family_id) "
                 "VALUES (:t, 'Mrs Sharma', '122016', :f)"),
            {"t": agency.tenant, "f": agency.family})

    await not_asked(agency, "two_clients", "two clients")
    assert await agency.sent_to(agency.family) == []


async def test_check_283_a_client_whose_family_was_taken_off_the_file(agency: Agency) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE clients SET family_id = NULL"))

    await not_asked(agency, "no_family", "no family contact on file")


async def test_a_client_with_no_family_gets_no_timer(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True)
    async with db.transaction(tenant) as conn:
        await conn.execute(text("UPDATE clients SET family_id = NULL"))
        await care_weekly.start(conn, tenant)

    assert await timers(agency) == []


async def test_the_first_timers_are_made_in_the_order_of_the_families_phones(
        db: Database, tenant: UUID) -> None:
    """Jobs due at the same moment run in the order they were made, so a whole
    agency's first timers are made in an order a seed fixes: the families'
    phones, and a family with none last. Three families are put on file here
    last phone first, which is the order their rows then sit in the table."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True)
    for phone in ("+919900000009", "+919900000005", "+919900000001"):
        family = (await agency.one(
            "INSERT INTO people (tenant_id, role, name, phone) "
            "VALUES (:t, 'family', :name, :phone) RETURNING id",
            t=tenant, name=f"Family {phone[-1]}", phone=phone)).id
        await agency.one(
            "INSERT INTO clients (tenant_id, name, pincode, family_id) "
            "VALUES (:t, :name, '122016', :f) RETURNING id",
            t=tenant, name=f"Client {phone[-1]}", f=family)

    async with db.transaction(tenant) as conn:
        assert await care_weekly.start(conn, tenant) == 4

    made = await agency.all(
        "SELECT p.phone FROM jobs j "
        "JOIN clients c ON c.id = CAST(j.payload ->> 'client_id' AS uuid) "
        "JOIN people p ON p.id = c.family_id "
        "WHERE j.tenant_id = :t AND j.kind = 'weekly_question' ORDER BY j.id", t=tenant)
    assert [row.phone for row in made] == [
        "+919900000001", "+919900000005", "+919900000009", None]


async def test_the_demo_brings_forward_the_clients_next_timer_and_no_later_one(
        agency: Agency) -> None:
    """A client has one weekly timer waiting, so "which timer" cannot go wrong
    until there are two. A second, for the week after, is put there by hand:
    the family is asked this week's question, not next week's."""
    await at(agency, 20)                                  # half past one the next day
    (this_week,) = await timers(agency)
    a_week_on = datetime.fromisoformat(this_week["due_at"]) + timedelta(days=DAYS)
    async with agency.db.transaction(agency.tenant) as conn:
        await jobs.enqueue(
            conn, agency.tenant, "weekly_question",
            {**this_week, "week": 2, "due_at": a_week_on.isoformat()},
            delay_seconds=(DUE + 24 * DAYS - 20) * HOUR)
        asked = await care_weekly.ask_now(conn, agency.tenant)

    row = await question(agency)
    assert (row.id, row.week, row.state) == (asked, 1, "open")


async def test_the_first_question_is_due_a_week_after_set_up_at_eleven(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)

    due = (await agency.one(
        "SELECT (run_at AT TIME ZONE 'Asia/Kolkata') AS at FROM jobs "
        "WHERE tenant_id = :t AND kind = 'weekly_question'", t=agency.tenant)).at
    assert (due.month, due.day, due.hour, due.minute) == (1, 12, 11, 0)


# --- answering (checks 284 to 290) ----------------------------------------------------


@pytest.mark.parametrize("said", ["Theek hai", "ठीक है", "Fine", "Sab theek hai ji"])
async def test_check_284_a_plain_fine_is_saved_and_thanked(asked: Agency, said: str) -> None:
    replies = await says(asked, said)

    assert replies and replies[0] in TEMPLATES["care_weekly_noted"].values()
    assert len(replies) == 1
    row = await question(asked)
    assert row.state == "fine" and row.ended_at is not None and row.case_id is None
    assert len(row.answer_message_ids) == 1
    (step,) = await asked.events("care.weekly_answered")
    assert step.data["answer"] == "fine"
    assert await asked.cases() == []


@pytest.mark.parametrize("status", ["cancelled", "failed"])
async def test_a_message_of_ours_that_never_went_is_not_the_last_thing_we_said(
        asked: Agency, status: str) -> None:
    """ "Theek hai" answers the question only while the question is the last
    thing the family heard from us. A message that was cancelled or failed
    was never heard, so the question still is. (No test noticed such a
    message being counted.)"""
    from kinshift import gateway

    async with asked.db.transaction(asked.tenant) as conn:
        chat = await gateway.conversation_for(conn, asked.tenant, asked.family)
        message = await gateway.queue_reply(conn, asked.tenant, chat, "Ek aur baat.",
                                            reason="A message for this test")
        await conn.execute(text("UPDATE messages SET status = :s WHERE id = :m"),
                           {"s": status, "m": message})
    await asked.deliver()
    # The send job left it alone: it is still what this test made it.
    left = await asked.one("SELECT status FROM messages WHERE id = :m", m=message)
    assert left.status == status

    replies = await says(asked, "Theek hai")

    assert replies and replies[0] in TEMPLATES["care_weekly_noted"].values()
    assert (await question(asked)).state == "fine"


@pytest.mark.parametrize("said", [
    "Theek hai par subah thoda jaldi aa jayein",
    "Sab chal raha hai bas Meena ji bahut baat karti hain",        # seven words and more
    "Itna accha nahi raha is baar",
])
async def test_check_285_their_own_words_reach_the_owner_whole(asked: Agency, said: str) -> None:
    replies = await says(asked, said)

    assert replies == [WORDS]
    (case,) = await asked.cases(kind="chat")
    assert case.person_id == asked.family
    assert case.reason == "Answered the weekly question in their own words"
    assert [note["messages"] for note in case.notes] == [[said]]
    row = await question(asked)
    assert (row.state, row.case_id) == ("words", case.id)
    assert await asked.cases(kind="care") == []


@pytest.mark.parametrize("said,reply,kind", [
    ("Nurse ne papa par chillaya", TOLD, "care"),
    ("Meena ji der se aati hain", TOLD, "care"),
    ("Papa gir gaye hain aur saans nahi le rahe", EMERGENCY, "care"),
])
async def test_check_286_wording_on_a_list_is_handled_as_before_and_settles_the_week(
        asked: Agency, said: str, reply: str, kind: str) -> None:
    replies = await says(asked, said)

    assert replies == [reply]
    (case,) = await asked.cases(kind=kind)
    assert [note["messages"] for note in case.notes] == [[said]]
    row = await question(asked)
    assert (row.state, row.case_id) == ("problem", case.id)
    # Nothing more is asked that week, whatever they write next.
    assert await says(asked, "kya?") != [AGAIN]
    assert len(await asked.events("care.weekly_asked")) == 1


async def test_check_287_nothing_in_it_is_asked_again_once_and_never_a_third_time(
        asked: Agency) -> None:
    assert await says(asked, "kya?") == [AGAIN]
    row = await question(asked)
    assert (row.state, row.asked_twice) == ("open", True)
    assert len(await asked.events("care.weekly_asked")) == 2

    assert await says(asked, "hmm") == []

    row = await question(asked)
    assert (row.state, row.case_id) == ("not_answered", None)
    assert len(await asked.events("care.weekly_asked")) == 2
    # The question is over: the next "kya" is an ordinary message.
    assert await says(asked, "kya?") == [OTHER]
    assert len(await asked.events("care.weekly_asked")) == 2


async def test_check_287_a_fine_after_the_second_asking_is_saved(asked: Agency) -> None:
    assert await says(asked, "kya?") == [AGAIN]

    assert await says(asked, "Theek") == [NOTED]
    assert (await question(asked)).state == "fine"


async def test_check_288_a_roster_question_is_answered_and_the_question_stands(
        asked: Agency) -> None:
    await another_visit(asked, DUE + 12)

    replies = await says(asked, "Kaun aa rahi hai?")

    assert replies == ["8 Jan, 11:00 pm se shuru hone wali visit ke liye Meena booked hain."]
    assert (await question(asked)).state == "open"
    # And now the roster answer is the last thing said: "theek hai" is thanks for it.
    assert await says(asked, "Theek hai") == []
    assert (await question(asked)).state == "open"
    assert len(await asked.events("care.acknowledged")) == 1


@pytest.mark.parametrize("said", [
    "Kal ki visit cancel kar dijiye", "Is mahine ka bill kitna hua",
    "Kya unhe doctor ko dikhana chahiye",
])
async def test_check_288_a_change_money_and_a_medical_question_are_handed_over(
        asked: Agency, said: str) -> None:
    assert await says(asked, said) == [WILL_REPLY]

    (case,) = await asked.cases(kind="chat")
    assert [note["messages"] for note in case.notes] == [[said]]
    assert (await question(asked)).state == "open"


async def test_check_289_not_answered_in_48_hours_it_is_closed(asked: Agency) -> None:
    await at(asked, DUE + OPEN_HOURS - 0.1)
    assert (await question(asked)).state == "open"

    await at(asked, DUE + OPEN_HOURS + 0.1)

    row = await question(asked)
    assert (row.state, row.case_id) == ("not_answered", None)
    assert await asked.sent_to(asked.family) == [ASKED]
    assert await asked.cases() == []
    (step,) = await asked.events("care.weekly_closed")
    assert "Not answered" in step.reason


async def test_check_289_an_answered_question_is_left_alone_by_its_closing_time(
        asked: Agency) -> None:
    await says(asked, "Theek hai")

    await at(asked, DUE + OPEN_HOURS + 0.1)

    assert (await question(asked)).state == "fine"
    assert await asked.events("care.weekly_closed") == []


async def test_check_290_a_saved_answer_is_never_changed_by_a_later_message(
        asked: Agency) -> None:
    await says(asked, "Theek hai")
    saved = await question(asked)

    replies = await says(asked, "Sach kahun to is baar itna accha nahi raha")

    assert await question(asked) == saved
    # The later words still reach a person.
    assert replies == [OTHER]
    (case,) = await asked.cases(kind="chat")
    assert case.notes[0]["messages"] == ["Sach kahun to is baar itna accha nahi raha"]


async def test_check_290_of_two_batches_at_the_same_moment_one_is_the_answer(
        asked: Agency) -> None:
    conversation = (await asked.one(
        "SELECT id FROM conversations WHERE person_id = :p", p=asked.family)).id
    await asked.say(asked.family, "Theek hai")
    await asked.say(asked.family, "Theek hai par subah thoda jaldi aa jayein")
    first, second = [row.id for row in await asked.all(
        "SELECT m.id FROM messages m WHERE m.conversation_id = :c AND m.direction = 'in' "
        "ORDER BY m.id", c=conversation)]

    async def read(message: int, body: str) -> None:
        async with asked.db.transaction(asked.tenant) as conn:
            await care_family.handle_family(conn, asked.tenant, conversation, asked.family,
                                            [message], [body])

    await asyncio.gather(read(first, "Theek hai"),
                         read(second, "Theek hai par subah thoda jaldi aa jayein"))
    await asked.worker().run_until_idle()

    row = await question(asked)
    assert row.state in ("fine", "words")
    assert len(row.answer_message_ids) == 1, "one batch is the answer, not both"
    assert len(await asked.events("care.weekly_answered")) == 1
    if row.state == "fine":
        # The other batch came after "we have noted that": it reaches a person.
        (case,) = await asked.cases(kind="chat")
        assert case.id != row.case_id


async def test_check_291_the_owner_takes_the_chat_between_the_read_and_the_save(
        asked: Agency) -> None:
    await asked.say(asked.family, "Theek hai")
    typed = await asked.one(
        "SELECT m.id, m.conversation_id FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'in' "
        "ORDER BY m.id DESC LIMIT 1", p=asked.family)
    await asked.act(owner.take_over, asked.family)

    async with asked.db.transaction(asked.tenant) as conn:
        move = await care_family.handle_family(
            conn, asked.tenant, typed.conversation_id, asked.family, [typed.id], ["Theek hai"])

    assert move is None
    assert (await question(asked)).state == "open"
    assert await asked.sent_to(asked.family) == [ASKED]
    assert (await asked.one("SELECT status FROM messages WHERE id = :m",
                            m=typed.id)).status == "held"


async def test_check_291_saving_a_weekly_answer_waits_for_whoever_holds_the_family(
        asked: Agency) -> None:
    from kinshift.locks import lock_person

    await asked.say(asked.family, "Theek hai")
    typed = await asked.one(
        "SELECT m.id, m.conversation_id FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'in' "
        "ORDER BY m.id DESC LIMIT 1", p=asked.family)

    async def save() -> None:
        async with asked.db.transaction(asked.tenant) as conn:
            await care_family.handle_family(
                conn, asked.tenant, typed.conversation_id, asked.family, [typed.id],
                ["Theek hai"])

    async with asked.db.transaction(asked.tenant) as holder:
        await lock_person(holder, asked.family)
        saving = asyncio.create_task(save())
        finished, _ = await asyncio.wait({saving}, timeout=0.5)
        assert not finished, "it waits while the family is held"
        assert (await question(asked)).state == "open"
    await asyncio.wait_for(saving, timeout=10)

    assert (await question(asked)).state == "fine"


async def test_asking_waits_for_whoever_holds_the_family(agency: Agency) -> None:
    from kinshift.locks import lock_person

    (timer,) = await timers(agency)
    await agency.advance(DUE * HOUR - 14 * HOUR)

    async def ask() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_weekly.due(conn, agency.tenant, agency.client, 1, timer["due_at"])

    async with agency.db.transaction(agency.tenant) as holder:
        await lock_person(holder, agency.family)
        asking = asyncio.create_task(ask())
        finished, _ = await asyncio.wait({asking}, timeout=0.5)
        assert not finished, "it waits while the family is held"
        assert await questions(agency) == []
    await asyncio.wait_for(asking, timeout=10)

    assert (await question(agency)).state == "open"


async def test_asking_waits_for_whoever_holds_one_of_the_clients_visits(agency: Agency) -> None:
    """A care case opens under its visit's lock. The weekly timer locks the
    client's visits of the week before it looks for an open care case, so a
    report raising a problem at that moment is seen: the family is not asked
    "how has the care been" a moment before being told the coordinator will
    call. The test holds the visit, sees the asking wait, opens the case and
    lets go."""
    (timer,) = await timers(agency)
    await agency.advance(DUE * HOUR - 14 * HOUR)

    async def ask() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_weekly.due(conn, agency.tenant, agency.client, 1, timer["due_at"])

    async with agency.db.transaction(agency.tenant) as holder:
        await shift_monitor.lock_shift(holder, agency.shift)
        asking = asyncio.create_task(ask())
        finished, _ = await asyncio.wait({asking}, timeout=0.5)
        assert not finished, "it waits while the visit is held"
        await cases.note_care(holder, agency.tenant, agency.shift, agency.meena,
                              "Problem wording in a report after a visit", ["Woh gir gaye"])
    await asyncio.wait_for(asking, timeout=10)

    row = await question(agency)
    assert (row.state, row.why) == ("not_asked", "care_case")
    await agency.deliver()
    assert ASKED not in await agency.sent_to(agency.family)


async def test_asking_does_not_wait_for_another_clients_visit(agency: Agency) -> None:
    """Only this client's visits are locked: a second client's visit held by
    someone else does not keep this family waiting."""
    other = (await agency.one(
        "INSERT INTO clients (tenant_id, name, pincode) VALUES (:t, 'Mrs Rao', '560001') "
        "RETURNING id", t=agency.tenant)).id
    theirs = (await agency.one(
        "INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at, ends_at, status, "
        "checked_in_at, checked_out_at) SELECT tenant_id, :c, caregiver_id, starts_at, ends_at, "
        "status, checked_in_at, checked_out_at FROM shifts WHERE id = :s RETURNING id",
        c=other, s=agency.shift)).id
    (timer,) = await timers(agency)
    await agency.advance(DUE * HOUR - 14 * HOUR)

    async with agency.db.transaction(agency.tenant) as holder:
        await shift_monitor.lock_shift(holder, theirs)
        async with agency.db.transaction(agency.tenant) as conn:
            await asyncio.wait_for(
                care_weekly.due(conn, agency.tenant, agency.client, 1, timer["due_at"]),
                timeout=10)

    assert (await question(agency)).state == "open"


async def test_a_question_still_open_when_the_next_is_due_is_closed_first(
        db: Database, tenant: UUID) -> None:
    """With a week shorter than the time a question stays open, last week's
    is closed as not answered before this week's is decided: a family answers
    one question at a time."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True, care_weekly_days=1,
                   care_weekly_open_seconds=60 * HOUR)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await visit(agency)
    await at(agency, 17.6)                  # 6 Jan, 11:06: asked
    assert (await question(agency)).state == "open"

    await at(agency, 41.6)                  # 7 Jan, 11:06: the next week's timer

    first, second = await questions(agency)
    assert (first.week, first.state) == (1, "not_answered")
    assert (second.week, second.state, second.why) == (2, "not_asked", "no_visit")


async def test_check_281_another_agency_sees_none_of_the_weekly_questions(asked: Agency) -> None:
    assert len(await questions(asked)) == 1

    async with asked.db.transaction() as conn:
        other = await tenants.create(conn, name="Other agency", kind="test",
                                     clock_mode="manual", manual_now=START)
    try:
        async with asked.db.transaction(other) as conn:
            rows = (await conn.execute(text("SELECT count(*) FROM weekly_questions"))).scalar_one()
            assert rows == 0
    finally:
        async with asked.db.transaction() as conn:
            await tenants.delete(conn, other)


# --- a thank-you (checks 292 to 294) --------------------------------------------------


@pytest.mark.parametrize("said", ["Thank you", "ok", "theek hai ji", "धन्यवाद", "🙏"])
async def test_check_292_a_thank_you_gets_no_reply_and_makes_no_case(
        db: Database, tenant: UUID, said: str) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await visit(agency)
    for answer in ("Haan", "Haan", "Nahi"):
        await agency.says(agency.meena, answer)
    (note,) = await agency.sent_to(agency.family)

    assert await says(agency, said) == []

    assert await agency.cases() == []
    (step,) = await agency.events("care.acknowledged")
    kept = await agency.one(
        "SELECT m.id, m.status, m.body FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'in'",
        p=agency.family)
    assert (kept.status, kept.body) == ("processed", said)
    assert step.data["message_ids"] == [kept.id]
    assert await agency.sent_to(agency.family) == [note]


@pytest.mark.parametrize("said,sentence,kind", [
    ("Ok but she came late", "care_family_told", "care"),
    ("thanks?", "care_family_other", "chat"),
    ("Thank you so much ji", "care_family_other", "chat"),
    ("thanks for nothing", "care_family_other", "chat"),
])
async def test_check_293_anything_more_than_thanks_reaches_the_owner(
        db: Database, tenant: UUID, said: str, sentence: str, kind: str) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)

    (reply,) = await says(agency, said)
    assert reply in TEMPLATES[sentence].values()

    (case,) = await agency.cases(kind=kind)
    assert [note["messages"] for note in case.notes] == [[said]]
    assert await agency.events("care.acknowledged") == []


async def test_check_294_theek_hai_after_the_question_is_a_fine(asked: Agency) -> None:
    assert await says(asked, "Theek hai") == [NOTED]
    assert (await question(asked)).state == "fine"
    assert await asked.events("care.acknowledged") == []


async def test_words_written_before_the_question_was_asked_are_not_its_answer(
        agency: Agency) -> None:
    """"The last thing said" goes by the message's id, and so does "said after
    it". A family writes "Theek hai" a moment before the weekly timer comes
    due, and the question is asked before their message is read. Their words
    are older than the question: they are a thank-you, and the question
    stands. (Looked for after the simulator's seed 200, 26 Dec 2026.)"""
    (timer,) = await timers(agency)
    await agency.advance(DUE * HOUR - 14 * HOUR)
    await agency.say(agency.family, "Theek hai")
    async with agency.db.transaction(agency.tenant) as conn:
        await care_weekly.due(conn, agency.tenant, agency.client, 1, timer["due_at"])

    await agency.deliver()

    assert await agency.sent_to(agency.family) == [ASKED]
    assert (await question(agency)).state == "open"
    assert len(await agency.events("care.acknowledged")) == 1

    assert await says(agency, "Theek hai") == [NOTED], "written after it, it is the answer"
    assert (await question(agency)).state == "fine"


async def test_check_294_after_a_note_sent_since_it_is_an_acknowledgement(
        db: Database, tenant: UUID) -> None:
    """The question is asked at 11:00 during Meena's second visit. The note
    about that visit goes in the evening. "Theek hai" then answers the note,
    not the question, and the question stands."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True, care_weekly_days=DAYS, care_notes=True)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await visit(agency)
    await at(agency, 14.6)                      # the first visit's note has gone
    second = DUE - 3                            # 8 Jan, 8:00 am
    await another_visit(agency, second)
    await at(agency, second - 1.5)
    await agency.says(agency.meena, COMING)
    await at(agency, second)
    await agency.says(agency.meena, ARRIVED)
    await at(agency, DUE + 0.1)
    said = await agency.sent_to(agency.family)
    assert said[-1] == ASKED
    await at(agency, second + 11)
    await agency.says(agency.meena, LEAVING)
    for answer in ("Haan", "Haan", "Nahi"):
        await agency.says(agency.meena, answer)
    assert len(await agency.sent_to(agency.family)) == len(said) + 1, "the second note"

    assert await says(agency, "Theek hai") == []

    (row,) = await questions(agency)
    assert row.state == "open"
    assert len(await agency.events("care.acknowledged")) == 1
