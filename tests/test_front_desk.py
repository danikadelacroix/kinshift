"""Spec 005: a stranger writes in, and the front desk answers.

Checks 64 to 67: who may write, who answers, and what another agency can see.
"""

from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from kinshift import tenants
from kinshift.db import Database
from kinshift.templates import render
from tests.agency import Agency
from tests.desk import HELLO, NIGHT, START, build_desk, enquiries_of, enquiry_of, new_family, says


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_desk(db, tenant)


async def test_check_65_a_strangers_first_message_opens_one_enquiry_and_is_answered(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)

    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.details, enquiry.asked) == ("collecting", {}, "hours")
    assert await agency.sent_to(family) == [says("desk_hello", "desk_ask_hours")]
    [opened] = await agency.events("enquiry.opened")
    assert opened.reason == "Someone who is not yet a client wrote in"


async def test_check_65_the_next_message_adds_to_that_enquiry_and_opens_no_other(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, NIGHT)

    enquiry = await enquiry_of(agency, family)  # fails if there were two
    assert enquiry.details == {"hours": "night"}
    assert len(await agency.events("enquiry.opened")) == 1


async def test_check_65_the_database_refuses_a_second_open_enquiry_for_one_person(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)

    with pytest.raises(IntegrityError, match="enquiries_one_open_per_person"):
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(
                text("INSERT INTO enquiries (tenant_id, person_id, opened_at) "
                     "VALUES (:t, :p, tenant_now(:t))"),
                {"t": agency.tenant, "p": family},
            )


async def test_check_66_a_clients_family_with_nothing_open_is_still_handed_to_the_owner(
    agency: Agency,
) -> None:
    await agency.says(agency.family, HELLO)

    # Spec 010, section 3.10: a client's family is the care coordinator's
    # now. A greeting is still handed to the owner, and the one sentence also
    # says what can be asked here.
    assert await agency.sent_to(agency.family) == [render("care_family_other", "hinglish")]
    [case] = await agency.cases(kind="chat")
    assert case.reason == "A client's family wrote something the coordinator does not answer"
    assert await enquiries_of(agency, agency.family) == [], "a client's family is not an enquirer"


async def test_check_67_another_agency_sees_none_of_these_enquiries(
    db: Database, agency: Agency
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)

    async with db.transaction() as conn:
        other = await tenants.create(conn, name="Another agency", kind="test",
                                     clock_mode="manual", manual_now=START)
    try:
        async with db.transaction(other) as conn:
            assert (await conn.execute(text("SELECT count(*) FROM enquiries"))).scalar_one() == 0
        with pytest.raises(DBAPIError, match="row-level security"):
            async with db.transaction(other) as conn:
                await conn.execute(
                    text("INSERT INTO enquiries (tenant_id, person_id, opened_at) "
                         "VALUES (:t, :p, now())"),
                    {"t": agency.tenant, "p": family},
                )
    finally:
        async with db.transaction() as conn:
            await tenants.delete(conn, other)
