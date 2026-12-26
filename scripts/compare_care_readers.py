"""Score how the care coordinator reads a report answer and a family's message
on two invented sets (spec 011, section 3.5), and write
docs/results/coordinator-readers.md.

    uv run python scripts/compare_care_readers.py            score, write the file, print it
    uv run python scripts/compare_care_readers.py --record --one    one live call each
    uv run python scripts/compare_care_readers.py --record          record what is missing
    uv run python scripts/compare_care_readers.py --record --only readings   (or: --only notes)

The word lists are always scored, and so is every model there is a recording
of under tests/data/recordings/. Nothing here calls a model unless --record
is given, whatever .env holds.

--record needs KINSHIFT_LLM_API_KEY. Two models are recorded. The one that
reads is --model, or KINSHIFT_LLM_CARE_MODEL, or the app's reading model
KINSHIFT_LLM_MODEL, in that order: at most 84 calls from nothing, and fewer
in fact, because what a list catches is never given to a model. The one that
words the note is --writer, or KINSHIFT_LLM_WRITER_MODEL, or the reading
model: 12 calls from nothing.

With --one, one call is made to each: the first report answer and the first
family message that no list catches are read, and the first note is worded.
What the model was shown, what it wrote and what code did with it are
printed. Do this before a long recording. Without --one it asks whatever
the recordings do not hold yet, no closer together than --every seconds. If
the provider refuses for longer than a minute or two the run stops, keeps
what it has, and the same command continues it later. A recording left half
done makes tests/test_care_sets.py fail: finish it, or move the file aside.

Setting KINSHIFT_LLM_CARE_MODEL is what makes the app read with a model.
Leave it empty until the results file says the model may read.
"""

import argparse
import asyncio
import statistics
import sys
from pathlib import Path

from kinshift import care_family, care_scoring, drafts, llm
from kinshift.config import Settings
from kinshift.interpreter import mask_numbers
from kinshift.llm import ComeBackLater, Pace

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
RECORDINGS = DATA / "recordings"
RESULTS = ROOT / "docs" / "results" / "coordinator-readers.md"


def _models(settings: Settings, reader: str, writer: str) -> tuple[str, str]:
    reads = reader or settings.llm_care_model or settings.llm_model
    words = writer or settings.llm_writer_model or settings.llm_model
    if not (settings.llm_api_key and reads and words):
        sys.exit("--record needs KINSHIFT_LLM_API_KEY and a model (--model and --writer, or "
                 "the KINSHIFT_LLM_..._MODEL settings).")
    return reads, words


def _cost(calls: list) -> None:
    for call in calls:
        print(f"One call: {call.milliseconds} ms, {call.tokens_in} tokens in, "
              f"{call.tokens_out} out, outcome {call.outcome}. (Nothing is printed for a "
              "replay: this item was then already recorded.)")


async def one_reading(settings: Settings, model: str) -> None:
    """One report answer and one family message read live, before the rest."""
    reader = care_scoring.readers(RECORDINGS, settings, model)[model]
    for case in care_scoring.load(DATA / care_scoring.REPORTS):
        # The first that no list catches: the others are never given to a model.
        if (await care_scoring.report_turn(case, None)).why not in ("problem", "emergency"):
            break
    shown = llm.report_prompt([mask_numbers(body) for body in case["messages"]],
                              case["question"])
    with llm.collecting() as calls:
        wrote = await reader.read_report([mask_numbers(body) for body in case["messages"]],
                                         case["question"])
        turn = await care_scoring.report_turn(case, reader)
    print(f"Report answer {case['id']}, read by {model}.\n\nIt was shown:\n{shown}\n\n"
          f"It wrote:\n{wrote}\n")
    print(f"Code alone read: {turn.code}. With the model's \"{turn.model}\" the reply was "
          f"{care_scoring._REPORT_OUTCOMES[turn.outcome]}. A careful person would have it "
          f"{care_scoring._REPORT_OUTCOMES[case['key']]}.")
    _cost(calls)

    messages = care_scoring.load(DATA / care_scoring.FAMILY)
    case = next(case for case in messages if care_family.for_a_reader(case["messages"]))
    after_weekly = case["after"] == "weekly_question"
    said = [mask_numbers(body) for body in case["messages"]]
    with llm.collecting() as calls:
        wrote = await reader.read_family(said, after_weekly)
        turn = await care_scoring.family_turn(case, reader)
    print(f"\nFamily message {case['id']}, read by {model}.\n\nIt was shown:\n"
          f"{llm.family_prompt(said, after_weekly)}\n\nIt wrote:\n{wrote}\n")
    print(f"Code kept: about = {turn.about}, weekly = {turn.weekly}. What became of it: "
          f"{care_scoring._FAMILY_OUTCOMES[turn.outcome]}. The key says: {case['key']}.")
    _cost(calls)


