"""Spec 011, section 3.2: the note a client's family gets after a visit.
Checks 268 to 281.

One note for a completed booking: who came and when, from the shift's own
row. "Told us the visit went as usual" only after three plain answers and
only if the visit never had a care case. A care case the family will hear
about holds the note until the owner closes it.
"""

import asyncio
from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import care_notes, owner, shift_monitor, tenants
from kinshift.care_notes import Seen, note_move
from kinshift.db import Database
from kinshift.locks import lock_person
from tests.agency import ARRIVED, CANCEL, LEAVING, YES, Agency
from tests.care import ENDS, START, arrive, at, care_agency, settings, visit

WHO = "5 Jan, 8:30 pm ki visit mein Meena Mr Sharma ke saath rahe: check-in 8:30 pm par hua"
NOTE = WHO + ", check-out 7:30 am par."
TOLD_US = " Unhone bataya ki visit roz jaisi rahi aur bataye gaye sab kaam ho gaye."
NOTE_USUAL = NOTE + TOLD_US
BOOKED = WHO + ". Visit 8:30 am tak booked thi."
LINE = "Mr Sharma ki 5 Jan, 8:30 pm ki visit ke baare mein coordinator aapko call karenge."
FAMILY_TOLD = "Batane ke liye dhanyavaad. Coordinator is baare mein aapko call karenge."
# The visit ends an hour before the shift's end time, at 7:30 am in India.
LEFT = ENDS - 1
# Their own words, with nothing a list would catch.
OWN_WORDS = "Aaj unke bete ghar par the to maine kaam jaldi nipta diya tha"


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Meena has just left Mr Sharma's visit, and is asked the first question."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await visit(agency)
    return agency


async def plain(agency: Agency) -> None:
    for answer in ("Haan", "Haan", "Nahi"):
        await agency.says(agency.meena, answer)


async def notes(agency: Agency) -> list:
    return await agency.all(
        "SELECT id, shift_id, booking, state, waiting_for, why, told_us, message_id, "
        "decided_at FROM visit_notes ORDER BY seq")


async def note(agency: Agency):
    (row,) = await notes(agency)
    return row


async def care_case(agency: Agency, status: str = "open"):
    (case,) = await agency.cases(status=status, kind="care")
    return case


# --- the move, with no database (section 3.2) -------------------------------------

# A completed booking, a family, a report with three plain answers, daytime.
FINE = Seen(completed=True, family=True, plain=True)


def made(**changed) -> tuple[str, str | None, bool]:
    move = note_move(replace(FINE, **changed))
    return move.kind, move.why, move.told_us


def test_three_plain_answers_and_no_case_send_the_note_with_told_us() -> None:
    assert made() == ("send", None, True)


def test_anything_else_sends_who_and_when_only() -> None:
    assert made(plain=False) == ("send", None, False)
    # A case raised only by their own words holds nothing, and takes "told us" out.
    assert made(ever_case=True) == ("send", None, False)
    assert made(plain=False, ever_case=True) == ("send", None, False)


def test_the_first_rule_that_applies_wins() -> None:
    everything = dict(decided=True, family=False, chat_held=True, case_waits=True,
                      owner_spoke=True, quiet=True, ever_case=True)
    assert made(**everything)[0] == "nothing"
    del everything["decided"]
    assert made(**everything)[:2] == ("not_sent", "no_family")
    del everything["family"]
    assert made(**everything)[:2] == ("not_sent", "chat_held")
    del everything["chat_held"]
    assert made(**everything)[0] == "hold"
    del everything["case_waits"]
    assert made(**everything)[:2] == ("not_sent", "owner_spoke")
    del everything["owner_spoke"]
    assert made(**everything)[0] == "wait"
    del everything["quiet"]
    assert made(**everything) == ("send", None, False)


def test_a_booking_that_did_not_complete_has_no_note() -> None:
    assert made(completed=False)[0] == "nothing"


def test_a_hold_is_said_once() -> None:
    assert note_move(replace(FINE, case_waits=True, ever_case=True)).say
    assert not note_move(replace(FINE, case_waits=True, ever_case=True,
                                 waiting_for="case")).say


