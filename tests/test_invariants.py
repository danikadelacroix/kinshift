"""Spec 002, sections 3.4 and 3.5: whole made-up days, and the rules that must
hold at the end of every one of them."""

import pytest

from kinshift.db import Database
from kinshift.simulator import run_scenario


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
