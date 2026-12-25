"""Score the recruiter's markers and readers on three invented sets (spec 009,
section 3.8), and write docs/results/recruiter-marks.md.

    uv run python scripts/compare_markers.py            score, write the file, print it
    uv run python scripts/compare_markers.py --sheet    write the owner's marking sheet
    uv run python scripts/compare_markers.py --record --one    one live call each, and its cost
    uv run python scripts/compare_markers.py --record          record what is missing, then score
    uv run python scripts/compare_markers.py --record --only marks    (or: --only facts)

Keyword matching is always scored, and so is every model there is a recording
of under tests/data/recordings/. Nothing here calls a model unless --record
is given, whatever .env holds.

--sheet writes docs/results/recruiter-marking-sheet.md: 20 of the practice
interviews with a blank beside each checklist item, for the owner to fill in
with yes or no. A sheet that already has an answer on it is never written
over. Once it is filled in, the plain run reads it back and adds agreement
with a person to the results.

--record needs KINSHIFT_LLM_API_KEY. Two models are recorded. The one that
marks is --model, or KINSHIFT_LLM_MARKER_MODEL, or the wording model, or the
reading model, in that order: 84 calls from nothing. The one that reads the
five facts is KINSHIFT_LLM_MODEL, the app's own reader: 60 calls from
nothing. --only marks or --only facts records one of the two.

With --one, one call is made to each: the first practice interview is marked
and the first fact turn is read, and what the model wrote, what code kept,
the time and the tokens are printed. Do this before a long recording.
Without --one it asks whatever the recordings do not hold yet, no closer
together than --every seconds. If the provider refuses for longer than a
minute or two the run stops, keeps what it has, and the same command
continues it later. A recording left half done makes tests/test_marks_sets.py
fail: finish it, or move the file aside.

Setting KINSHIFT_LLM_MARKER_MODEL is what makes the app mark with a model.
Leave it empty until the results file says the model may.
"""

import argparse
import asyncio
import json
import statistics
import sys
from pathlib import Path

from kinshift import applications, llm, mark_scoring, marks
from kinshift.config import Settings
from kinshift.interpreter import check_applicant_form
from kinshift.llm import ComeBackLater, Pace

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
RECORDINGS = DATA / "recordings"
RESULTS = ROOT / "docs" / "results" / "recruiter-marks.md"
SHEET = RESULTS.with_name("recruiter-marking-sheet.md")


def write_sheet() -> None:
    cases = mark_scoring.load(DATA / mark_scoring.INTERVIEWS)
    if SHEET.exists():
        read = mark_scoring.read_sheet(SHEET.read_text(), cases)
        if not read.untouched:
            sys.exit(f"{SHEET.relative_to(ROOT)} already has answers on it and is left "
                     "alone. Move it aside to start a new one.")
    SHEET.write_text(mark_scoring.sheet(cases))
    print(f"Written to {SHEET.relative_to(ROOT)}: {mark_scoring.SHEET_INTERVIEWS} interviews, "
          f"{mark_scoring.SHEET_INTERVIEWS * len(mark_scoring.ITEMS)} blanks to fill with "
          "yes or no.")


def _model(settings: Settings, named: str) -> str:
    model = (named or settings.llm_marker_model or settings.llm_writer_model
             or settings.llm_model)
    if not (settings.llm_api_key and model):
        sys.exit("--record needs KINSHIFT_LLM_API_KEY and a model (--model, or one of the "
                 "KINSHIFT_LLM_..._MODEL settings).")
    return model


async def one_call(settings: Settings, model: str) -> None:
    """The one live call that comes before a long recording."""
    case = mark_scoring.load(DATA / mark_scoring.INTERVIEWS)[0]
    shown = mark_scoring.shown_for(case)
    marker = mark_scoring.markers(RECORDINGS, settings, model)[model]
    with llm.collecting() as calls:
        wrote = await marker.mark(shown)
    entries = marks.parse(wrote)
    checked = marks.check(entries or [], shown)
    print(f"Interview {case['id']}, marked by {model}.\n\nIt was shown:\n{marks.prompt(shown)}"
          f"\n\nIt wrote:\n{wrote}\n")
    if entries is None:
        print("That is not a form. In the product keyword matching would mark this one.")
    for mark in checked.marks:
        said = f"found: \"{mark.quote}\"" if mark.quote else "no words found"
        print(f"  {mark.item}: {said} (the key says "
              f"{'found' if case['key'][mark.item] else 'not found'})")
    print(f"Refused by code: {', '.join(checked.refused) or 'nothing'}")
    for call in calls:
        print(f"One call: {call.milliseconds} ms, {call.tokens_in} tokens in, "
              f"{call.tokens_out} out, outcome {call.outcome}. (Nothing is printed for a "
              "replay: this interview was then already recorded.)")


