"""Spec 010, sections 3.8 and 3.9: the care case, the owner's two actions on
it, and the one line a family is sent. Checks 237 to 246.
"""

import asyncio
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import care_family, cases, coordinator, owner, shift_monitor
from kinshift.db import Database
from tests.agency import Agency
from tests.care import ENDS, HOUR, answers, at, care_agency, report, settings, visit

LINE = "Mr Sharma ki 5 Jan, 8:30 pm ki visit ke baare mein coordinator aapko call karenge."
TOLD = "Batane ke liye dhanyavaad. Coordinator is baare mein aapko call karenge."
EMERGENCY = "Woh gir gaye aur behosh hain"
# The visit ends an hour before the shift's end time, at 7:30 am in India.
LEFT = ENDS - 1


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    agency = await care_agency(db, tenant)
    await visit(agency)
    return agency


async def care_case(agency: Agency, status: str = "open"):
    (case,) = await agency.cases(status=status, kind="care")
    return case


async def line(agency: Agency, case_id: UUID):
    return await agency.one(
        "SELECT family_line_due_at AS due, family_told_at AS told, opened_at, "
        "tenant_now(tenant_id) AS now FROM cases WHERE id = :c", c=case_id)


async def timers(agency: Agency) -> list[dict]:
    return [row.payload for row in await agency.all(
        "SELECT payload FROM jobs WHERE tenant_id = :t AND kind = 'care_family_line' "
        "ORDER BY id", t=agency.tenant)]


# --- the case (section 3.8) -------------------------------------------------------


async def test_check_237_a_second_problem_from_the_family_adds_a_note_and_opens_nothing(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    first = await care_case(agency)

    await agency.says(agency.family, "Nurse ne papa par chillaya, yeh theek nahi hai")

    case = await care_case(agency)
    assert case.id == first.id
    assert [(note["by"], note["messages"]) for note in case.notes] == [
        (str(agency.meena), ["Nahi"]),
        (str(agency.family), ["Nurse ne papa par chillaya, yeh theek nahi hai"]),
    ]
    assert len(await agency.events("case.opened")) == 1
    assert len(await agency.events("case.noted")) == 1


async def test_check_237_a_complaint_after_the_case_was_closed_opens_a_new_one(
        agency: Agency) -> None:
    """The owner closed the caregiver's case. What the family then says about
    the same visit is a new thing waiting for the owner: added to the closed
    case, nobody would ever see it. (Found by a deliberate break, 26 Dec 2026:
    "the one already open" was only ever tested with one still open.)"""
    await agency.says(agency.meena, "Nahi")
    first = await care_case(agency)
    await agency.act(owner.nothing_wrong, first.id)
    words = "Nurse ne papa par chillaya, yeh theek nahi hai"

    await agency.says(agency.family, words)

    second = await care_case(agency)
    assert second.id != first.id and second.shift_id == agency.shift
    assert [(note["by"], note["messages"]) for note in second.notes] == [
        (str(agency.family), [words])]
    assert (await care_case(agency, "closed")).notes == first.notes


async def test_the_database_allows_one_open_care_case_for_a_shift(agency: Agency) -> None:
    from sqlalchemy.exc import IntegrityError

    await agency.says(agency.meena, "Nahi")

    with pytest.raises(IntegrityError, match="cases_one_open_care_per_shift"):
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(
                text("INSERT INTO cases (tenant_id, kind, shift_id, person_id, reason, "
                     "opened_at) VALUES (:t, 'care', :s, :p, 'again', tenant_now(:t))"),
                {"t": agency.tenant, "s": agency.shift, "p": agency.meena})


def test_check_238_a_care_case_lists_two_actions_while_it_is_open() -> None:
    def listed(is_open: bool) -> list[str]:
        return owner.allowed("care", is_open=is_open, shift_status="completed", ended=True,
                             held=False)

    assert listed(True) == ["spoke-to-family", "nothing-wrong"]
    assert listed(False) == []
    assert {"owner.spoke_to_family", "owner.nothing_wrong"} <= set(owner.ACTIONS)


@pytest.mark.parametrize("action,step,outcome", [
    (owner.spoke_to_family, "owner.spoke_to_family", "The owner has spoken to the family"),
    (owner.nothing_wrong, "owner.nothing_wrong", "The owner found that nothing was wrong"),
])
async def test_check_238_each_action_closes_the_case_and_is_refused_on_a_closed_one(
        agency: Agency, action, step: str, outcome: str) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)

    await agency.act(action, case.id)

    closed = await care_case(agency, "closed")
    assert (closed.id, closed.outcome) == (case.id, outcome)
    (taken,) = await agency.events(step)
    assert taken.data["case_id"] == str(case.id) and taken.reason == outcome
    assert (await report(agency)).state == "problem", "the report stays as it ended"

    before = len(await agency.events())
    for again in (owner.spoke_to_family, owner.nothing_wrong):
        with pytest.raises(owner.Refused, match="already closed"):
            await agency.act(again, case.id)
    assert len(await agency.events()) == before, "a refusal changes nothing"


