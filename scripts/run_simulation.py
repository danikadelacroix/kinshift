"""Run many simulated days and report what happened.

    uv run python scripts/run_simulation.py --runs 1000

Each run is a small made-up agency (14 caregivers, 6 clients, two days of
shifts) with cancellations, silent caregivers, no-shows, duplicate deliveries
and late replies. It needs the dev database (scripts/dev-db.sh start).
Stop the app first: its worker takes jobs for every tenant in the database and
would pick up the simulator's jobs mid-run.

The result is written to docs/results/simulation.md. A run that breaks any rule
from spec 002, section 3.5 is listed with its seed, so it can be replayed.
"""

import argparse
import asyncio
import statistics
import time
from datetime import date
from pathlib import Path

from kinshift.config import Settings
from kinshift.db import Database
from kinshift.simulator import Outcome, run_scenario

RESULTS = Path(__file__).resolve().parent.parent / "docs" / "results" / "simulation.md"


async def main(runs: int, first_seed: int, parallel: int) -> None:
    db = Database(Settings().database_url)
    gate = asyncio.Semaphore(parallel)
    started = time.perf_counter()

    async def one(seed: int) -> Outcome:
        async with gate:
            return await run_scenario(db, seed)

    outcomes = await asyncio.gather(*(one(first_seed + n) for n in range(runs)))
    await db.dispose()
    seconds = time.perf_counter() - started

    broken = [o for o in outcomes if o.violations]
    total = lambda name: sum(getattr(o, name) for o in outcomes)  # noqa: E731
    minutes = sorted(m for o in outcomes for m in o.minutes_to_fill)
    needed, covered = total("needed_cover"), total("covered")
    fillable, covered_fillable = total("fillable"), total("covered_when_fillable")
    statuses: dict[str, int] = {}
    for outcome in outcomes:
        for status, count in outcome.final_statuses.items():
            statuses[status] = statuses.get(status, 0) + count

    def share(part: int, whole: int) -> str:
        return f"{part / whole:.1%}" if whole else "n/a"

    def percentile(p: float) -> str:
        if not minutes:
            return "n/a"
        return f"{minutes[min(int(len(minutes) * p), len(minutes) - 1)]:.0f} min"

    lines = [
        "# Simulation results",
        "",
        f"Run on {date.today():%d %b %Y}: {runs} simulated agencies (seeds {first_seed} to "
        f"{first_seed + runs - 1}), {total('shifts')} shifts, {total('events')} timeline events, "
        f"in {seconds:.0f} seconds.",
        "",
        "Everything here is simulated. The caregivers are made up, their habits are drawn from",
        "a seed, and no model read any message. The numbers show how the system behaves under",
        "its own rules, not how real caregivers behave.",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Runs that broke a rule (spec 002, section 3.5) | {len(broken)} of {runs} |",
        f"| Shifts that needed cover | {needed} |",
        f"| ... that ended with a caregiver | {covered} ({share(covered, needed)}) |",
        f"| ... where someone askable would have said yes | {fillable} |",
        f"| ... and of those, how many were covered | {covered_fillable} "
        f"({share(covered_fillable, fillable)}) |",
        f"| Time from search start to confirmation, median | "
        f"{statistics.median(minutes):.0f} min |" if minutes else "| Time to fill | n/a |",
        f"| Time to confirmation, 90th percentile | {percentile(0.9)} |",
        f"| Duplicate deliveries injected and ignored | {total('duplicate_deliveries')} |",
        "",
        "Final state of every shift: "
        + ", ".join(f"{count} {status}" for status, count in sorted(statuses.items())) + ".",
        "",
    ]
    if broken:
        lines += ["## Runs that broke a rule", ""]
        lines += [f"- seed {o.seed}: {'; '.join(o.violations)}" for o in broken[:50]]
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=300)
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--parallel", type=int, default=6)
    args = parser.parse_args()
    asyncio.run(main(args.runs, args.first_seed, args.parallel))