async def one_note(settings: Settings, model: str) -> None:
    """One note worded live, before the twelve."""
    writer = care_scoring.writers(RECORDINGS, settings, model)[model]
    brief = care_scoring.note_briefs()[0]
    given = drafts.for_writer(brief)
    with llm.collecting() as calls:
        worded = await drafts.word(writer, brief, care_scoring.NOTE_CAREGIVERS,
                                   timeout_seconds=30.0)
    print(f"\nThe first note, worded by {model}.\n\nIt was shown:\n{drafts.shown(given)}\n")
    if worded.outcome == "worded":
        print(f"Its draft passed the check and would be sent as:\n{worded.text}")
    elif worded.outcome == "refused":
        print(f"It wrote:\n{worded.draft}\n\nRefused by the rule \"{worded.rule}\": "
              f"{worded.why}. The fixed note would go:\n{brief['fixed']}")
    else:
        print(f"Not worded ({worded.outcome}). The fixed note would go:\n{brief['fixed']}")
    _cost(calls)


async def score(settings: Settings | None, reads: str, words: str, every: float,
                only: str) -> None:
    def pace() -> Pace | None:
        # One pace for each model: two models are two allowances.
        return Pace(every) if settings is not None and every > 0 else None

    reading = care_scoring.readers(RECORDINGS, settings if only != "notes" else None, reads,
                                   pace())
    wording = care_scoring.writers(RECORDINGS, settings if only != "readings" else None,
                                   words, pace())
    with llm.collecting() as calls:
        text = await care_scoring.report(DATA, reading, wording)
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
    parser.add_argument("--record", action="store_true",
                        help="ask the models whatever their recordings lack")
    parser.add_argument("--one", action="store_true",
                        help="with --record: one call to each, printed, then stop")
    parser.add_argument("--only", choices=("readings", "notes"), default="",
                        help="with --record: record only the reader, or only the writer")
    parser.add_argument("--model", default="", help="the model that reads, for --record")
    parser.add_argument("--writer", default="", help="the model that words, for --record")
    parser.add_argument("--every", type=float, default=9.0,
                        help="seconds between live calls (9 unless set)")
    args = parser.parse_args()
    settings = Settings() if args.record else None
    reads, words = _models(settings, args.model, args.writer) if settings else ("", "")
    try:
        if args.record and args.one:
            if args.only != "notes":
                asyncio.run(one_reading(settings, reads))
            if args.only != "readings":
                asyncio.run(one_note(settings, words))
        else:
            asyncio.run(score(settings, reads, words, args.every, args.only))
    except ComeBackLater as stopped:
        when = ("" if stopped.seconds is None
                else f" It said to wait about {max(1, round(stopped.seconds / 60))} minutes.")
        sys.exit("The provider is taking no more calls for now, most likely because the "
                 f"day's allowance is used.{when}\nWhat was recorded is kept. Run the same "
                 "command again later and only what is missing is asked. Nothing was scored "
                 "or written this time.")


if __name__ == "__main__":
    main()
