"""Helpers for the care coordinator's tests (spec 010).

The agency is the refill tests' one (`tests/agency.py`): Meena is booked for
Mr Sharma's shift, which starts three hours after START and lasts twelve, and
Amit is the family contact. These helpers turn reports on, walk Meena through
the visit, and read what the coordinator saved.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text

from kinshift.db import Database, to_json
from tests.agency import ARRIVED, COMING, LEAVING, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
HOUR = 3600
# The shift runs from START + 3h to START + 15h. START is 5:30 pm in India, so
# a visit that ends at its end time ends at 8:30 am: not in quiet hours.
ENDS = 15

USUAL = "Mr Sharma ke saath aaj ki visit roz jaisi rahi? Haan ya Na likh dijiye."
TASKS = ("Mr Sharma ke liye jo kaam bataye gaye the, kya sab ho gaye? "
         "Haan ya Na likh dijiye.")
MORE = ("Kya koi baat hai jo coordinator ko pata honi chahiye? Na likh dijiye, "
        "ya yahin apne shabdon mein likh dijiye.")
USUAL_AGAIN = "Visit roz jaisi rahi? Ek shabd kaafi hai: Haan ya Na."
TASKS_AGAIN = "Sab kaam ho gaye? Ek shabd kaafi hai: Haan ya Na."
MORE_AGAIN = "Kripya yahin likh dijiye, ya Na likh dijiye."
THANKS = "Dhanyavaad, aapki report mil gayi."
RAISED = ("Batane ke liye dhanyavaad. Coordinator ise padhenge aur aapko call karenge. "
          "Aur kuch ho to yahin likh dijiye.")
ADDED = "Yeh bhi coordinator ke liye jod diya gaya hai."
COMPLETE = "Dhanyavaad Meena ji, shift poori ho gayi."


async def settings(db: Database, tenant: UUID, **values) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || CAST(:more AS jsonb) WHERE id = :t"),
            {"t": tenant, "more": to_json(values)},
        )


async def care_agency(db: Database, tenant: UUID, *, reports: bool = True, **kwargs) -> Agency:
    agency = await build_agency(db, tenant, START, timers=True, **kwargs)
    if reports:
        await settings(db, tenant, care_reports=True)
    return agency


async def at(agency: Agency, hours: float) -> None:
    """Move the clock to `hours` after START and run whatever is due."""
    now = (await agency.one("SELECT tenant_now(:t) AS now", t=agency.tenant)).now
    await agency.advance(hours * HOUR - (now - START).total_seconds())
    await agency.worker().run_until_idle()


async def arrive(agency: Agency) -> None:
    """Meena confirms her reminder and arrives as the shift starts."""
    await at(agency, 1)
    await agency.says(agency.meena, COMING)
    await at(agency, 3)
    await agency.says(agency.meena, ARRIVED)
    assert (await agency.shift_row()).status == "checked_in"


async def visit(agency: Agency) -> None:
    """Meena works the shift and says she is leaving an hour before its end."""
    await arrive(agency)
    await at(agency, ENDS - 1)
    await agency.says(agency.meena, LEAVING)
    assert (await agency.shift_row()).status == "completed"


async def reports(agency: Agency) -> list:
    return await agency.all(
        "SELECT id, shift_id, booking, caregiver_id, state, asked, asked_twice, case_id, "
        "opened_at, closes_at, ended_at FROM shift_reports ORDER BY seq")


async def report(agency: Agency):
    (row,) = await reports(agency)
    return row


async def answers(agency: Agency) -> dict[str, str]:
    rows = await agency.all(
        "SELECT a.question, a.answer FROM shift_report_answers a "
        "JOIN shift_reports r ON r.id = a.report_id ORDER BY a.saved_at, a.id")
    return {row.question: row.answer for row in rows}


async def said_since(agency: Agency, person: UUID, count: int) -> list[str]:
    """What was sent to this person after their first `count` messages."""
    return (await agency.sent_to(person))[count:]