async def test_an_action_for_a_care_case_is_refused_on_another_kind(agency: Agency) -> None:
    await agency.says(agency.family, "Namaste")
    (chat,) = await agency.cases(kind="chat")

    with pytest.raises(owner.Refused):
        await agency.act(owner.spoke_to_family, chat.id)


async def test_check_239_a_message_that_wins_the_lock_lands_on_the_case(agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)

    await agency.says(agency.meena, "Unhone khana bhi chhod diya tha")
    await agency.act(owner.nothing_wrong, case.id)

    closed = await care_case(agency, "closed")
    assert [note["messages"] for note in closed.notes] == [
        ["Nahi"], ["Unhone khana bhi chhod diya tha"]]


async def test_check_239_a_message_read_before_the_close_is_handled_as_today(
        agency: Agency) -> None:
    """Read while the case was open; the owner closed it before the saving
    step got the lock. Nothing is added to a closed case."""
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)
    async with agency.db.transaction(agency.tenant) as conn:
        seen = await coordinator.look(conn, agency.tenant, agency.meena)
    assert seen is not None and seen.report.case_open
    await agency.act(owner.nothing_wrong, case.id)
    fell_through = []

    async def as_today() -> None:
        fell_through.append(True)

    conversation = (await agency.one(
        "SELECT id FROM conversations WHERE person_id = :p", p=agency.meena)).id
    heard = coordinator.Heard((0,), ("Ek baat aur",), "written")
    async with agency.db.transaction(agency.tenant) as conn:
        made = await coordinator.handle_turn(
            conn, agency.tenant, conversation, agency.meena, seen, heard, as_today=as_today)

    assert made is not None and made.kind == "not_ours" and fell_through == [True]
    assert (await care_case(agency, "closed")).notes == case.notes


