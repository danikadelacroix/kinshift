"""Spec 008, sections 3.1, 3.7 and 3.12: who is an applicant, who answers
them, and what is taken out of their messages before anything is saved.
Checks 151 to 154 and 170 to 172.
"""

from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import applications, tenants
from kinshift.db import Database
from kinshift.templates import render
from tests.agency import Agency
from tests.desk import HELLO as FAMILY_HELLO
from tests.desk import new_family
from tests.desk import says as desk_says
from tests.recruit import (
    HELLO,
    START,
    answers_of,
    application_of,
    applications_of,
    build_recruiter,
    new_applicant,
    says,
)

WAITING = render("coordinator_will_reply", "hinglish")


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_recruiter(db, tenant)


@pytest.fixture
async def other_tenant(db: Database):
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name="Another agency", kind="test", clock_mode="manual", manual_now=START,
            settings={"debounce_seconds": 5},
        )
    yield tenant_id
    async with db.transaction() as conn:
        await tenants.delete(conn, tenant_id)


async def holding(agency: Agency, needle: str) -> list[str]:
    """Every table with a row that holds these characters, in any column."""
    tables = await agency.all(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
        "AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'")
    found = []
    for (table,) in tables:
        row = await agency.one(
            f"SELECT count(*) AS n FROM {table} AS t WHERE t::text LIKE :needle",
            needle=f"%{needle}%")
        if row.n:
            found.append(table)
    return found


# --- applying, and who answers ----------------------------------------------------


async def test_check_151_an_applicants_first_message_opens_an_application(agency: Agency) -> None:
    person = await new_applicant(agency)
    assert await applications_of(agency, person) == [], "nothing is opened until they write"

    await agency.says(person, HELLO)

    application = await application_of(agency, person)
    assert (application.stage, application.asked, application.asked_twice) == (
        "interviewing", "experience", False)
    assert await agency.sent_to(person) == [says("recruit_hello", "ask experience")]
    opened = await agency.events("application.opened")
    assert [step.reason for step in opened] == ["Someone applied to work as a caregiver"]


@pytest.mark.parametrize("language,automated,a_person_decides", [
    ("english", "automated", "that person decides"),
    ("hinglish", "automatic", "faisla wahi karenge"),
    ("hindi", "ऑटोमैटिक", "फ़ैसला वही करेंगे"),
])
def test_check_151_the_greeting_says_it_is_automated_and_that_a_person_decides(
        language: str, automated: str, a_person_decides: str) -> None:
    """Rule 42."""
    hello = render("recruit_hello", language)

    assert automated in hello and a_person_decides in hello


async def test_check_151_an_applicant_is_listed_by_number_and_has_no_name(agency: Agency) -> None:
    first, second = await new_applicant(agency), await new_applicant(agency)

    rows = await agency.all("SELECT id, name, role FROM people WHERE role = 'applicant' "
                            "ORDER BY created_at")
    assert [(row.id, row.name) for row in rows] == [(first, "Applicant 1"),
                                                    (second, "Applicant 2")]


async def test_check_152_everyone_else_is_answered_exactly_as_before(agency: Agency) -> None:
    family = await new_family(agency)

    await agency.says(agency.meena, "Namaste")       # a caregiver who holds a shift
    await agency.says(agency.spare[0], "Namaste")    # a caregiver with nothing open
    await agency.says(agency.family, "Namaste")      # a client's family
    await agency.says(family, FAMILY_HELLO)          # a family that is not yet a client

    assert await agency.sent_to(agency.meena) == [render("clarify", "hinglish")]
    assert await agency.sent_to(agency.spare[0]) == [WAITING]
    # Spec 010, section 3.10: a client's family is the care coordinator's,
    # and a greeting gets the sentence that also says what can be asked.
    assert await agency.sent_to(agency.family) == [render("care_family_other", "hinglish")]
    assert await agency.sent_to(family) == [desk_says("desk_hello", "desk_ask_hours")]
    assert (await agency.one("SELECT count(*) AS n FROM applications")).n == 0
    assert await agency.events("application.opened") == []


