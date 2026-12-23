"""Spec 004, sections 3.5 and 3.6: asking again, and the "fillable" measure.

The shift starts three hours after START. Wave 1 of any search asks the three
best-ranked people who may be asked, and spare[0] always ranks first.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from kinshift import simulator
from kinshift.db import Database
from tests.agency import BUT, CANCEL, COMING, NO, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
HOUR = 3600


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def statuses(agency: Agency, person: UUID) -> list[str]:
    """Every offer this person has had for the shift, oldest first."""
    rows = await agency.all(
        "SELECT status FROM offers WHERE shift_id = :s AND caregiver_id = :p "
        "ORDER BY created_at, id", s=agency.shift, p=person)
    return [row.status for row in rows]


async def test_found_by_the_simulator_a_caregiver_who_never_got_to_answer_is_asked_again(
    agency: Agency,
) -> None:
    """Check 51. In 300 simulated agencies, about a third of the fillable shifts
    that went uncovered had been filled once; when that replacement was lost, a
    willing caregiver who had been told "filled" was never asked again."""
    first, second = agency.spare[0], agency.spare[1]
    await agency.says(agency.meena, CANCEL)        # wave 1 asks spare 0, 1 and 2
    await agency.says(first, YES)                  # spare 1 and 2 are told "filled"
    assert await statuses(agency, second) == ["withdrawn"]

    await agency.says(first, CANCEL)               # the replacement is lost

    assert await statuses(agency, second) == ["withdrawn", "sent"]
    said = await agency.sent_to(second)
    assert len(said) == 3, "the offer, 'filled', and being asked again"
    assert said[2] != said[0] and "phir se" in said[2], "asked again in different words"
    again = [e for e in await agency.events("offer.sent") if "asked again" in e.reason]
    assert again, "the timeline says why they were asked a second time"

    await agency.says(second, YES)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", second)


async def test_check_51_nobody_is_asked_twice_in_one_search(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    await agency.says(agency.spare[0], YES)
    await agency.says(agency.spare[0], CANCEL)     # second search, wave 1
    for _ in range(2):                             # waves 2 and 3
        await agency.advance(10 * 60)
        await agency.worker().run_until_idle()

    open_offers = await agency.all(
        "SELECT caregiver_id, count(*) AS n FROM offers WHERE shift_id = :s "
        "AND status = 'sent' GROUP BY caregiver_id", s=agency.shift)
    assert all(row.n == 1 for row in open_offers)
    assert {row.caregiver_id for row in open_offers} == set(agency.spare[1:]), (
        "everyone but the replacement who gave it up, including the two asked before")


async def test_check_52_someone_who_said_no_is_not_asked_again(agency: Agency) -> None:
    said_no, replacement, silent = agency.spare[:3]
    await agency.says(agency.meena, CANCEL)
    await agency.says(said_no, NO)
    await agency.says(replacement, YES)

    await agency.says(replacement, CANCEL)

    assert await statuses(agency, said_no) == ["declined"]
    assert await statuses(agency, replacement) == ["cancelled"]
    assert await statuses(agency, agency.meena) == []
    assert await statuses(agency, silent) == ["withdrawn", "sent"]


async def test_check_52_someone_whose_yes_but_is_with_the_owner_is_not_asked_again(
    agency: Agency,
) -> None:
    yes_but, replacement, silent = agency.spare[:3]
    await agency.says(agency.meena, CANCEL)
    await agency.says(yes_but, YES, BUT)
    await agency.says(replacement, YES)

    await agency.says(replacement, CANCEL)

    assert await statuses(agency, yes_but) == ["conditional"]
    assert await statuses(agency, silent) == ["withdrawn", "sent"]


async def test_check_52_someone_who_did_not_turn_up_is_not_asked_again(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, timers=True)

    async def at(hours: float) -> None:
        now = (await agency.one("SELECT tenant_now(:t) AS now", t=agency.tenant)).now
        await agency.advance(hours * HOUR - (now - START).total_seconds())
        await agency.worker().run_until_idle()

    await at(1)                                    # the reminder
    await agency.says(agency.meena, COMING)
    await at(3.3)                                  # 15 minutes after the start: no Meena
    assert (await agency.shift_row()).opened_because == "no_show"
    replacement = agency.spare[0]
    await agency.says(replacement, YES)

    await agency.says(replacement, CANCEL)

    assert (await agency.shift_row()).status == "searching"
    assert await statuses(agency, agency.meena) == [], (
        "she did not turn up for this shift, so she is not asked to cover it")
    assert await statuses(agency, agency.spare[1]) == ["withdrawn", "sent"]


async def test_check_53_someone_asked_before_who_is_now_busy_is_not_asked_again(
    agency: Agency,
) -> None:
    replacement, now_busy, still_free = agency.spare[:3]
    await agency.says(agency.meena, CANCEL)
    await agency.says(replacement, YES)
    await agency.add_shift(START + timedelta(hours=3), now_busy)   # took other work since

    await agency.says(replacement, CANCEL)

    assert await statuses(agency, now_busy) == ["withdrawn"]
    assert await statuses(agency, still_free) == ["withdrawn", "sent"]


def test_check_54_a_caregiver_who_was_tried_and_lost_does_not_make_a_shift_fillable() -> None:
    shift = uuid4()
    # Two searches for one shift. A was confirmed after the first and then lost,
    # so the second search could ask only B.
    searches = [(shift, ["A", "B"]), (shift, ["B"])]

    assert simulator.fillable(searches, lambda person, _: person == "A") == set()
    assert simulator.fillable(searches, lambda person, _: person == "B") == {shift}