def test_quiet_hours_move_it_to_six_once() -> None:
    assert made(quiet=True)[0] == "wait"
    # Another timer for the same note, while it waits for six: nothing.
    assert made(quiet=True, waiting_for="six")[0] == "nothing"
    # The timer that was set for six sends it, whatever the hour says.
    assert made(quiet=True, waiting_for="six", at_six=True) == ("send", None, True)


# --- the note (checks 268 to 272) ---------------------------------------------------


async def test_check_268_three_plain_answers_send_one_note_with_told_us(agency: Agency) -> None:
    await plain(agency)

    assert await agency.sent_to(agency.family) == [NOTE_USUAL]
    sent = await note(agency)
    assert (sent.state, sent.told_us, sent.shift_id) == ("sent", True, agency.shift)
    (step,) = await agency.events("care.note_sent")
    assert step.data["told_us"] is True
    assert step.data["message_id"] == sent.message_id
    assert step.data["caregiver_id"] == str(agency.meena)


async def test_check_268_with_notes_off_nothing_new_happens(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)
    await plain(agency)
    await at(agency, LEFT + 2)

    assert await agency.sent_to(agency.family) == []
    assert await notes(agency) == []
    jobs = await agency.all("SELECT 1 FROM jobs WHERE tenant_id = :t AND kind = 'visit_note'",
                            t=agency.tenant)
    assert jobs == []
    assert [event.type for event in await agency.events()
            if event.type.startswith("care.note")] == []


async def test_check_268_notes_need_reports_to_be_on(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant, reports=False)
    await settings(db, tenant, care_notes=True)
    await visit(agency)
    await at(agency, LEFT + 2)

    assert await agency.sent_to(agency.family) == []
    assert await notes(agency) == []


async def test_check_268_reports_switched_off_before_its_timer_means_no_note(
        agency: Agency) -> None:
    """Notes are on only where reports are. Here the report opened and set
    the note's timer, and the agency turned reports off before it ran. (No
    test noticed `facts_from` reading the notes setting alone: with reports
    off from the start there is no report to set a timer.)"""
    await settings(agency.db, agency.tenant, care_reports=False)
    await at(agency, LEFT + 2)

    assert await agency.sent_to(agency.family) == []
    assert await notes(agency) == []
    assert [event.type for event in await agency.events()
            if event.type.startswith("care.note")] == []


async def test_check_269_a_question_not_answered_takes_told_us_out(agency: Agency) -> None:
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "kya?")
    await agency.says(agency.meena, "kya?")       # asked twice: saved as not answered
    await agency.says(agency.meena, "Nahi")

    assert await agency.sent_to(agency.family) == [NOTE]
    assert (await note(agency)).told_us is False


async def test_check_269_nothing_answered_at_all(agency: Agency) -> None:
    await at(agency, LEFT + 7)          # past the report's closing time

    assert await agency.sent_to(agency.family) == [NOTE]
    assert len(await agency.events("care.note_sent")) == 1


async def test_check_270_a_report_still_open_after_thirty_minutes(agency: Agency) -> None:
    await at(agency, LEFT + 0.4)
    assert await agency.sent_to(agency.family) == []

    await at(agency, LEFT + 0.6)

    assert await agency.sent_to(agency.family) == [NOTE]
    before = await note(agency)
    # She answers afterwards, all three plainly. Nothing changes and nothing is sent.
    await plain(agency)
    await at(agency, LEFT + 8)
    assert await agency.sent_to(agency.family) == [NOTE]
    assert await note(agency) == before
    assert len(await agency.events("care.note_sent")) == 1


