"""Run many simulated days and report what happened.

    uv run python scripts/run_simulation.py --runs 1000

Each run is a small made-up agency (14 caregivers, 6 clients, two days of
shifts) with cancellations, silent caregivers, no-shows, duplicate deliveries
and late replies. It needs the dev database (scripts/dev-db.sh start).
Stop the app first: its worker takes jobs for every tenant in the database and
would pick up the simulator's jobs mid-run.

The result is written to docs/results/simulation.md. A run that breaks any rule
from spec 002, section 3.5 is listed with its seed, so it can be replayed.
Anything in that file from the heading "## Earlier runs" down is written by
hand and is kept: it records older figures and what changed since.

    uv run python scripts/run_simulation.py --runs 300 --owner

adds a simulated owner who acts on some of the cases (spec 004, section 3.7),
with three workers so the owner and the caregivers really do act at the same
moment. That run is a test of the rules, not a measure of the agent, so it is
printed and not written to the results file: the published figures stay
agent-only.

    uv run python scripts/run_simulation.py --runs 300 --front-desk

adds twelve simulated families to each agency, who write in to the front desk
(spec 005, section 3.9), with three workers. It writes
docs/results/front-desk.md and leaves simulation.md alone, so the shift figures
stay comparable. Add --owner to have a simulated owner act as well.

    uv run python scripts/run_simulation.py --runs 300 --recruiter

adds ten simulated applicants to each agency, who are interviewed by the
recruiter (spec 008, section 3.10), with three workers. It writes
docs/results/recruiter.md and leaves the other two files alone. With --owner a
simulated owner shortlists and closes some of them, a few before the interview
is over; that run is printed and not written.

    uv run python scripts/run_simulation.py --runs 300 --coordinator

turns reports on: every completed visit's caregiver is asked how it went and
answers by habit, the clients' families write in, and a simulated owner deals
with the care cases (spec 010, section 3.11), with three workers. It writes
docs/results/coordinator.md and leaves the other three files alone. With
--owner a simulated owner also acts on every other kind of case; that run is
printed and not written.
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
FRONT_DESK = RESULTS.with_name("front-desk.md")
RECRUITER = RESULTS.with_name("recruiter.md")
COORDINATOR = RESULTS.with_name("coordinator.md")
EARLIER = "## Earlier runs"
FAMILIES = 12
APPLICANTS = 10


def earlier_runs() -> list[str]:
    """The hand-written part of the results file, which a new run must not lose."""
    if not RESULTS.exists():
        return []
    written = RESULTS.read_text()
    at = written.find(EARLIER)
    return written[at:].rstrip().splitlines() if at >= 0 else []


def front_desk_report(outcomes: list[Outcome], runs: int, first_seed: int, seconds: float,
                      owner: bool) -> list[str]:
    """What the simulated families' enquiries came to (spec 005, section 3.9)."""
    broken = [o for o in outcomes if o.violations]
    total = lambda name: sum(getattr(o, name) for o in outcomes)  # noqa: E731
    could, booked = total("could_book"), total("booked_as_meant")
    ended: dict[str, int] = {}
    for outcome in outcomes:
        for how, count in outcome.enquiries_ended.items():
            ended[how] = ended.get(how, 0) + count
    families = sum(ended.values())
    lines = [
        "# Front desk: simulation results",
        "",
        f"Run on {date.today():%d %b %Y}: {runs} simulated agencies (seeds {first_seed} to "
        f"{first_seed + runs - 1}), each with {FAMILIES} simulated families writing in"
        + (" and a simulated owner acting on cases" if owner else "")
        + f", three workers, in {seconds:.0f} seconds.",
        "",
        "Everything here is simulated. The families are made up and their habits are drawn",
        "from a seed. Each simulated message carries what it means, so no reader, keyword or",
        "model, read anything: these numbers measure the steps the front desk takes, not how",
        "well it reads. Reading is measured separately, on written messages (spec 006).",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Runs that broke a rule (I1 to I6, I8 to I15) | {len(broken)} of {runs} |",
        f"| Families who wrote in | {families} |",
        f"| Enquiries opened | {total('enquiries')} |",
        f"| Prices told, every one checked against the rate card | {total('prices_told')} |",
        f"| Enquiries offered callback times more than once | {total('times_offered_again')} |",
        "| Families who want something the agency serves, answer every question and raise "
        f"nothing | {could} |",
        "| ... and of those, ended with a callback booked and exactly the details they gave | "
        f"{booked} ({booked / could:.1%}) |" if could else "| ... booked | n/a |",
        "",
        "The product plan's target for the last line is 95%.",
        "",
        "How each family's enquiry stood at the end of the run:",
        "",
        "| Ended as | Families |",
        "|---|---|",
    ]
    names = {"booked": "Callback booked", "not served": "Closed: the area is not served",
             "collecting": "Still collecting details (the family stopped answering)",
             "choosing": "Offered times, none picked (the family stopped answering)"}
    for how, count in sorted(ended.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"| {names.get(how, 'Handed to the owner: ' + how)} | {count} |")
    lines.append("")
    if broken:
        lines += ["## Runs that broke a rule", ""]
        lines += [f"- seed {o.seed}: {'; '.join(o.violations)}" for o in broken[:50]]
        lines.append("")
    return lines


