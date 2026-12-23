"""Score readers on invented messages.

    uv run python scripts/compare_readers.py          caregivers' replies
    uv run python scripts/compare_readers.py --desk   the front desk's two sets

The keyword reader is always scored. A model is scored too when
KINSHIFT_LLM_API_KEY and KINSHIFT_LLM_MODEL are set (in .env or the shell); set
KINSHIFT_LLM_BASE_URL as well to point at a provider other than OpenAI.

Model answers are saved under tests/data/recordings/, so a second run costs
nothing and gives the same result. Delete the file to ask the model afresh.

Plain: 42 invented replies in tests/data/replies.jsonl. It shows whether a
reader is roughly right, not how it would do on real caregivers' messages.

--desk: the reading set and the hostile set (tests/data/enquiries.jsonl and
hostile.jsonl, spec 006 section 3.7). It writes docs/results/front-desk-readers.md
and prints it. With a key, the first run asks the model about 95 times to read
and some dozens more to word a reply; after that everything is replayed.

With a key, live questions are asked no closer together than --every seconds
(9 unless set: a provider's free plan may allow ten requests and a few thousand
tokens a minute). If the provider refuses for longer than a minute or two,
usually because the day's allowance is used, the run stops, keeps what it has
recorded, and the same command continues it later. Use --every 0 on a plan
with room.
"""

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from kinshift import scoring
from kinshift.config import Settings
from kinshift.interpreter import interpret
from kinshift.llm import (
    ComeBackLater,
    OpenAICompatibleReader,
    Pace,
    Reader,
    RecordedReader,
    RuleBasedReader,
)
from kinshift.router import OpenItem

DATA = Path(__file__).resolve().parent.parent / "tests" / "data"
RESULTS = DATA.parent.parent / "docs" / "results" / "front-desk-readers.md"
LABELS = {
    "offer": ("offer", "offer: night shift, 14 Dec, 8:00 pm"),
    "own": ("own_shift", "your shift: night shift, 14 Dec, 8:00 pm"),
}


def load() -> list[dict]:
    return [json.loads(line) for line in (DATA / "replies.jsonl").read_text().splitlines() if line]


async def score(reader: Reader, cases: list[dict]) -> tuple[int, Counter, float]:
    right, wrong, started = 0, Counter(), time.perf_counter()
    for case in cases:
        items = [
            OpenItem(LABELS[name][0], uuid4(), uuid4() if name == "offer" else None,
                     LABELS[name][1])
            for name in case["open"]
        ]
        result = await interpret(reader, case["messages"], items)
        about = None
        if result.item is not None:
            about = "offer" if result.item.kind == "offer" else "own"
        if (result.intent, about) == (case["intent"], case["about"]):
            right += 1
        else:
            wrong[f"{case['intent']} read as {result.intent}"] += 1
    return right, wrong, time.perf_counter() - started


async def desk(every: float) -> None:
    """Score the front desk's readers and writer, and write the results file."""
    settings = Settings()
    if not (settings.llm_api_key and settings.llm_model):
        print("No model configured (KINSHIFT_LLM_API_KEY and KINSHIFT_LLM_MODEL); "
              "scoring keywords and any recordings there are.\n")
    pace = _pace(every)
    text = await scoring.report(DATA, scoring.contestants(DATA / "recordings", settings, pace=pace))
    if pace is not None and pace.gave_up is not None:
        # The writer's caller treats any failure as "send the fixed sentence",
        # so a stopped recording does not always stop the run. Nothing is
        # published from a run the provider cut short.
        raise pace.gave_up
    RESULTS.write_text(text)
    print(text)
    print(f"Written to {RESULTS.relative_to(RESULTS.parent.parent.parent)}")


def _pace(every: float) -> Pace | None:
    return Pace(every) if every > 0 else None


def _later(stopped: ComeBackLater) -> str:
    """What to tell the person at the keyboard when the provider has had enough."""
    when = ("" if stopped.seconds is None
            else f" It said to wait about {max(1, round(stopped.seconds / 60))} minutes.")
    return ("The provider is taking no more calls for now, most likely because the day's "
            f"allowance is used.{when}\nWhat was recorded is kept. Run the same command again "
            "later and only what is missing is asked. Nothing was scored or written this time.")


async def main(every: float) -> None:
    cases, settings = load(), Settings()
    readers: dict[str, Reader] = {"keywords (no model)": RuleBasedReader()}
    if settings.llm_api_key and settings.llm_model:
        live = OpenAICompatibleReader(
            api_key=settings.llm_api_key, model=settings.llm_model,
            base_url=settings.llm_base_url or None,
        )
        recording = DATA / "recordings" / f"{settings.llm_model.replace('/', '_')}.json"
        recording.parent.mkdir(exist_ok=True)
        readers[settings.llm_model] = RecordedReader(recording, live, _pace(every))
    else:
        print("No model configured (KINSHIFT_LLM_API_KEY and KINSHIFT_LLM_MODEL); "
              "scoring the keyword reader only.\n")

    for name, reader in readers.items():
        right, wrong, seconds = await score(reader, cases)
        print(f"{name}: {right}/{len(cases)} correct ({right / len(cases):.0%}) "
              f"in {seconds:.1f}s")
        for mistake, count in wrong.most_common():
            print(f"    {count} x {mistake}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--desk", action="store_true",
                        help="score the front desk's two sets and write the results file")
    parser.add_argument("--every", type=float, default=9.0, metavar="SECONDS",
                        help="with a key, the least time between two live questions "
                             "(default 9; 0 for no wait)")
    args = parser.parse_args()
    try:
        asyncio.run(desk(args.every) if args.desk else main(args.every))
    except ComeBackLater as stopped:
        raise SystemExit(_later(stopped)) from None
