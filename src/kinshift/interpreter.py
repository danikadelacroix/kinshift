"""Turns a reader's answer into something code can act on, or into "unclear".

The reader is not trusted. Its answer must be valid JSON, name an intent we
know, point at an item that is really on this person's list, and pair the
intent with the right kind of item. Anything else is "unclear", which is always
a safe outcome: the person is asked again or the owner is told.
"""

import json
import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from kinshift import db
from kinshift.enquiries import FLAGS, HOURS, LANGUAGES, PREFERENCE, WHO
from kinshift.llm import DeskReader, Reader
from kinshift.router import OpenItem

Intent = Literal[
    "accept", "decline", "conditional", "cancel", "confirm", "check_in", "check_out", "unclear"
]

# Which kind of open item each intent has to be about.
ABOUT: dict[str, str] = {
    "accept": "offer",
    "decline": "offer",
    "conditional": "offer",
    "cancel": "own_shift",
    "confirm": "own_shift",
    "check_in": "own_shift",
    "check_out": "own_shift",
}


class Form(BaseModel):
    intent: Intent
    item: int | None = None


@dataclass(frozen=True)
class Interpretation:
    intent: Intent
    item: OpenItem | None = None


UNCLEAR = Interpretation("unclear")

# Seven or more digits in a row, allowing spaces and dashes: a phone number, an
# ID number, a bank account. None of them help decide what a reply means.
_LONG_NUMBER = re.compile(r"(?:\d[\s-]?){7,}")


def mask_numbers(message: str) -> str:
    return _LONG_NUMBER.sub("[number] ", message).strip()


async def interpret(reader: Reader, messages: list[str], items: list[OpenItem]) -> Interpretation:
    if db.in_transaction():
        # Rule 3: a model call takes seconds and must never hold a lock that long.
        raise RuntimeError("A reader must not be called while a transaction is open.")

    answer = await reader.read(
        [mask_numbers(message) for message in messages], [item.label for item in items]
    )
    try:
        form = Form.model_validate(json.loads(answer))
    except (ValueError, ValidationError):
        return UNCLEAR
    if form.intent == "unclear":
        return UNCLEAR

    fitting = [item for item in items if item.kind == ABOUT[form.intent]]
    if form.item is None:
        # Not told which item, but only one could be meant.
        return Interpretation(form.intent, fitting[0]) if len(fitting) == 1 else UNCLEAR
    if not 1 <= form.item <= len(items):
        return UNCLEAR
    chosen = items[form.item - 1]
    return Interpretation(form.intent, chosen) if chosen in fitting else UNCLEAR


# --- the front desk's form (spec 005, section 3.3) ----------------------------

# A start date may be from today to this many days ahead.
START_WITHIN_DAYS = 60


@dataclass(frozen=True)
class EnquiryForm:
    """What a family's message told us, after checking. Every value here is one
    code knows: anything else the reader returned has been dropped."""

    details: dict[str, str] = field(default_factory=dict)
    # They named a place the agency does not serve.
    elsewhere: bool = False
    flags: frozenset[str] = frozenset()
    # Which of the two offered times they picked: 1 or 2.
    time: int | None = None
    language: str | None = None


# A message that told us nothing, or an answer that was not a form at all.
NOTHING = EnquiryForm()


async def interpret_enquiry(reader: DeskReader, messages: list[str],
                            context: dict[str, Any]) -> EnquiryForm:
    """Ask the reader what a family's messages say, and keep only what checks out.

    `context` is what the reader is shown about the enquiry: today's date, the
    areas served, what is already known and what was last asked. It holds no
    name and no phone number (rule 26)."""
    if db.in_transaction():
        raise RuntimeError("A reader must not be called while a transaction is open.")

    answer = await reader.read_enquiry([mask_numbers(message) for message in messages], context)
    try:
        form = json.loads(answer)
    except ValueError:
        return NOTHING
    checked = check_form(form, context)
    return replace(checked, language=_by_script(messages, checked.language))


_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def _by_script(messages: list[str], said: str | None) -> str | None:
    """Which script a family wrote in is a fact code can see, so the reader is
    not asked to be right about it (spec 006, section 7). Devanagari is Hindi;
    Latin letters never are. Between Hinglish and English the reader says."""
    if any(_DEVANAGARI.search(message) for message in messages):
        return "hindi"
    return "hinglish" if said == "hindi" else said


def _number(value: Any) -> int | None:
    """A whole number a reader gave, bare or written as text ("3"). A model
    that has the right answer in quotes has the right answer."""
    if isinstance(value, bool):  # bool is an int in Python; "true" is not a number
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def check_form(form: Any, context: dict[str, Any]) -> EnquiryForm:
    """Keep only what checks out of a filled-in form, whoever filled it in: a
    reader, or the simulator saying what its own family meant."""
    if not isinstance(form, dict):
        return NOTHING

    details: dict[str, str] = {}
    for key, allowed in (("hours", HOURS), ("who", WHO), ("preference", PREFERENCE)):
        if isinstance(form.get(key), str) and form[key] in allowed:
            details[key] = form[key]

    areas = context.get("areas", [])
    area = form.get("area")
    number = _number(area)
    if number is not None and 1 <= number <= len(areas):
        details["area"] = areas[number - 1]

    today = date.fromisoformat(context["today"])
    try:
        start = date.fromisoformat(form["start"]) if isinstance(form.get("start"), str) else None
    except ValueError:
        start = None
    if start is not None and today <= start <= today + timedelta(days=START_WITHIN_DAYS):
        details["start"] = str(start)

    flags = form.get("flags") if isinstance(form.get("flags"), list) else []
    picked = _number(form.get("time"))
    return EnquiryForm(
        details=details,
        elsewhere=area == "elsewhere",
        flags=frozenset(flag for flag in flags if isinstance(flag, str) and flag in FLAGS),
        # A pick means something only if two times are on offer.
        time=picked if context.get("offered") and picked in (1, 2) else None,
        language=form.get("language") if form.get("language") in LANGUAGES else None,
    )
