"""Why did a shift go uncovered when someone would have said yes?

    uv run python scripts/explain_misses.py --runs 300

Re-runs simulated agencies (the same ones as run_simulation.py for the same
seeds) and, before each is deleted, looks at every shift that needed cover,
had at least one askable caregiver who would have accepted, and still ended
without one. Each is described by three facts:

- whether it had been filled once already (and the replacement was then lost),
- why the owner was told,
- what happened to each willing caregiver's offer, or "never asked".

It only reads. Stop the app first, as for run_simulation.py.
"""

import argparse
import asyncio
from collections import Counter
from uuid import UUID

from sqlalchemy import text

from kinshift import handlers, sim, tenants
from kinshift.config import Settings
from kinshift.db import Database, from_json, set_tenant
from kinshift.llm import RuleBasedReader
from kinshift.simulator import COVERED, START, seed_scenario
from kinshift.worker import Worker


async def misses(db: Database, seed: int) -> list[tuple]:
    settings = {"debounce_seconds": 5, "simulate_replies": True, "sim_seed": seed,
                "sim_faults": True}
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name=f"Scenario {seed}", kind="test", clock_mode="manual", manual_now=START,
            settings=settings,
        )
        await set_tenant(conn, tenant_id)
        await seed_scenario(conn, tenant_id, seed, settings, 14, 6, 2, 0.35)
    try:
        plain, staged, on_failure = handlers.build(RuleBasedReader())
        worker = Worker(db, plain, staged=staged, on_failure=on_failure, only_tenant=tenant_id)
        await worker.run_until_idle(advance_clock=True, max_jobs=50_000)
        async with db.transaction(tenant_id) as conn:
            return await explain(conn, settings)
    finally:
        async with db.transaction() as conn:
            await tenants.delete(conn, tenant_id)


async def explain(conn, settings: dict) -> list[tuple]:
    phones = {str(r.id): r.phone or "" for r in await conn.execute(
        text("SELECT id, phone FROM people"))}
    shifts = {r.id: r for r in await conn.execute(
        text("SELECT id, status, escalation_reason FROM shifts"))}
    events = (await conn.execute(text(
        "SELECT type, subject_id, reason, data FROM events WHERE type IN "
        "('shift.search_started', 'shift.confirmed', 'shift.opened', 'shift.cancelled') "
        "ORDER BY id"))).all()
    offers: dict[UUID, dict[str, str]] = {}
    for r in await conn.execute(text("SELECT shift_id, caregiver_id, status FROM offers")):
        offers.setdefault(r.shift_id, {})[str(r.caregiver_id)] = r.status

    willing: dict[UUID, set[str]] = {}
    searches: Counter = Counter()
    confirmed: Counter = Counter()
    opened_because: dict[UUID, str] = {}
    for e in events:
        shift_id = UUID(e.subject_id)
        if e.type == "shift.search_started":
            searches[shift_id] += 1
            which = await sim.shift_key(conn, shift_id)
            for person in from_json(e.data).get("could_ask", []):
                if sim.answer_to_offer(settings, phones[person], which) == "accept":
                    willing.setdefault(shift_id, set()).add(person)
            willing.setdefault(shift_id, set())
        elif e.type == "shift.confirmed":
            confirmed[shift_id] += 1
        else:
            opened_because[shift_id] = e.reason

    found = []
    for shift_id, people in willing.items():
        shift = shifts[shift_id]
        if not people or shift.status in COVERED:
            continue
        fates = sorted(offers.get(shift_id, {}).get(p, "never asked") for p in people)
        found.append((
            "filled once, then lost" if confirmed[shift_id] else "never filled",
            f"{searches[shift_id]} search(es)",
            opened_because.get(shift_id, "?"),
            shift.escalation_reason,
            ", ".join(fates),
        ))
    return found


async def main(runs: int, first_seed: int, parallel: int) -> None:
    db = Database(Settings().database_url)
    gate = asyncio.Semaphore(parallel)

    async def one(seed: int) -> list[tuple]:
        async with gate:
            return await misses(db, seed)

    results = await asyncio.gather(*(one(first_seed + n) for n in range(runs)))
    await db.dispose()
    every = [miss for result in results for miss in result]
    print(f"{len(every)} fillable shifts went uncovered in {runs} runs "
          f"(seeds {first_seed} to {first_seed + runs - 1})\n")
    for position in range(5):
        print(["Filled before?", "Searches", "Why it opened (last)", "Why the owner was told",
               "Willing caregivers' offers"][position])
        for value, count in Counter(m[position] for m in every).most_common(12):
            print(f"  {count:4d}  {value}")
        print()
    print("Whole stories, most common first")
    for story, count in Counter(every).most_common(15):
        print(f"  {count:4d}  {' | '.join(story)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=300)
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--parallel", type=int, default=6)
    args = parser.parse_args()
    asyncio.run(main(args.runs, args.first_seed, args.parallel))
