"""Spec 001, section 3.1: turning messages into a form, and distrusting the form."""

import json
from uuid import uuid4

import pytest

from kinshift.db import Database
from kinshift.interpreter import interpret
from kinshift.llm import RecordedReader, RuleBasedReader, ScriptedReader
from kinshift.router import OpenItem

OFFER = OpenItem(kind="offer", shift_id=uuid4(), offer_id=uuid4(),
                 label="offer: night shift, 14 Dec 8:00 pm")
OWN = OpenItem(kind="own_shift", shift_id=uuid4(), offer_id=None,
               label="your shift: night shift, 14 Dec 8:00 pm")


def form(intent: str, item: int | None = None) -> str:
    return json.dumps({"intent": intent, "item": item})


async def test_a_valid_form_is_matched_to_the_item_it_names() -> None:
    result = await interpret(ScriptedReader([form("accept", 2)]), ["Haan"], [OWN, OFFER])
    assert (result.intent, result.item) == ("accept", OFFER)


async def test_rule_4_the_reader_sees_labels_and_messages_only() -> None:
    reader = ScriptedReader([form("accept", 1)])
    await interpret(reader, ["Haan", "aa jaungi"], [OFFER])
    assert reader.calls == [(["Haan", "aa jaungi"], [OFFER.label])]


@pytest.mark.parametrize(
    "answer",
    [
        "sure, she accepts!",                       # not JSON
        json.dumps({"intent": "book_a_flight"}),    # not an intent we know
        form("accept", 7),                          # no such item
        form("accept", 0),                          # items are numbered from 1
        form("cancel", 2),                          # cancel must be about their own shift
        form("accept", 1),                          # accept must be about an offer
        json.dumps(["accept"]),                     # wrong shape
    ],
)
async def test_check_12_an_answer_that_is_not_a_valid_form_is_unclear(answer: str) -> None:
    result = await interpret(ScriptedReader([answer]), ["Haan"], [OWN, OFFER])
    assert (result.intent, result.item) == ("unclear", None)


async def test_a_missing_item_is_filled_in_when_only_one_fits() -> None:
    result = await interpret(ScriptedReader([form("cancel")]), ["nahi aa paungi"], [OWN, OFFER])
    assert (result.intent, result.item) == ("cancel", OWN)


async def test_a_missing_item_is_unclear_when_two_could_fit() -> None:
    other = OpenItem(kind="offer", shift_id=uuid4(), offer_id=uuid4(), label="offer: day shift")
    result = await interpret(ScriptedReader([form("accept")]), ["Haan"], [OFFER, other])
    assert result.intent == "unclear"


async def test_check_11_reading_inside_a_transaction_is_refused(db: Database) -> None:
    async with db.transaction():
        with pytest.raises(RuntimeError, match="transaction"):
            await interpret(ScriptedReader([form("accept", 1)]), ["Haan"], [OFFER])


@pytest.mark.parametrize(
    ("messages", "intent", "item"),
    [
        (["Haan, aa jaungi"], "accept", OFFER),
        (["ok"], "accept", OFFER),
        (["Nahi ho payega"], "decline", OFFER),
        (["Haan", "par 9 baje ke baad"], "conditional", OFFER),
        (["Aaj raat nahi aa paungi"], "cancel", OWN),
        (["kya haal hai"], "unclear", None),
    ],
)
async def test_the_no_model_reader_handles_the_plain_cases(messages, intent, item) -> None:
    items = [OFFER] if item is OFFER else [OWN] if item is OWN else [OWN, OFFER]
    result = await interpret(RuleBasedReader(), messages, items)
    assert (result.intent, result.item) == (intent, item)


async def test_a_recorded_answer_is_replayed_without_asking_again(tmp_path) -> None:
    path = tmp_path / "answers.json"
    live = ScriptedReader([form("accept", 1)])

    first = await RecordedReader(path, live).read(["Haan"], [OFFER.label])
    again = await RecordedReader(path).read(["Haan"], [OFFER.label])

    assert first == again and len(live.calls) == 1
    with pytest.raises(LookupError):
        await RecordedReader(path).read(["something new"], [OFFER.label])