async def one_reading(settings: Settings) -> None:
    """One fact turn read live, before the 60."""
    case = mark_scoring.load(DATA / mark_scoring.FACT_TURNS)[0]
    reader = mark_scoring.readers(RECORDINGS, settings)[settings.llm_model]
    context = mark_scoring.context_of(case)
    said = [applications.without_id_numbers(body)[0] for body in case["said"]]
    with llm.collecting() as calls:
        wrote = await reader.read_applicant(said, context)
    try:
        kept = check_applicant_form(json.loads(wrote), context)
    except ValueError:
        kept = None
    print(f"\nFact turn {case['id']}, read by {settings.llm_model}.\n\nIt was shown:\n"
          f"{llm.applicant_prompt(said, context)}\n\nIt wrote:\n{wrote}\n")
    print("That is not a form: it reads as nothing." if kept is None else
          f"Code kept: {kept.facts}, language {kept.language}")
    print(f"A careful person would put: {case['expect']}")
    for call in calls:
        print(f"One call: {call.milliseconds} ms, {call.tokens_in} tokens in, "
              f"{call.tokens_out} out, outcome {call.outcome}.")


async def score(settings: Settings | None, model: str, every: float, only: str) -> None:
    def pace() -> Pace | None:
        # One pace for each model: two models are two allowances.
        return Pace(every) if settings is not None and every > 0 else None

    marking = mark_scoring.markers(RECORDINGS, settings if only != "facts" else None, model,
                                   pace())
    reading = mark_scoring.readers(RECORDINGS, settings if only != "marks" else None, pace())
    sheet = SHEET.read_text() if SHEET.exists() else None
    with llm.collecting() as calls:
        text = await mark_scoring.report(DATA, marking, reading, sheet)
    RESULTS.write_text(text)
    print(text)
    print(f"Written to {RESULTS.relative_to(ROOT)}")
    if calls:
        took = [call.milliseconds for call in calls]
        print(f"Live calls this run: {len(calls)}, median {statistics.median(took):.0f} ms, "
              f"{sum(call.tokens_in or 0 for call in calls)} tokens in, "
              f"{sum(call.tokens_out or 0 for call in calls)} out.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sheet", action="store_true",
                        help="write the owner's marking sheet and stop")
    parser.add_argument("--record", action="store_true",
                        help="ask the marking model whatever its recording lacks")
    parser.add_argument("--one", action="store_true",
                        help="with --record: one interview only, printed, then stop")
    parser.add_argument("--only", choices=("marks", "facts"), default="",
                        help="with --record: record only the marker, or only the reader")
    parser.add_argument("--model", default="", help="the model that marks, for --record")
    parser.add_argument("--every", type=float, default=9.0,
                        help="seconds between live calls (9 unless set)")
    args = parser.parse_args()
    if args.sheet:
        write_sheet()
        return
    settings = Settings() if args.record else None
    model = _model(settings, args.model) if settings is not None else ""
    try:
        if args.record and args.one:
            if args.only != "facts":
                asyncio.run(one_call(settings, model))
            if args.only != "marks":
                asyncio.run(one_reading(settings))
        else:
            asyncio.run(score(settings, model, args.every, args.only))
    except ComeBackLater as stopped:
        when = ("" if stopped.seconds is None
                else f" It said to wait about {max(1, round(stopped.seconds / 60))} minutes.")
        sys.exit("The provider is taking no more calls for now, most likely because the "
                 f"day's allowance is used.{when}\nWhat was recorded is kept. Run the same "
                 "command again later and only what is missing is asked. Nothing was scored "
                 "or written this time.")


if __name__ == "__main__":
    main()
