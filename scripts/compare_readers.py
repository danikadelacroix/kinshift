"""Score readers on the sample replies in tests/data/replies.jsonl.

    uv run python scripts/compare_readers.py

The keyword reader is always scored. A model is scored too when
KINSHIFT_LLM_API_KEY and KINSHIFT_LLM_MODEL are set (in .env or the shell); set
KINSHIFT_LLM_BASE_URL as well to point at a provider other than OpenAI.

Model answers are saved under tests/data/recordings/, so a second run costs
nothing and gives the same result. Delete the file to ask the model afresh.

The sample is 42 invented messages. It shows whether a reader is roughly right,
not how it would do on real caregivers' messages.
"""

import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from kinshift.config import Settings
from kinshift.interpreter import interpret
from kinshift.llm import OpenAICompatibleReader, Reader, RecordedReader, RuleBasedReader
from kinshift.router import OpenItem

DATA = Path(__file__).resolve().parent.parent / "tests" / "data"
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


async def main() -> None:
    cases, settings = load(), Settings()
    readers: dict[str, Reader] = {"keywords (no model)": RuleBasedReader()}
    if settings.llm_api_key and settings.llm_model:
        live = OpenAICompatibleReader(
            api_key=settings.llm_api_key, model=settings.llm_model,
            base_url=settings.llm_base_url or None,
        )
        recording = DATA / "recordings" / f"{settings.llm_model.replace('/', '_')}.json"
        recording.parent.mkdir(exist_ok=True)
        readers[settings.llm_model] = RecordedReader(recording, live)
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
    asyncio.run(main())
