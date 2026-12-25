"""Turns a reader's answer into something code can act on, or into "unclear".

The reader is not trusted. Its answer must be valid JSON, name an intent we
know, point at an item that is really on this person's list, and pair the
intent with the right kind of item. Anything else is "unclear", which is always
a safe outcome: the person is asked again or the owner is told.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from kinshift import db
from kinshift.applications import PAY_PER, SHIFTS
from kinshift.enquiries import FLAGS, HOURS, LANGUAGES, PREFERENCE, WHO
from kinshift.llm import (
    ApplicantReader,
    DeskReader,
    Reader,
    area_on_list,
    next_date,
    plain,
    weekday_number,
)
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
    # They named a place the agency does not serve. Code found that place in
    # their own words (rule 35).
    elsewhere: bool = False
    # The reader said "somewhere else" and code did not find the place in their
    # words, so it was not believed. Nothing is done with this but count it.
    unplaced: bool = False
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
    checked = check_form(form, context, messages)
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


def _written(text: str) -> str:
    """What was written and nothing else: no capitals, spacing or punctuation.
    Letters, the vowel signs inside Hindi words, and digits are kept."""
    return "".join(c for c in text.casefold() if unicodedata.category(c)[0] in "LMN")


def _names_a_place(place: Any, messages: list[str], areas: list[str]) -> bool:
    """Rule 35: "we do not serve your area" needs the place. It has to be in
    the family's own words, and code must find no served area in it. A reader
    can be wrong about what a message means; it cannot make a word be in it."""
    if not isinstance(place, str):
        return False
    wrote = _written(place)
    if len(wrote) < 2 or wrote not in _written(" ".join(messages)):
        return False
    return area_on_list(plain(place), areas) is None


# The ways a reader may say when care should start, by the names in the form.
_START_SHAPES = ({"days"}, {"weekday"}, {"day"}, {"day", "month"})


def _start(said: Any, today: date) -> date | None:
    """The date a reader's "start" means (rule 37). A reader says how the date
    was said: in so many days, on a weekday, on a day of a month. Code counts
    from the agency's today, because that is a sum code never gets wrong. A
    full date is still taken as it is."""
    if isinstance(said, str):
        try:
            return date.fromisoformat(said)
        except ValueError:
            return None
    if not isinstance(said, dict) or set(said) not in _START_SHAPES:
        return None
    if "days" in said:
        days = _number(said["days"])
        if days is None or not 0 <= days <= START_WITHIN_DAYS:
            return None
        return today + timedelta(days=days)
    if "weekday" in said:
        named = said["weekday"]
        weekday = weekday_number(named) if isinstance(named, str) else None
        if weekday is None:
            return None
        # The first such day after today: said on a Monday, "Monday" is a week away.
        return today + timedelta(days=(weekday - today.weekday()) % 7 or 7)
    day = _number(said["day"])
    month = _number(said["month"]) if "month" in said else None
    if day is None or ("month" in said and month is None):
        return None
    return next_date(today, day, month)


def check_form(form: Any, context: dict[str, Any], messages: list[str]) -> EnquiryForm:
    """Keep only what checks out of a filled-in form, whoever filled it in: a
    reader, or the simulator saying what its own family meant. `messages` are
    the words the form was read from."""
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
    start = _start(form.get("start"), today)
    if start is not None and today <= start <= today + timedelta(days=START_WITHIN_DAYS):
        details["start"] = str(start)

    elsewhere = area == "elsewhere"
    placed = elsewhere and _names_a_place(form.get("place"), messages, areas)

    flags = form.get("flags") if isinstance(form.get("flags"), list) else []
    picked = _number(form.get("time"))
    return EnquiryForm(
        details=details,
        elsewhere=placed,
        unplaced=elsewhere and not placed,
        flags=frozenset(flag for flag in flags if isinstance(flag, str) and flag in FLAGS),
        # A pick means something only if two times are on offer.
        time=picked if context.get("offered") and picked in (1, 2) else None,
        language=form.get("language") if form.get("language") in LANGUAGES else None,
    )


# --- the recruiter's form (spec 008, section 3.3) ------------------------------

# Pay with no unit said is one shift's or a month's by its size.
PAY_PER_SHIFT = (200, 3000)
PAY_PER_MONTH = (5000, 60000)
YEARS = (0, 50)


@dataclass(frozen=True)
class ApplicantForm:
    """What an applicant's message told us, after checking: any of the five
    facts, by the question it answers. Every value here is one code knows."""

    facts: dict[str, Any] = field(default_factory=dict)
    language: str | None = None


NO_FACTS = ApplicantForm()


async def interpret_applicant(reader: ApplicantReader, messages: list[str],
                              context: dict[str, Any]) -> ApplicantForm:
    """Ask the reader what an applicant's messages say, and keep only what
    checks out.

    `context` is what the reader is shown: the agency's skills and areas, which
    questions already have an answer, and which one was asked. By kind only:
    no answer, no name and no phone number."""
    if db.in_transaction():
        raise RuntimeError("A reader must not be called while a transaction is open.")

    answer = await reader.read_applicant([mask_numbers(message) for message in messages],
                                         context)
    try:
        form = json.loads(answer)
    except ValueError:
        return NO_FACTS
    checked = check_applicant_form(form, context)
    return replace(checked, language=_by_script(messages, checked.language))


def check_applicant_form(form: Any, context: dict[str, Any]) -> ApplicantForm:
    """Keep only what checks out of a filled-in form, whoever filled it in: a
    reader, or the simulator saying what its own applicant meant."""
    if not isinstance(form, dict):
        return NO_FACTS
    facts: dict[str, Any] = {}

    years = _number(form.get("years"))
    if years is not None and YEARS[0] <= years <= YEARS[1]:
        facts["experience"] = years

    # A skill or an area is its number on the list the reader was shown.
    # "none" is an answer; a list with nothing code knows in it is not one.
    for name, listed in (("skills", context.get("skill_keys", [])),
                         ("areas", context.get("areas", []))):
        said = form.get(name)
        if said == "none":
            facts[name] = []
        elif isinstance(said, list):
            numbers = {_number(item) for item in said}
            known = [item for number, item in enumerate(listed, start=1) if number in numbers]
            if known:
                facts[name] = known

    said = form.get("shifts")
    if isinstance(said, list):
        shifts = [shift for shift in SHIFTS if shift in said]
        if shifts:
            facts["shifts"] = shifts

    pay = _pay(form.get("pay"))
    if pay is not None:
        facts["pay"] = pay

    language = form.get("language")
    return ApplicantForm(facts, language if language in LANGUAGES else None)


def _pay(said: Any) -> dict[str, Any] | None:
    """An amount in rupees, for one shift or for a month. With the unit said,
    the unit wins; with none, the size decides; an amount that is neither is
    dropped, and the recruiter asks."""
    amount, per = (said.get("amount"), said.get("per")) if isinstance(said, dict) else (
        said, None)
    amount = _number(amount)
    if amount is None or not PAY_PER_SHIFT[0] <= amount <= PAY_PER_MONTH[1]:
        return None
    if per not in PAY_PER:
        if amount <= PAY_PER_SHIFT[1]:
            per = "shift"
        elif amount >= PAY_PER_MONTH[0]:
            per = "month"
        else:
            return None
    return {"amount": amount, "per": per}