def recruiter_report(outcomes: list[Outcome], runs: int, first_seed: int, seconds: float,
                     owner: bool) -> list[str]:
    """What the simulated applicants' interviews came to (spec 008, section 3.10)."""
    broken = [o for o in outcomes if o.violations]
    total = lambda name: sum(getattr(o, name) for o in outcomes)  # noqa: E731
    could, finished = total("could_finish"), total("finished_as_meant")
    took = sorted(messages for o in outcomes for messages in o.interview_messages)
    ended: dict[str, int] = {}
    for outcome in outcomes:
        for how, count in outcome.applications_ended.items():
            ended[how] = ended.get(how, 0) + count
    lines = [
        "# Recruiter: simulation results",
        "",
        f"Run on {date.today():%d %b %Y}: {runs} simulated agencies (seeds {first_seed} to "
        f"{first_seed + runs - 1}), each with {APPLICANTS} simulated applicants"
        + (" and a simulated owner shortlisting and closing some of them" if owner else "")
        + f", three workers, in {seconds:.0f} seconds.",
        "",
        "Everything here is simulated. The applicants are made up and their habits are drawn",
        "from a seed: their five facts, how they answer, whether they send an identity number",
        "nobody asked for, and whether they stop part-way. Each simulated message carries",
        "what it means, so no reader, keyword or model, read anything: these numbers measure",
        "the steps the recruiter takes, not how well it reads. How well answers are read and",
        "marked is measured on written answers, in `recruiter-marks.md`.",
        "",
        "A finished interview's two \"what would you do if\" answers are held against the",
        "agency's checklist by keyword matching, with no model call (spec 009). The simulated",
        "applicants say one of a few fixed sentences, so the marks below say that the marking",
        "ran for every one of them, not that it marks well.",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Runs that broke a rule (I1 to I6, I8 to I21) | {len(broken)} of {runs} |",
        f"| Applicants who wrote in | {sum(ended.values()) - ended.get('Never wrote', 0)} |",
        f"| Applications opened | {total('applications')} |",
        "| Messages an identity number was taken out of before anything was saved | "
        f"{total('ids_replaced')} |",
        f"| Questions asked a second time | {total('asked_twice')} |",
        f"| ... and saved as \"not answered\" after the second | {total('questions_given_up')} |",
        "| Applicants who answer every question, the second time if not the first | "
        f"{could} |",
        "| ... and of those, interviews that finished with exactly the five facts they meant | "
        f"{finished} ({finished / could:.1%}) |" if could else "| ... finished | n/a |",
        "| Messages such an applicant sent to finish: median, fewest, most | "
        f"{statistics.median(took):.0f}, {took[0]}, {took[-1]} |" if took
        else "| Messages to finish | n/a |",
        "| Finished interviews, and how many of them were held against the checklist | "
        f"{total('interviews_finished')}, {total('interviews_marked')} |",
        "| Marks made for an answered situation, and how many of them were \"found\" | "
        f"{total('marks_made')}, {total('marks_found')} |",
        f"| Model calls made to mark | {total('marker_calls')} |",
        "",
        "How each application stood at the end of the run:",
        "",
        "| Ended as | Applicants |",
        "|---|---|",
    ]
    names = {"Ready for you": "Interview finished, waiting for the owner",
             "Interviewing": "Still being interviewed (the applicant stopped answering)",
             "Shortlisted": "Shortlisted by the owner", "Closed": "Closed by the owner"}
    for how, count in sorted(ended.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"| {names.get(how, how)} | {count} |")
    lines.append("")
    if broken:
        lines += ["## Runs that broke a rule", ""]
        lines += [f"- seed {o.seed}: {'; '.join(o.violations)}" for o in broken[:50]]
        lines.append("")
    return lines


