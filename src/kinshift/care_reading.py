"""What a model says a report answer or a family's message is (spec 011,
section 3.6).

Two questions to a reader, each asked with no transaction open, and each
answered with a small form. Only what is on the form is kept: anything else
(not JSON, a refusal in plain words, a word the form does not have) is no
reading at all, and code's own reading then stands.

Nothing here decides anything. What is done with a reading is decided by
`coordinator.combine` and `care_family.family_move`, where the reading that
sends more to a person wins (rule 70).
"""

import json
from dataclasses import dataclass
from typing import Any

from kinshift import db
from kinshift.interpreter import mask_numbers
from kinshift.llm import CareReader
from kinshift.reports import NO, WRITTEN, YES

NOTHING = "nothing"
# The form's four answers, as the coordinator's own readings.
_ANSWERS = {"yes": YES, "no": NO, "nothing": NOTHING, "words": WRITTEN}

ABOUT = ("who_or_when", "arrived", "complaint", "change", "money", "medical", "other")
WEEKLY = ("fine", "words", "nothing")


@dataclass(frozen=True)
class FamilyRead:
    """A model's reading of a family's messages. Each field is None when the
    model did not fill it in with a word of the form."""

    about: str | None = None
    weekly: str | None = None


def _word(form: Any, field: str) -> str | None:
    """One field of a form, as a plain lower-case word. A model can be right
    and still not fit the form to the letter (" Yes ")."""
    value = form.get(field) if isinstance(form, dict) else None
    return value.strip().lower() if isinstance(value, str) else None


def _form(answer: str) -> Any:
    try:
        return json.loads(answer)
    except ValueError:
        return None


def _no_transaction() -> None:
    if db.in_transaction():
        # Rule 3: a model call takes seconds and must never hold a lock that long.
        raise RuntimeError("A reader must not be called while a transaction is open.")


async def report_answer(reader: CareReader, messages: list[str], asked: str) -> str | None:
    """What the reader says a caregiver's reply to one report question is: a
    plain yes, a plain no, nothing in it, or their own words. None when its
    answer is not on the form.

    It is shown the question by its kind and these messages with long numbers
    masked, and nothing else."""
    _no_transaction()
    answer = await reader.read_report([mask_numbers(message) for message in messages], asked)
    return _ANSWERS.get(_word(_form(answer), "answer") or "")


async def familys_message(reader: CareReader, messages: list[str],
                          after_weekly: bool) -> FamilyRead:
    """What the reader says a client's family's messages are about and, when
    the weekly question was the last thing said to them, what they answer.
    Each field is kept or dropped by itself."""
    _no_transaction()
    form = _form(await reader.read_family([mask_numbers(message) for message in messages],
                                          after_weekly))
    about, weekly = _word(form, "about"), _word(form, "weekly")
    return FamilyRead(about if about in ABOUT else None,
                      weekly if after_weekly and weekly in WEEKLY else None)