async def test_check_271_completed_by_its_end_time_gives_no_leaving_time(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await arrive(agency)
    await at(agency, ENDS + 0.01)
    row = await agency.one("SELECT status, left_by FROM shifts WHERE id = :s", s=agency.shift)
    assert (row.status, row.left_by) == ("completed", "end_time")

    await at(agency, ENDS + 0.6)

    assert await agency.sent_to(agency.family) == [BOOKED]


async def test_check_271_with_three_plain_answers_it_still_says_told_us(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await arrive(agency)
    await at(agency, ENDS + 0.01)

    await plain(agency)

    assert await agency.sent_to(agency.family) == [BOOKED + TOLD_US]


async def test_a_caregiver_who_said_she_was_leaving_is_recorded_so(agency: Agency) -> None:
    row = await agency.one("SELECT left_by FROM shifts WHERE id = :s", s=agency.shift)
    assert row.left_by == "caregiver"


async def test_check_272_a_case_from_her_own_words_does_not_hold_the_note(
        agency: Agency) -> None:
    await agency.says(agency.meena, OWN_WORDS)
    case = await care_case(agency)
    assert case.reason.startswith("Answered in their own words")

    assert await agency.sent_to(agency.family) == [NOTE]
    assert (await note(agency)).state == "sent"


# --- a problem holds it (checks 273 to 275) -----------------------------------------


@pytest.mark.parametrize("words", ["Nahi", "Woh gir gaye the", "Woh gir gaye aur behosh hain"])
async def test_check_273_a_case_the_family_will_hear_about_holds_the_note(
        agency: Agency, words: str) -> None:
    await agency.says(agency.meena, words)
    await care_case(agency)

    assert await agency.sent_to(agency.family) == []
    held = await note(agency)
    assert (held.state, held.waiting_for, held.decided_at) == ("held", "case", None)
    # The thirty minute timer finds it held, and the timeline says so once.
    await at(agency, LEFT + 0.6)
    assert await agency.sent_to(agency.family) == []
    (step,) = await agency.events("care.note_held")
    assert "care case" in step.reason
    # The family's line goes by the case's own timer, exactly as before.
    await at(agency, LEFT + 1.1)
    assert await agency.sent_to(agency.family) == [LINE]
    assert len(await agency.events("care.family_told")) == 1
    # And the case is still open, so the note is still held.
    await at(agency, LEFT + 9)
    assert await agency.sent_to(agency.family) == [LINE]
    assert len(await agency.events("care.note_held")) == 1
    assert await agency.events("care.note_sent") == []


async def test_check_274_nothing_was_wrong_lets_the_note_go_without_told_us(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)

    await agency.act(owner.nothing_wrong, case.id)
    await agency.worker().run_until_idle()

    assert await agency.sent_to(agency.family) == [NOTE]
    sent = await note(agency)
    assert (sent.state, sent.waiting_for, sent.told_us) == ("sent", None, False)
    # The case's timer finds it closed, and the family hears nothing more.
    await at(agency, LEFT + 2)
    assert await agency.sent_to(agency.family) == [NOTE]


async def test_check_274_spoken_to_the_family_means_no_note(agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)

    await agency.act(owner.spoke_to_family, case.id)
    await agency.worker().run_until_idle()
    await at(agency, LEFT + 9)

    assert await agency.sent_to(agency.family) == []
    closed = await note(agency)
    assert (closed.state, closed.why) == ("not_sent", "owner_spoke")
    (step,) = await agency.events("care.note_not_sent")
    assert "spoken to the family" in step.reason


async def test_check_275_the_familys_own_complaint_holds_it_in_the_same_way(
        agency: Agency) -> None:
    await agency.says(agency.family, "Nurse ne papa par chillaya")
    case = await care_case(agency)

    await plain(agency)
    await at(agency, LEFT + 2)

    assert await agency.sent_to(agency.family) == [FAMILY_TOLD]
    assert (await note(agency)).state == "held"
    await agency.act(owner.nothing_wrong, case.id)
    await agency.worker().run_until_idle()
    # Three plain answers, but the visit had a case: who and when only.
    assert await agency.sent_to(agency.family) == [FAMILY_TOLD, NOTE]


async def test_a_complaint_after_the_note_went_changes_nothing_about_it(agency: Agency) -> None:
    await plain(agency)
    sent = await note(agency)

    await agency.says(agency.family, "Nurse ne papa par chillaya")
    await at(agency, LEFT + 2)

    assert await agency.sent_to(agency.family) == [NOTE_USUAL, FAMILY_TOLD]
    assert await note(agency) == sent


# --- when it is not sent (checks 276 and 277) ---------------------------------------


async def test_check_276_due_in_quiet_hours_it_goes_at_six_once(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await arrive(agency)
    await at(agency, 10)                    # 3:30 in the morning
    await agency.says(agency.meena, LEAVING)
    await plain(agency)

    assert await agency.sent_to(agency.family) == []
    waiting = await note(agency)
    assert (waiting.state, waiting.waiting_for) == ("held", "six")
    await at(agency, 10.6)                  # the thirty minute timer, still at night
    await at(agency, 12.4)                  # 5:54
    assert await agency.sent_to(agency.family) == []
    (moved,) = await agency.events("care.note_moved")
    assert "Quiet hours" in moved.reason

    await at(agency, 12.6)                  # 6:06

    assert await agency.sent_to(agency.family) == [
        WHO + ", check-out 3:30 am par." + TOLD_US]
    assert len(await agency.events("care.note_sent")) == 1
    assert len(await agency.events("care.note_moved")) == 1


async def test_check_277_while_the_owner_holds_the_familys_chat_no_note_goes(
        agency: Agency) -> None:
    await agency.act(owner.take_over, agency.family)

    await plain(agency)

    assert await agency.sent_to(agency.family) == []
    closed = await note(agency)
    assert (closed.state, closed.why) == ("not_sent", "chat_held")
    (step,) = await agency.events("care.note_not_sent")
    assert "the owner holds their chat" in step.reason
    # Not later either.
    (chat,) = await agency.cases(kind="chat")
    await agency.act(owner.done, chat.id)
    await at(agency, LEFT + 9)
    assert await agency.sent_to(agency.family) == []


async def test_check_277_a_client_with_no_family_on_file(agency: Agency) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE clients SET family_id = NULL"))

    await plain(agency)

    closed = await note(agency)
    assert (closed.state, closed.why) == ("not_sent", "no_family")
    (step,) = await agency.events("care.note_not_sent")
    assert "no family contact on file" in step.reason


# --- once, and for the right booking (checks 278 to 281) -----------------------------


async def test_check_278_two_workers_and_both_timers_make_one_note(agency: Agency) -> None:
    await plain(agency)          # the report finishing has decided it once already
    (report,) = await agency.all("SELECT id FROM shift_reports")

    async def run() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_notes.decide(conn, agency.tenant, report.id)

    await asyncio.gather(run(), run(), run())
    await at(agency, LEFT + 0.6)     # and the thirty minute timer

    assert await agency.sent_to(agency.family) == [NOTE_USUAL]
    assert len(await notes(agency)) == 1
    assert len(await agency.events("care.note_sent")) == 1


async def test_check_278_three_at_the_same_moment_with_nothing_decided_yet(
        agency: Agency) -> None:
    (report,) = await agency.all("SELECT id FROM shift_reports")

    async def run() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_notes.decide(conn, agency.tenant, report.id)

    await asyncio.gather(run(), run(), run())
    await agency.worker().run_until_idle()

    assert await agency.sent_to(agency.family) == [NOTE]
    assert len(await notes(agency)) == 1


async def test_check_278_the_database_refuses_a_second_note_for_a_booking(
        agency: Agency) -> None:
    await plain(agency)
    sent = await note(agency)

    with pytest.raises(Exception, match="visit_notes_one_per_booking"):
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(
                text("INSERT INTO visit_notes (tenant_id, shift_id, booking, state, why, "
                     "first_at, decided_at) VALUES (:t, :s, :b, 'not_sent', 'no_family', "
                     "now(), now())"),
                {"t": agency.tenant, "s": sent.shift_id, "b": sent.booking})


async def test_check_279_a_shift_booked_again_has_one_note_naming_who_completed_it(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await agency.says(agency.meena, CANCEL)
    first = agency.spare[0]
    await agency.says(first, YES)
    told = await agency.sent_to(agency.family)
    await at(agency, 3)
    await agency.says(first, ARRIVED)
    await at(agency, ENDS - 1)
    await agency.says(first, LEAVING)

    for answer in ("Haan", "Haan", "Nahi"):
        await agency.says(first, answer)

    assert (await agency.sent_to(agency.family))[len(told):] == [
        NOTE_USUAL.replace("Meena", "Spare 0")]
    sent = await note(agency)
    assert sent.booking > 0, "the shift was booked a second time"
    assert len(await notes(agency)) == 1


async def test_check_279_a_no_show_has_no_note(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)

    await at(agency, ENDS + 8)

    assert await notes(agency) == []
    assert await agency.events("care.note_sent") == []


async def test_check_279_a_cancelled_shift_nobody_took_has_no_note(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await agency.says(agency.meena, CANCEL)

    await at(agency, ENDS + 8)

    assert (await agency.shift_row()).status != "completed"
    assert await notes(agency) == []
    assert await agency.events("care.note_sent") == []


async def test_check_280_a_note_being_decided_waits_for_whoever_holds_the_visit(
        agency: Agency) -> None:
    """The note reads the visit's care cases, and a case is only opened while
    the shift is locked. So the two happen one at a time: the note went first,
    or the case holds it."""
    (report,) = await agency.all("SELECT id FROM shift_reports")

    async def decide() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_notes.decide(conn, agency.tenant, report.id)

    async with agency.db.transaction(agency.tenant) as holder:
        await shift_monitor.lock_shift(holder, agency.shift)
        deciding = asyncio.create_task(decide())
        finished, _ = await asyncio.wait({deciding}, timeout=0.5)
        assert not finished, "it waits while the visit is held"
        assert await notes(agency) == []
    await asyncio.wait_for(deciding, timeout=10)

    assert (await note(agency)).state == "sent"


async def test_check_280_a_note_being_decided_waits_for_whoever_holds_the_family(
        agency: Agency) -> None:
    """A note is a message to the family, and what the family writes is
    handled under the family's lock: the person first, then the shift, then
    the case. So a note waits for whoever holds the family."""
    (report,) = await agency.all("SELECT id FROM shift_reports")

    async def decide() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_notes.decide(conn, agency.tenant, report.id)

    async with agency.db.transaction(agency.tenant) as holder:
        await lock_person(holder, agency.family)
        deciding = asyncio.create_task(decide())
        finished, _ = await asyncio.wait({deciding}, timeout=0.5)
        assert not finished, "it waits while the family is held"
        assert await notes(agency) == []
    await asyncio.wait_for(deciding, timeout=10)

    assert (await note(agency)).state == "sent"


async def test_check_280_a_note_and_a_problem_at_the_same_moment_both_finish(
        agency: Agency) -> None:
    (report,) = await agency.all("SELECT id FROM shift_reports")

    async def decide() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_notes.decide(conn, agency.tenant, report.id)

    await agency.say(agency.meena, "Nahi")
    await agency.advance(5)
    await asyncio.wait_for(
        asyncio.gather(decide(), agency.worker().run_until_idle()), timeout=20)
    await agency.worker().run_until_idle()

    await care_case(agency)
    decided = await note(agency)
    said = await agency.sent_to(agency.family)
    # Either the note went first (who and when only: the report was still
    # open), or the case holds it. Never a note with "told us", never two.
    assert (decided.state, said) in (("sent", [NOTE]), ("held", []))


async def test_check_281_another_agency_sees_none_of_the_notes(agency: Agency) -> None:
    await plain(agency)
    assert len(await notes(agency)) == 1

    async with agency.db.transaction() as conn:
        other = await tenants.create(conn, name="Other agency", kind="test",
                                     clock_mode="manual", manual_now=START)
    try:
        async with agency.db.transaction(other) as conn:
            rows = (await conn.execute(text("SELECT count(*) FROM visit_notes"))).scalar_one()
            assert rows == 0
    finally:
        async with agency.db.transaction() as conn:
            await tenants.delete(conn, other)
