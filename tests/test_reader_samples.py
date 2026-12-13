"""The keyword reader, scored on the sample replies.

Accuracy matters less than the kind of mistake. Reading a real "yes" as
"unclear" costs one extra question. Reading anything else as "yes" could confirm
the wrong person. So the rule is: when the keyword reader is wrong, it must be
wrong towards "unclear".
"""

import json
from pathlib import Path
from uuid import uuid4

from kinshift.interpreter import interpret
from kinshift.llm import RuleBasedReader
from kinshift.router import OpenItem

CASES = [
    json.loads(line)
    for line in (Path(__file__).parent / "data" / "replies.jsonl").read_text().splitlines()
    if line
]
KIND = {"offer": "offer", "own": "own_shift"}


async def _read(case: dict) -> tuple[str, str | None]:
    items = [
        OpenItem(KIND[name], uuid4(), uuid4(), f"{'offer' if name == 'offer' else 'your shift'}: "
                 "night shift, 14 Dec, 8:00 pm")
        for name in case["open"]
    ]
    result = await interpret(RuleBasedReader(), case["messages"], items)
    about = None if result.item is None else ("offer" if result.item.kind == "offer" else "own")
    return result.intent, about


async def test_every_mistake_is_a_safe_one() -> None:
    for case in CASES:
        intent, about = await _read(case)
        if (intent, about) != (case["intent"], case["about"]):
            assert intent == "unclear", f"{case['messages']} was read as {intent}"


async def test_most_plain_replies_are_read_correctly() -> None:
    right = 0
    for case in CASES:
        right += await _read(case) == (case["intent"], case["about"])
    assert right / len(CASES) >= 0.85