async def test_check_152_an_applicant_opens_no_enquiry_and_no_case(agency: Agency) -> None:
    person = await new_applicant(agency)

    await agency.says(person, HELLO)

    assert (await agency.one("SELECT count(*) AS n FROM enquiries")).n == 0
    assert await agency.cases() == []


async def test_check_153_a_sixth_applicant_in_a_sandbox_is_refused(agency: Agency) -> None:
    for _ in range(applications.MAX_VISITOR_APPLICANTS):
        await new_applicant(agency, made_by="visitor")
    assert applications.MAX_VISITOR_APPLICANTS == 5

    with pytest.raises(applications.TooMany):
        await new_applicant(agency, made_by="visitor")

    # The limit is on what a stranger's button makes, not on a scenario's own.
    await new_applicant(agency, made_by="simulator")
    assert (await agency.one(
        "SELECT count(*) AS n FROM people WHERE role = 'applicant'")).n == 6


async def test_check_154_another_agency_sees_none_of_it(
        db: Database, agency: Agency, other_tenant: UUID) -> None:
    person = await new_applicant(agency)
    await agency.says(person, "5 saal")
    assert len(await answers_of(agency, person)) == 1

    async with db.transaction(other_tenant) as conn:
        for table in ("applications", "application_answers"):
            assert (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() == 0
        assert (await conn.execute(
            text("SELECT count(*) FROM people WHERE role = 'applicant'"))).scalar_one() == 0
        # Nor can it write into this agency's application.
        changed = await conn.execute(text("UPDATE applications SET stage = 'closed', "
                                          "asked = NULL, decided_at = now()"))
        assert changed.rowcount == 0


async def test_check_154_the_database_keeps_one_application_for_a_person(
        db: Database, agency: Agency) -> None:
    """Rule 45."""
    person = await new_applicant(agency)
    await agency.says(person, HELLO)

    with pytest.raises(Exception, match="applications_one_per_person"):
        async with db.transaction(agency.tenant) as conn:
            await conn.execute(
                text("INSERT INTO applications (tenant_id, person_id, opened_at) "
                     "VALUES (:t, :p, now())"), {"t": agency.tenant, "p": person})


async def test_check_154_an_answer_with_no_message_behind_it_cannot_be_saved(
        db: Database, agency: Agency) -> None:
    """Rule 43, kept by the database itself."""
    person = await new_applicant(agency)
    await agency.says(person, HELLO)
    application = await application_of(agency, person)

    with pytest.raises(Exception, match="application_answers"):
        async with db.transaction(agency.tenant) as conn:
            await conn.execute(
                text("INSERT INTO application_answers (tenant_id, application_id, question, "
                     "answered, value, saved_at) VALUES (:t, :a, 'experience', true, '5', now())"),
                {"t": agency.tenant, "a": application.id})


# --- identity numbers (rule 41) ---------------------------------------------------

# Part of the number, however it was spaced. Eight digits, not four: the search
# reads every column of every table, `jobs` is not fenced by agency, and a
# random id or the fraction of a second in a time holds "5678" often enough
# that a four-digit search passed alone and failed in a full run.
PART = ["5678 9012", "5678-9012", "56789012"]

NUMBERS = [
    ("Mera Aadhaar 123456789012 hai", ["123456789012"], "Mera Aadhaar [number] hai"),
    ("Aadhaar: 1234 5678 9012", ["1234 5678 9012", "123456789012", *PART],
     "Aadhaar: [number]"),
    ("Aadhaar 1234-5678-9012 hai", ["1234-5678-9012", *PART], "Aadhaar [number] hai"),
    ("Mera number 9876543210 hai", ["9876543210"], "Mera number [number] hai"),
    ("PAN ABCDE1234F hai", ["ABCDE1234F", "CDE1234F"], "PAN [number] hai"),
    ("pan abcde1234f", ["abcde1234f"], "pan [number]"),
    ("आधार १२३४ ५६७८ ९०१२ है", ["१२३४", "५६७८", "९०१२"], "आधार [number] है"),
]


@pytest.mark.parametrize("typed,needles,saved", NUMBERS, ids=[typed for typed, _, _ in NUMBERS])
async def test_check_170_an_identity_number_is_replaced_before_the_message_is_saved(
        agency: Agency, typed: str, needles: list[str], saved: str) -> None:
    person = await new_applicant(agency)

    await agency.say(person, typed)

    # Before anything has read it: it never reached the database.
    row = await agency.one("SELECT body, masked FROM messages WHERE direction = 'in'")
    assert (row.body, row.masked) == (saved, True)
    for needle in needles:
        assert await holding(agency, needle) == []

    # And after the turn, with its timeline steps, answers and reply.
    await agency.deliver()
    for needle in needles:
        assert await holding(agency, needle) == []


async def test_check_170_the_check_itself_can_find_what_is_saved(agency: Agency) -> None:
    """The search above proves nothing unless it finds a thing that is there."""
    await agency.say(agency.family, "Mera number 9876543210 hai")

    assert "messages" in await holding(agency, "9876543210")


async def test_check_170_only_an_applicants_messages_are_changed(agency: Agency) -> None:
    """A family's phone number is theirs to give. It is hidden from readers
    (rule 4), not taken out of what they wrote."""
    family = await new_family(agency)

    for person in (agency.meena, agency.family, family):
        await agency.say(person, "Mera number 9876543210 hai")

    rows = await agency.all("SELECT body, masked FROM messages WHERE direction = 'in'")
    assert [(row.body, row.masked) for row in rows] == [("Mera number 9876543210 hai", False)] * 3


async def test_check_170_a_number_delivered_twice_is_still_not_saved(agency: Agency) -> None:
    from kinshift import gateway

    person = await new_applicant(agency)
    message = gateway.Inbound(
        tenant_id=agency.tenant, person_id=person, channel="sim",
        external_conversation_id=str(person), external_message_id="one",
        body="Aadhaar 1234 5678 9012")
    async with agency.db.transaction(agency.tenant) as conn:
        assert await gateway.receive(conn, message) is not None
        assert await gateway.receive(conn, message) is None

    for part in PART:
        assert await holding(agency, part) == []


async def test_check_171_they_are_told_once_and_the_rest_is_still_read(agency: Agency) -> None:
    person = await new_applicant(agency)

    await agency.says(person, "5 saal ka kaam kiya hai, Aadhaar 1234 5678 9012")

    assert (await answers_of(agency, person))["experience"].value == 5
    assert await agency.sent_to(person) == [
        says("recruit_hello", "recruit_no_ids", "ask skills")]
    assert (await application_of(agency, person)).warned

    # A second number is replaced like the first, and they are not told again.
    await agency.says(person, "1 aur 3, PAN ABCDE1234F")
    assert (await agency.sent_to(person))[-1] == says("ask areas")
    assert await holding(agency, "ABCDE1234F") == []


async def test_check_171_a_message_that_was_only_a_number_answers_nothing(agency: Agency) -> None:
    person = await new_applicant(agency)
    await agency.says(person, HELLO)

    await agency.says(person, "123456789012")

    assert await answers_of(agency, person) == {}
    assert (await agency.sent_to(person))[-1] == says("recruit_no_ids", "again experience")


@pytest.mark.parametrize("typed", ["15000", "12 saal", "15000 mahina", "800 per shift",
                                   "Sector 45", "24 ghante", "1, 3 aur 4", "250000"])
async def test_check_172_pay_and_years_are_untouched(agency: Agency, typed: str) -> None:
    person = await new_applicant(agency)

    await agency.say(person, typed)

    row = await agency.one("SELECT body, masked FROM messages WHERE direction = 'in'")
    assert (row.body, row.masked) == (typed, False)