async def test_check_239_after_the_close_a_new_message_is_answered_as_before_reports(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    await agency.act(owner.spoke_to_family, (await care_case(agency)).id)
    before = len(await agency.sent_to(agency.meena))

    await agency.says(agency.meena, "Ek baat aur batani thi")

    assert (await agency.sent_to(agency.meena))[before:] == [
        "Aapka message mil gaya hai. Coordinator aapse jald baat karenge."]
    (chat,) = await agency.cases(kind="chat")
    assert chat.notes[-1]["messages"] == ["Ek baat aur batani thi"]
    assert await agency.cases(kind="care") == []


async def test_check_239_the_action_and_a_message_at_the_same_moment_both_finish(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)
    await agency.say(agency.meena, "Unko chakkar bhi aaya tha")
    await agency.advance(5)

    await asyncio.wait_for(
        asyncio.gather(agency.worker().run_until_idle(),
                       agency.act(owner.spoke_to_family, case.id)),
        timeout=30)

    closed = await care_case(agency, "closed")
    landed = ["Unko chakkar bhi aaya tha"] in [note["messages"] for note in closed.notes]
    chats = await agency.cases(kind="chat")
    assert landed != bool(chats), "on the case, or handled as today: one of the two"
    unread = await agency.all(
        "SELECT m.id FROM messages m WHERE m.direction = 'in' AND m.status = 'received'")
    assert unread == []


# --- the family's line (section 3.9) ----------------------------------------------


@pytest.mark.parametrize("words,why", [
    ("Nahi", "no"), ("Shaam ko bukhar tha", "problem"), (EMERGENCY, "emergency"),
])
async def test_check_240_the_family_gets_the_line_once_if_the_case_is_still_open(
        agency: Agency, words: str, why: str) -> None:
    await agency.says(agency.meena, words)
    case = await care_case(agency)
    waiting = await line(agency, case.id)
    assert (waiting.due - waiting.opened_at).total_seconds() == HOUR and waiting.told is None
    assert await timers(agency) == [{"case_id": str(case.id)}], "tied to the case by its id"
    assert await agency.sent_to(agency.family) == []

    await at(agency, LEFT + 0.9)
    assert await agency.sent_to(agency.family) == []
    await at(agency, LEFT + 1.1)

    assert await agency.sent_to(agency.family) == [LINE]
    told = await line(agency, case.id)
    assert told.told is not None and told.told >= told.due
    (step,) = await agency.events("care.family_told")
    assert step.data["case_id"] == str(case.id)
    # Once: nothing more however long the case stays open, or whatever is added.
    await agency.says(agency.meena, "Aur unko chakkar bhi aaya")
    await at(agency, LEFT + 30)
    assert await agency.sent_to(agency.family) == [LINE]
    assert (await agency.events("report.problem"))[0].data["why"] == why


async def test_check_240_more_problem_wording_does_not_start_the_wait_again(
        agency: Agency) -> None:
    """The wait starts once for a case. What the caregiver adds half an hour
    later moves no time and makes no second timer: the family hears when the
    owner's hour is up, not an hour after the last message. (Found by a
    deliberate break, 26 Dec 2026: "once" was only tested after the line had
    gone, where the case's own column already stops a second one.)"""
    await agency.says(agency.meena, "Shaam ko bukhar tha")
    case = await care_case(agency)
    first = await line(agency, case.id)

    await at(agency, LEFT + 0.5)
    await agency.says(agency.meena, "Aur woh gir bhi gaye the")

    assert len(case.notes) == 1 and len((await care_case(agency)).notes) == 2
    assert (await line(agency, case.id)).due == first.due
    assert await timers(agency) == [{"case_id": str(case.id)}]
    await at(agency, LEFT + 1.1)
    assert await agency.sent_to(agency.family) == [LINE]
    # And after the line has gone, nothing starts a wait for a second one.
    await agency.says(agency.meena, "Unko chakkar bhi aaya tha")
    assert (await line(agency, case.id)).due == first.due
    assert await timers(agency) == [{"case_id": str(case.id)}]


@pytest.mark.parametrize("action", [owner.spoke_to_family, owner.nothing_wrong])
async def test_check_241_closed_before_it_is_due_the_family_is_not_told_and_the_step_says_why(
        agency: Agency, action) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)
    await at(agency, LEFT + 0.5)
    await agency.act(action, case.id)

    await at(agency, LEFT + 3)

    assert await agency.sent_to(agency.family) == []
    (step,) = await agency.events("care.family_not_told")
    assert "the case was closed first" in step.reason
    assert owner.CARE_OUTCOMES[f"owner.{action.__name__}"] in step.reason
    assert (await line(agency, case.id)).told is None
    assert await agency.events("care.family_told") == []


async def test_check_242_due_in_quiet_hours_it_goes_at_six(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    # Raised at 7:30 am; fifteen hours on is 10:30 at night.
    await settings(db, tenant, care_family_line_seconds=15 * HOUR)
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)

    await at(agency, LEFT + 15.1)

    assert await agency.sent_to(agency.family) == []
    (moved,) = await agency.events("care.line_moved")
    assert "Quiet hours" in moved.reason
    await at(agency, LEFT + 22.4)       # 5:54 in the morning
    assert await agency.sent_to(agency.family) == []
    await at(agency, LEFT + 22.6)       # 6:06

    assert await agency.sent_to(agency.family) == [LINE]
    # The clock here is moved by hand, so "when it went" is when the test got
    # there. When it was due is the case's own column.
    due = (await agency.one(
        "SELECT (family_line_due_at AT TIME ZONE 'Asia/Kolkata') AS at FROM cases "
        "WHERE id = :c", c=case.id)).at
    assert (due.hour, due.minute) == (6, 0)
    assert len(await agency.events("care.line_moved")) == 1, "moved once"


