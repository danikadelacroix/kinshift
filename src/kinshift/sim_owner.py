"""A simulated owner (spec 004, section 3.7).

The scenario runner can add an owner who acts on a share of the cases, at
moments drawn from the seed. It is there to test two rules against replies
arriving at the same instant: an owner's action goes through the same locks as
the agent's (rule 15), and an action on a screen that is out of date changes
nothing (rule 16).

Like the simulated caregivers, this owner changes no row itself. It calls the
same functions the console calls (`owner.py`), one action per job, so each runs
in its own transaction exactly as a button press does. To press buttons on an
out-of-date screen it sometimes presses twice, and sometimes presses two
different buttons at the same moment.

The dice are keyed on the shift's client and start time and the person's phone
number, never on database ids, so a seed gives the same owner every time.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import cases, events, jobs, owner, shift_monitor, tenants
from kinshift.jobs import Job
from kinshift.sim import person_key, roll, shift_key

MINUTE = 60
SAYS = "Namaste, coordinator bol rahi hoon. Ek minute baat kar sakte hain?"


async def on_case_opened(conn: AsyncConnection, tenant_id: UUID, case_id: UUID, kind: str,
                         shift_id: UUID | None, person_id: UUID | None) -> None:
    """Decide, once, what this owner will do about a new case, and when."""
    if kind == "care":
        # A care case has an owner of its own in the coordinator's run
        # (spec 010, section 3.11); this one never touches it.
        from kinshift import sim_reports

        await sim_reports.on_care_case(conn, tenant_id, case_id, shift_id)
        return
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("sim_owner"):
        return
    seed = settings.get("sim_seed", 0)
    # The same shift or chat can reach the owner more than once in a day; each
    # time is a separate case with its own dice.
    nth = (
        await conn.execute(
            text("SELECT count(*) FROM cases WHERE kind = :kind "
                 "AND shift_id IS NOT DISTINCT FROM :s AND person_id IS NOT DISTINCT FROM :p"),
            {"kind": kind, "s": shift_id, "p": person_id},
        )
    ).scalar_one()
    key = ":".join((
        kind,
        await shift_key(conn, shift_id) if shift_id else "",
        await person_key(conn, person_id) if person_id else "",
        str(nth),
    ))
    pick = roll(seed, key, "owner")
    # Whole minutes, like the caregivers' replies under faults, so the owner's
    # presses and the replies land at the same instant.
    wait = MINUTE * (1 + int(29 * roll(seed, key, "owner-when")))
    twice = roll(seed, key, "owner-twice") < 0.35

    async def press(do: str, after: float) -> None:
        await jobs.enqueue(
            conn, tenant_id, "sim_owner",
            {"do": do, "case_id": str(case_id), "key": key,
             "person_id": str(person_id) if person_id else None},
            delay_seconds=after,
        )

    if kind == "uncovered_shift":
        if pick < 0.30:
            first, second = "search-again", "assign"
        elif pick < 0.65:
            first, second = "assign", "close-unfilled"
        elif pick < 0.80:
            first, second = "close-unfilled", "search-again"
        else:
            return  # this one the owner never gets to
        await press(first, wait)
        if twice:
            await press(second, wait)
    elif kind == "condition":
        if roll(seed, key, "owner-holds") < 0.25:
            # Talks to the caregiver first, then decides, then hands the chat back.
            await press("take-over", max(wait - MINUTE, MINUTE))
            await press("write", wait)
            await press("hand-back", wait + 5 * MINUTE)
        if pick < 0.45:
            await press("accept", wait)
            if twice:
                await press("turn-down", wait)
        elif pick < 0.70:
            await press("turn-down", wait)
            if twice:
                await press("accept", wait)
    elif pick < 0.45:
        await press("take-over", wait)
        await press("write", wait + MINUTE)
        await press("hand-back", wait + MINUTE * (2 + int(20 * roll(seed, key, "owner-holds"))))
        if twice:
            await press("write", wait + 45 * MINUTE)   # after handing back: must be refused
    elif pick < 0.75:
        await press("done", wait)
        if twice:
            await press("done", wait)


async def on_application(conn: AsyncConnection, tenant_id: UUID, application_id: UUID,
                         person_id: UUID, when: str) -> None:
    """Decide, once, what this owner will do about an application (spec 008,
    section 3.9): when it is "opened", and again when its interview is
    "finished". A few are closed while the applicant is still answering, so a
    message of theirs and the owner's press can land at the same instant; of
    the finished ones most are shortlisted or closed, some with both buttons
    pressed at once."""
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("sim_owner"):
        return
    seed = settings.get("sim_seed", 0)
    key = f"application:{await person_key(conn, person_id)}:{when}"
    pick = roll(seed, key, "owner")
    wait = MINUTE * (1 + int(29 * roll(seed, key, "owner-when")))

    async def press(do: str) -> None:
        await jobs.enqueue(
            conn, tenant_id, "sim_owner",
            {"do": do, "application_id": str(application_id), "key": key,
             "person_id": str(person_id)},
            delay_seconds=wait,
        )

    if when == "opened":
        if pick < 0.12:
            await press("close-application")
        elif pick < 0.18:
            await press("shortlist")  # liked them before the interview was over
        return
    first, second = (("shortlist", "close-application") if pick < 0.45 else
                     ("close-application", "shortlist") if pick < 0.75 else (None, None))
    if first is None:
        return  # this one the owner never gets to
    await press(first)
    if roll(seed, key, "owner-twice") < 0.35:
        await press(second)


async def act(conn: AsyncConnection, job: Job) -> None:
    """One press of one button. A refusal is the system working (rule 16): it
    is noted, and nothing else has changed."""
    do, tenant_id = job.payload["do"], job.tenant_id
    case_id = UUID(job.payload["case_id"]) if job.payload.get("case_id") else None
    application_id = (UUID(job.payload["application_id"])
                      if job.payload.get("application_id") else None)
    person_id = UUID(job.payload["person_id"]) if job.payload.get("person_id") else None
    key = job.payload["key"]
    try:
        # A savepoint, so that a refusal undoes whatever the action had begun
        # (and lets go of its locks) while this job itself still finishes.
        async with conn.begin_nested():
            if do == "shortlist":
                await owner.shortlist(conn, tenant_id, application_id)
            elif do == "close-application":
                await owner.close_application(conn, tenant_id, application_id)
            elif do == "search-again":
                await owner.search_again(conn, tenant_id, case_id)
            elif do == "assign":
                await owner.assign(conn, tenant_id, case_id,
                                   await _someone(conn, tenant_id, case_id, key))
            elif do == "close-unfilled":
                await owner.close_unfilled(conn, tenant_id, case_id)
            elif do == "accept":
                await owner.accept(conn, tenant_id, case_id)
            elif do == "turn-down":
                await owner.turn_down(conn, tenant_id, case_id)
            elif do == "done":
                await owner.done(conn, tenant_id, case_id)
            elif do == "take-over":
                await owner.take_over(conn, tenant_id, person_id)
            elif do == "write":
                await owner.write(conn, tenant_id, person_id, SAYS, f"sim-owner-{key}-{job.id}")
            elif do == "hand-back":
                chat_case = await cases.open_chat_case(conn, person_id)
                if chat_case is None:
                    raise owner.Refused("This chat has no open case to close.")
                await owner.done(conn, tenant_id, chat_case)
            else:
                raise LookupError(f"the simulated owner does not know how to {do!r}")
    except owner.Refused as refused:
        about = ("case", case_id) if case_id else ("application", application_id)
        await events.record(
            conn, tenant_id, "sim.owner_refused", subject_type=about[0],
            subject_id=str(about[1]), reason=str(refused), data={"do": do},
        )


async def _someone(conn: AsyncConnection, tenant_id: UUID, case_id: UUID, key: str) -> UUID:
    """Whom this owner assigns: usually someone the console says can be
    assigned, sometimes someone it says cannot, as a hurried owner might."""
    case = await cases.find(conn, case_id)
    seed = (await tenants.settings(conn, tenant_id)).get("sim_seed", 0)
    everyone = await shift_monitor.caregivers_for(
        conn, tenant_id, await shift_monitor.look_at_shift(conn, case.shift_id))
    able = [row for row in everyone if row["can_assign"]]
    pool = able if able and roll(seed, key, "owner-careful") < 0.8 else everyone
    return UUID(pool[int(roll(seed, key, "owner-who") * len(pool)) % len(pool)]["id"])