def coordinator_report(outcomes: list[Outcome], runs: int, first_seed: int, seconds: float,
                       owner: bool) -> list[str]:
    """What the reports, the care cases and the families' messages came to
    (spec 010, section 3.11)."""
    broken = [o for o in outcomes if o.violations]
    total = lambda name: sum(getattr(o, name) for o in outcomes)  # noqa: E731

    def summed(name: str) -> dict[str, int]:
        ended: dict[str, int] = {}
        for outcome in outcomes:
            for how, count in getattr(outcome, name).items():
                ended[how] = ended.get(how, 0) + count
        return dict(sorted(ended.items(), key=lambda item: (-item[1], item[0])))

    completed = sum(o.final_statuses.get("completed", 0) for o in outcomes)
    said, reached = total("problems_said"), total("problems_reached")
    held = summed("family_lines_held")
    owed, got = total("family_owed"), total("family_reached")
    lines = [
        "# Care coordinator: simulation results",
        "",
        f"Run on {date.today():%d %b %Y}: {runs} simulated agencies (seeds {first_seed} to "
        f"{first_seed + runs - 1}), each asking its caregivers how every completed visit went,"
        " with the clients' families writing in and a simulated owner dealing with the care "
        "cases" + (", and with every other kind of case" if owner else "")
        + f", three workers, in {seconds:.0f} seconds.",
        "",
        "Everything here is simulated. The caregivers and families are made up and their",
        "habits are drawn from a seed: who answers, who answers late, who stops halfway, and",
        "in whose report a problem is planted. Each simulated message carries what it means,",
        "so no reader read anything: these numbers measure the steps the coordinator takes,",
        "not how well it reads. A typed answer is read by counting and matching words, and",
        "how well that reads is not measured here (spec 011 scores it on written reports).",
        "",
        "A planted problem's words are one of a few fixed sentences. \"Reached the owner\"",
        "means those words are on a case for the owner, character for character.",
        "",
        "Since spec 011 a family is also sent a note after each completed visit and asked,",
        "once a week, how the care has been. A week in these runs is one day, so that two",
        "days hold two questions. Simulated families thank us for a note, answer the",
        "weekly question in one of four ways or not at all, and each of their messages",
        "carries what it means. How well typed words are read is in",
        "`coordinator-readers.md`, not here.",
        "",
        "These runs use three workers, so that the owner, the caregivers and the families",
        "really do act at the same moment. Who goes first at such a moment is the machine's,",
        "not the seed's, so two runs of the same code differ by a few in the lines about",
        "visits and reports (on 26 Dec 2026, 16 to 20 of the 300 agencies against a run with",
        "one worker). No rule may break in any of them. The comparison that must be exact is",
        "made with one worker: with notes and the weekly question on and off, every agency's",
        "report numbers are the same (spec 011, section 7).",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Runs that broke a rule (I1 to I6, I8 to I31) | {len(broken)} of {runs} |",
        f"| Model calls made | {total('model_calls')} |",
        f"| Visits completed | {completed} |",
        f"| Reports opened, one for each | {total('reports')} |",
        f"| Report questions asked a second time | {total('report_asked_twice')} |",
        "| Questions saved as \"not answered\" (after the second asking, or at the report's "
        f"closing time) | {total('report_given_up')} |",
        f"| Reports the dice planted a problem in | {total('problems_planted')} |",
        f"| Planted problems the caregiver did say | {said} |",
        "| ... and of those said, reached the owner, word for word | "
        f"{reached} ({reached / said:.1%}) |" if said else "| ... reached the owner | n/a |",
        "| Planted on a caregiver who stopped answering before saying it | "
        f"{total('problems_never_said')} |",
        f"| Care cases opened (from reports and from families) | {total('care_cases')} |",
        "| Families sent the one line, because the case was still open when the owner's "
        f"time ran out | {total('family_lines')} |",
    ]
    lines += [f"| Line not sent: {why} | {count} |" for why, count in held.items()]
    lines += [
        f"| Messages from clients' families | {total('family_messages')} |",
        "| Notes sent to a family after a visit | "
        f"{total('notes_told_us') + total('notes_plain')} |",
        "| ... that say the caregiver told us the visit went as usual | "
        f"{total('notes_told_us')} |",
        f"| ... that say only who came and when | {total('notes_plain')} |",
        f"| Notes that waited for a care case | {total('notes_held')} |",
        f"| Notes moved to six in the morning by quiet hours | {total('notes_moved')} |",
    ]
    lines += [f"| Note not sent: {why} | {count} |"
              for why, count in summed("notes_not_sent").items()]
    lines += [
        f"| Weekly questions asked | {total('weekly_asked')} |",
        f"| ... asked a second time | {total('weekly_asked_twice')} |",
    ]
    lines += [f"| Week not asked: {why} | {count} |"
              for why, count in summed("weekly_not_asked").items()]
    lines += [
        "| Thank-yous kept, with nothing sent and no case | "
        f"{total('acknowledgements')} |",
        f"| What a family wrote that should reach the owner | {owed} |",
        f"| ... and did, word for word | {got} ({got / owed:.1%}) |" if owed
        else "| ... and did | n/a |",
        "",
        "The product plan's measure for this agent is the planted problems line: every one",
        "that was said must reach the owner.",
        "",
        "How each report stood at the end of the run:",
        "",
        "| Ended as | Reports |",
        "|---|---|",
    ]
    lines += [f"| {how} | {count} |" for how, count in summed("reports_ended").items()]
    lines += ["", "How each care case stood at the end of the run:", "",
              "| Ended as | Cases |", "|---|---|"]
    lines += [f"| {how} | {count} |" for how, count in summed("care_cases_ended").items()]
    lines += ["", "What became of each note that waited for a care case:", "",
              "| Ended as | Notes |", "|---|---|"]
    lines += [f"| {how} | {count} |" for how, count in summed("notes_held_ended").items()]
    lines += ["", "How each weekly question that was asked ended:", "",
              "| Ended as | Questions |", "|---|---|"]
    lines += [f"| {how} | {count} |" for how, count in summed("weekly_ended").items()]
    names = {"care_who_booked": "Told who is booked, from the roster",
             "care_who_now": "Told who is with the client now, and since when",
             "care_who_arranging": "Told that a caregiver is being arranged",
             "care_arrived": "Told the check-in time",
             "care_not_arrived": "Told that she has not checked in yet"}
    lines += ["", "What became of each message from a client's family:", "",
              "| What happened | Messages |", "|---|---|"]
    lines += [f"| {names.get(what, 'To the owner, with their words: ' + what)} | {count} |"
              for what, count in summed("family_answers").items()]
    lines.append("")
    if broken:
        lines += ["## Runs that broke a rule", ""]
        lines += [f"- seed {o.seed}: {'; '.join(o.violations)}" for o in broken[:50]]
        lines.append("")
    return lines