async def test_check_243_while_the_owner_holds_the_familys_chat_it_is_never_sent(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)
    await agency.act(owner.take_over, agency.family)

    await at(agency, LEFT + 1.1)

    assert await agency.sent_to(agency.family) == []
    (step,) = await agency.events("care.family_not_told")
    assert "the owner holds their chat" in step.reason
    # Not later either: the owner is the one talking to them.
    (chat,) = await agency.cases(kind="chat")
    await agency.act(owner.done, chat.id)
    assert not await agency.held(agency.family)
    await at(agency, LEFT + 30)
    assert await agency.sent_to(agency.family) == []
    assert (await line(agency, case.id)).told is None


async def test_check_244_a_case_raised_only_by_their_own_words_sets_no_timer(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Aaj unke bete aaye the milne")
    case = await care_case(agency)

    await at(agency, LEFT + 30)

    assert (await line(agency, case.id)).due is None
    assert await timers(agency) == []
    assert await agency.sent_to(agency.family) == []
    assert await agency.events("care.family_told") == []


async def test_check_244_problem_wording_written_afterwards_starts_the_wait(
        agency: Agency) -> None:
    """Their own words set no timer; a problem added to the same case does."""
    await agency.says(agency.meena, "Aaj unke bete aaye the milne")
    case = await care_case(agency)

    await agency.says(agency.meena, "Aur shaam ko bukhar tha")

    assert (await line(agency, case.id)).due is not None
    assert await timers(agency) == [{"case_id": str(case.id)}]


async def test_check_245_two_workers_running_the_same_timer_send_one_line(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)
    await agency.advance(1.1 * HOUR)

    async def run() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await care_family.line_due(conn, agency.tenant, case.id)

    await asyncio.gather(run(), run(), run())
    await agency.worker().run_until_idle()

    assert await agency.sent_to(agency.family) == [LINE]
    assert len(await agency.events("care.family_told")) == 1


async def test_check_246_a_client_with_no_family_on_file(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    async with db.transaction(tenant) as conn:
        await conn.execute(text("UPDATE clients SET family_id = NULL"))
    await visit(agency)
    await agency.says(agency.meena, "Nahi")

    await at(agency, LEFT + 2)

    assert await agency.sent_to(agency.family) == []
    (step,) = await agency.events("care.family_not_told")
    assert "no family contact on file" in step.reason


async def test_a_line_is_about_the_visit_the_case_is_about(db: Database, tenant: UUID) -> None:
    """Two steps are tied by an id. The line names the case's own shift, even
    when the client has had another visit since."""
    from datetime import timedelta

    from tests.care import START

    agency = await care_agency(db, tenant, spares=1)
    # Raised at 7:30 am; twenty-six hours on is 9:30 the next morning.
    await settings(db, tenant, care_family_line_seconds=26 * HOUR)
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    await agency.add_shift(START + timedelta(hours=16), agency.spare[0])

    await at(agency, LEFT + 26.1)

    assert await agency.sent_to(agency.family) == [LINE]


async def test_a_reason_on_the_case_says_what_raised_it(agency: Agency) -> None:
    await agency.says(agency.meena, "Nahi")

    case = await care_case(agency)

    assert case.reason == "Answered no when asked whether the visit went as usual"
    assert cases.NOTE  # the chat case's note keeps its own shape
    assert await answers(agency) == {"usual": "no"}


async def test_closing_a_care_case_waits_for_whoever_holds_the_visit(agency: Agency) -> None:
    """A shift's cases are only touched while that shift is locked
    (`locks.py`): the owner's close and anything else about the visit happen
    one at a time."""
    await agency.says(agency.meena, "Nahi")
    case = await care_case(agency)

    async def close() -> None:
        await agency.act(owner.nothing_wrong, case.id)

    async with agency.db.transaction(agency.tenant) as holder:
        await shift_monitor.lock_shift(holder, agency.shift)
        closing = asyncio.create_task(close())
        finished, _ = await asyncio.wait({closing}, timeout=0.5)
        assert not finished, "it waits while the visit is held"
        assert await agency.events("owner.nothing_wrong") == []
    await asyncio.wait_for(closing, timeout=10)

    assert (await care_case(agency, "closed")).outcome == owner.CARE_OUTCOMES[
        "owner.nothing_wrong"]
