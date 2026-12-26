"""Check that the same seed gives the same run, event for event.

    timelines.py run --out quiet.jsonl             300 plain agencies, one worker
    timelines.py run --out care.jsonl --care       the same with reports on, and
                                                   with them the note after a visit
                                                   and the weekly question
    timelines.py run --out b.jsonl --care --no-notes   reports on, those two off
    timelines.py compare a.jsonl b.jsonl           every event, in order
    timelines.py compare a.jsonl b.jsonl --moments events of one moment in any order
    timelines.py compare a.jsonl b.jsonl --shifts  each shift's own steps, in order

`run` plays simulated agencies and writes each one's timeline to a file, one
line an event: when, what, about what, why, and its details. Ids differ from
run to run, so each is replaced by what a seed fixes: a person by their phone,
a shift by its client and start, a chat by its person, an offer and a case by
what they are about. Numbers the database hands out are left out.

The check the notes ask for is two runs of the same seeds, one quiet and one
with the database's clean-up forced beside it, compared with `compare`:

    while true; do psql ... -qc VACUUM; sleep 1; done

`--moments` says whether a difference is only the order of same-moment
events. `--shifts` is for reports on against reports off: nothing acts on a
report, so each shift's own steps must not move (spec 010, check 261), and
for the note and the weekly question on against off (spec 011, check 320).

Stop the app first, or use a second Postgres, as for `run_simulation.py`.
It writes no result file and changes nothing in `docs/`.
"""

import argparse
import asyncio
import json
import re
import sys
from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import simulator
from kinshift.config import Settings
from kinshift.db import Database

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# Numbers a database hands out, which no seed fixes.
SKIP = {"message_id", "message_ids", "job_id", "outbox_id", "seq", "report_seq"}
SHIFT = re.compile(r"S:[^\"/|]+@\d\d-\d\d:\d\d")


# --- run ----------------------------------------------------------------------


async def labels_of(conn: AsyncConnection) -> dict[str, str]:
    """A name for every id in one agency, made of what a seed fixes."""
    labels: dict[str, str] = {}
    for row in await conn.execute(text("SELECT id, phone, name FROM people")):
        labels[str(row.id)] = f"P:{row.phone or row.name}"
    for row in await conn.execute(text("SELECT id, name FROM clients")):
        labels[str(row.id)] = f"CL:{row.name}"
    for row in await conn.execute(text(
            "SELECT s.id, c.name, s.starts_at FROM shifts s JOIN clients c ON c.id = s.client_id")):
        labels[str(row.id)] = f"S:{row.name}@{row.starts_at:%d-%H:%M}"
    for row in await conn.execute(text("SELECT id, person_id FROM conversations")):
        labels[str(row.id)] = "CH:" + labels.get(str(row.person_id), "?")
    for row in await conn.execute(text("SELECT id, shift_id, caregiver_id, wave FROM offers")):
        labels[str(row.id)] = (f"O:{labels.get(str(row.shift_id), '?')}/"
                               f"{labels.get(str(row.caregiver_id), '?')}/{row.wave}")
    seen: dict[str, int] = {}
    for row in await conn.execute(text(
            "SELECT id, kind, shift_id, person_id FROM cases ORDER BY opened_at, id")):
        key = (f"K:{row.kind}/{labels.get(str(row.shift_id), '-')}/"
               f"{labels.get(str(row.person_id), '-')}")
        seen[key] = seen.get(key, 0) + 1
        labels[str(row.id)] = f"{key}#{seen[key]}"
    for row in await conn.execute(text("SELECT id, shift_id, booking FROM shift_reports")):
        labels[str(row.id)] = f"R:{labels.get(str(row.shift_id), '?')}/{row.booking}"
    # A note by its visit and booking, a weekly question by its client and week.
    for row in await conn.execute(text("SELECT id, shift_id, booking FROM visit_notes")):
        labels[str(row.id)] = f"N:{labels.get(str(row.shift_id), '?')}/{row.booking}"
    for row in await conn.execute(text("SELECT id, client_id, week FROM weekly_questions")):
        labels[str(row.id)] = f"W:{labels.get(str(row.client_id), '?')}/{row.week}"
    return labels


def plain(value: object, labels: dict[str, str]) -> object:
    """The same value with every id replaced by its name."""
    if isinstance(value, str):
        return UUID.sub(lambda found: labels.get(found.group(0), "?"), value)
    if isinstance(value, list):
        return [plain(one, labels) for one in value]
    if isinstance(value, dict):
        return {key: plain(one, labels) for key, one in sorted(value.items())
                if key not in SKIP}
    return value


async def timeline(conn: AsyncConnection) -> list[str]:
    labels = await labels_of(conn)
    lines = []
    for row in await conn.execute(text(
            "SELECT type, subject_type, subject_id, reason, occurred_at, data "
            "FROM events ORDER BY id")):
        data = row.data if isinstance(row.data, dict) else json.loads(row.data or "{}")
        subject = str(row.subject_id or "")
        if subject.isdigit():
            subject = "#"       # a number the database handed out
        else:
            subject = labels.get(subject, "?" if UUID.fullmatch(subject) else subject)
        lines.append(" | ".join([
            f"{row.occurred_at:%d-%H:%M:%S.%f}", row.type, f"{row.subject_type}:{subject}",
            str(plain(row.reason or "", labels)),
            json.dumps(plain(data, labels), ensure_ascii=False, sort_keys=True)]))
    return lines