async def main(runs: int, first_seed: int, parallel: int, owner: bool = False,
               front_desk: bool = False, recruiter: bool = False,
               coordinator: bool = False) -> None:
    db = Database(Settings().database_url)
    gate = asyncio.Semaphore(parallel)
    started = time.perf_counter()

    async def one(seed: int) -> Outcome:
        async with gate:
            return await run_scenario(
                db, seed, owner=owner,
                workers=3 if owner or front_desk or recruiter or coordinator else 1,
                families=FAMILIES if front_desk else 0,
                applicants=APPLICANTS if recruiter else 0, care=coordinator)

    outcomes = await asyncio.gather(*(one(first_seed + n) for n in range(runs)))
    await db.dispose()
    seconds = time.perf_counter() - started

    if coordinator:
        lines = coordinator_report(outcomes, runs, first_seed, seconds, owner)
        print("\n".join(lines))
        if owner or front_desk or recruiter:
            print("Not written to the results file: the published figures are the "
                  "coordinator's alone.")
        else:
            COORDINATOR.parent.mkdir(parents=True, exist_ok=True)
            COORDINATOR.write_text("\n".join(lines))
        return
    if recruiter:
        lines = recruiter_report(outcomes, runs, first_seed, seconds, owner)
        print("\n".join(lines))
        if owner or front_desk:
            print("Not written to the results file: the published figures are the "
                  "recruiter's alone.")
        else:
            RECRUITER.parent.mkdir(parents=True, exist_ok=True)
            RECRUITER.write_text("\n".join(lines))
        return
    if front_desk:
        lines = front_desk_report(outcomes, runs, first_seed, seconds, owner)
        print("\n".join(lines))
        if owner:
            print("Not written to the results file: the published figures are agent-only.")
        else:
            FRONT_DESK.parent.mkdir(parents=True, exist_ok=True)
            FRONT_DESK.write_text("\n".join(lines))
        return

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
        f"| ... where, in the last search, someone askable would have said yes | {fillable} |",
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
        lines.append("")
    if owner:
        print(f"With a simulated owner: {runs} agencies (seeds {first_seed} to "
              f"{first_seed + runs - 1}) in {seconds:.0f} seconds.")
        print(f"Runs that broke a rule: {len(broken)} of {runs}.")
        print(f"Cases opened: {total('cases_opened')}. Owner actions: {total('owner_actions')}. "
              f"Refused as out of date or not allowed: {total('owner_refused')}.")
        print(f"Shifts that needed cover: {needed}; ended with a caregiver: {covered} "
              f"({share(covered, needed)}).")
        print("\n".join(f"- seed {o.seed}: {'; '.join(o.violations)}" for o in broken[:50]))
        print("Not written to the results file: the published figures are agent-only.")
        return
    lines += earlier_runs()
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=300)
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--parallel", type=int, default=6)
    parser.add_argument("--owner", action="store_true",
                        help="add a simulated owner; prints, and leaves the results file alone")
    parser.add_argument("--front-desk", action="store_true",
                        help="add simulated families; writes docs/results/front-desk.md")
    parser.add_argument("--recruiter", action="store_true",
                        help="add simulated applicants; writes docs/results/recruiter.md")
    parser.add_argument("--coordinator", action="store_true",
                        help="turn reports on; writes docs/results/coordinator.md")
    args = parser.parse_args()
    asyncio.run(main(args.runs, args.first_seed, args.parallel, args.owner, args.front_desk,
                     args.recruiter, args.coordinator))
