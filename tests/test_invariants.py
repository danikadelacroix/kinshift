"""Spec 002, sections 3.4 and 3.5: whole made-up days, and the rules that must
hold at the end of every one of them."""

from uuid import UUID, uuid4

import pytest

from kinshift import events
from kinshift.db import Database
from kinshift.simulator import check, run_scenario


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


async def test_check_12_the_same_seed_gives_the_same_day_twice(pooled: Database) -> None:
    first = await run_scenario(pooled, seed=11)
    again = await run_scenario(pooled, seed=11)

    assert first.summary() == again.summary()
    assert first.needed_cover > 0, "the scenario has to exercise something"


async def test_check_13_duplicates_late_and_simultaneous_replies_break_no_rule(
    pooled: Database,
) -> None:
    outcome = await run_scenario(pooled, seed=3, faults=True, workers=3)

    assert outcome.violations == []
    assert outcome.duplicate_deliveries > 0, "the faults really were injected"


@pytest.mark.parametrize("seed", range(20, 32))
async def test_check_14_a_seeded_day_breaks_no_rule(pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed)
    assert outcome.violations == [], f"seed {seed}"


async def test_check_15_the_runner_reports_what_needed_cover_and_what_got_it(
    pooled: Database,
) -> None:
    outcome = await run_scenario(pooled, seed=5)

    assert outcome.needed_cover >= outcome.fillable >= outcome.covered_when_fillable >= 0
    assert outcome.needed_cover >= outcome.covered
    assert len(outcome.minutes_to_fill) <= outcome.covered
    assert all(minutes >= 0 for minutes in outcome.minutes_to_fill)


# --- spec 004, section 3.7: an owner acting while replies arrive -----------------


async def test_check_55_the_same_seed_gives_the_same_day_twice_with_an_owner(
    pooled: Database,
) -> None:
    first = await run_scenario(pooled, seed=1, owner=True)
    again = await run_scenario(pooled, seed=1, owner=True)

    assert first.summary() == again.summary()
    assert first.owner_actions > 0, "the owner has to have done something"


@pytest.mark.parametrize("seed", range(40, 52))
async def test_check_56_a_seeded_day_with_an_owner_breaks_no_rule(
    pooled: Database, seed: int
) -> None:
    outcome = await run_scenario(pooled, seed=seed, owner=True, workers=3)
    assert outcome.violations == [], f"seed {seed}"


async def test_check_56_the_simulated_owner_acts_and_is_sometimes_refused(
    pooled: Database,
) -> None:
    """Rules 15 and 16 are only tested if the owner really does act, and really
    does press buttons on screens that are out of date."""
    days = [await run_scenario(pooled, seed=seed, owner=True, workers=3)
            for seed in range(40, 46)]

    assert sum(day.cases_opened for day in days) > 0
    assert sum(day.owner_actions for day in days) > 0
    assert sum(day.owner_refused for day in days) > 0
    assert all(day.violations == [] for day in days)


async def test_a_day_without_an_owner_has_no_owner_actions(pooled: Database) -> None:
    outcome = await run_scenario(pooled, seed=5)

    assert outcome.owner_actions == 0 and outcome.owner_refused == 0
    assert outcome.cases_opened > 0, "cases are opened whether or not anyone acts on them"


async def _family_rule(db: Database, tenant: UUID, told_about, steps_between: int) -> list[str]:
    """A confirmation, then other steps, then the family's message about the
    shift `told_about` picks. Returns what rule I5 says about it."""
    shift = uuid4()
    async with db.transaction(tenant) as conn:
        await events.record(conn, tenant, "shift.confirmed", subject_type="shift",
                            subject_id=str(shift), reason="A caregiver said yes")
        for _ in range(steps_between):
            await events.record(conn, tenant, "message.queued", subject_type="message",
                                subject_id="0", reason="Telling a caregiver the shift is filled")
        await events.record(
            conn, tenant, "message.queued", subject_type="message", subject_id="0",
            reason="Telling the family who is coming",
            data={"shift_id": str(told_about(shift))},
        )
        return [rule for rule in await check(conn, tenant) if rule.startswith("I5")]


async def test_found_by_the_simulator_the_family_rule_does_not_count_steps(
    db: Database, tenant: UUID
) -> None:
    """The rule looked for the family's message within forty steps of the
    confirmation. Steps are numbered across every agency, so ten agencies
    running at once pushed the message past forty and the rule cried wolf."""
    assert await _family_rule(db, tenant, lambda shift: shift, steps_between=60) == []


async def test_the_family_rule_is_about_the_shift_that_was_confirmed(
    db: Database, tenant: UUID
) -> None:
    broken = await _family_rule(db, tenant, lambda shift: uuid4(), steps_between=2)
    assert len(broken) == 1 and "without a message to the family" in broken[0]