async def run(args: argparse.Namespace) -> int:
    timelines: dict[int, list[str]] = {}
    measure = simulator.measure

    # A scenario deletes its agency when it ends, so the timeline is read at
    # the last moment the rows are there: when the run is measured.
    async def measure_and_keep(conn, tenant_id, seed, settings):
        outcome = await measure(conn, tenant_id, seed, settings)
        timelines[seed] = await timeline(conn)
        return outcome

    simulator.measure = measure_and_keep
    db = Database(Settings().database_url)
    gate = asyncio.Semaphore(args.parallel)
    broken: list[tuple[int, list[str]]] = []

    async def one(seed: int) -> None:
        async with gate:
            outcome = await simulator.run_scenario(
                db, seed, workers=args.workers, owner=args.owner, care=args.care,
                notes=False if args.no_notes else None)
            if outcome.violations:
                broken.append((seed, outcome.violations))

    try:
        await asyncio.gather(*(one(seed) for seed in range(args.first_seed,
                                                           args.first_seed + args.runs)))
    finally:
        simulator.measure = measure
        await db.dispose()
    with open(args.out, "w") as out:
        for seed in sorted(timelines):
            out.write(json.dumps({"seed": seed, "lines": timelines[seed]},
                                 ensure_ascii=False) + "\n")
    print(f"{len(timelines)} agencies, {sum(map(len, timelines.values()))} events, "
          f"{len(broken)} broke a rule -> {args.out}")
    for seed, found in sorted(broken)[:10]:
        print("  seed", seed, found[:3])
    return 1 if broken else 0


# --- compare ------------------------------------------------------------------


def load(path: str) -> dict[int, list[str]]:
    with open(path) as lines:
        return {(row := json.loads(line))["seed"]: row["lines"] for line in lines}


def moments(lines: list[str]) -> list[str]:
    """The same events, with those of one moment put in a fixed order."""
    return sorted(lines, key=lambda line: (line.split(" | ", 1)[0], line))


def by_shift(lines: list[str]) -> dict[str, list[str]]:
    """Each shift's own steps: the shift's and its offers', in the order made."""
    steps: dict[str, list[str]] = defaultdict(list)
    for line in lines:
        _, type_, subject, *_ = line.split(" | ")
        if not (type_.startswith("shift.") or type_.startswith("offer.")):
            continue
        found = SHIFT.search(subject) or SHIFT.search(line)
        steps[found.group(0) if found else "?"].append(line)
    return steps


def first_difference(a: list[str], b: list[str]) -> str:
    for n, (x, y) in enumerate(zip(a, b, strict=False)):
        if x != y:
            return f"event {n}:\n   A {x[:300]}\n   B {y[:300]}"
    return f"one has {len(a)} events, the other {len(b)}"


def compare(args: argparse.Namespace) -> int:
    first, second = load(args.a), load(args.b)
    if first.keys() != second.keys():
        print("not the same seeds")
        return 2
    if args.moments:
        first = {seed: moments(lines) for seed, lines in first.items()}
        second = {seed: moments(lines) for seed, lines in second.items()}
    differ, compared = [], 0
    for seed in sorted(first):
        if args.shifts:
            a, b = by_shift(first[seed]), by_shift(second[seed])
            compared += len(a)
            wrong = [key for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)]
            if wrong:
                differ.append(seed)
                if len(differ) <= 3:
                    print(f"seed {seed}: {len(wrong)} shift(s) differ, first {wrong[0]},",
                          first_difference(a.get(wrong[0], []), b.get(wrong[0], [])))
        else:
            compared += len(first[seed])
            if first[seed] != second[seed]:
                differ.append(seed)
                if len(differ) <= 3:
                    print(f"seed {seed},", first_difference(first[seed], second[seed]))
    what = "shifts" if args.shifts else "events"
    print(f"{len(first)} agencies, {compared} {what} compared; {len(differ)} agencies differ"
          + (f": {differ[:20]}" if differ else ""))
    return 1 if differ else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    running = commands.add_parser("run", help="play agencies and write their timelines")
    running.add_argument("--out", required=True)
    running.add_argument("--runs", type=int, default=300)
    running.add_argument("--first-seed", type=int, default=1000)
    running.add_argument("--parallel", type=int, default=6)
    running.add_argument("--workers", type=int, default=1)
    running.add_argument("--care", action="store_true", help="reports on (spec 010)")
    running.add_argument("--no-notes", action="store_true",
                         help="with --care: no note after a visit, no weekly question")
    running.add_argument("--owner", action="store_true", help="the simulated owner too")
    comparing = commands.add_parser("compare", help="compare two files of timelines")
    comparing.add_argument("a")
    comparing.add_argument("b")
    comparing.add_argument("--moments", action="store_true")
    comparing.add_argument("--shifts", action="store_true")
    args = parser.parse_args()
    if args.command == "run":
        return asyncio.run(run(args))
    return compare(args)


if __name__ == "__main__":
    sys.exit(main())
