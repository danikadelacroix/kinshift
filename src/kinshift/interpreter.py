"""Turns a reader's answer into something code can act on, or into "unclear".

The reader is not trusted. Its answer must be valid JSON, name an intent we
know, point at an item that is really on this person's list, and pair the
intent with the right kind of item. Anything else is "unclear", which is always
a safe outcome: the person is asked again or the owner is told.
"""

import json
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ValidationError

from kinshift import db
from kinshift.llm import Reader
from kinshift.router import OpenItem

Intent = Literal["accept", "decline", "conditional", "cancel", "unclear"]

# Which kind of open item each intent has to be about.
ABOUT: dict[str, str] = {
    "accept": "offer",
    "decline": "offer",
    "conditional": "offer",
    "cancel": "own_shift",
}


class Form(BaseModel):
    intent: Intent
    item: int | None = None


@dataclass(frozen=True)
class Interpretation:
    intent: Intent
    item: OpenItem | None = None


UNCLEAR = Interpretation("unclear")


async def interpret(reader: Reader, messages: list[str], items: list[OpenItem]) -> Interpretation:
    if db.in_transaction():
        # Rule 3: a model call takes seconds and must never hold a lock that long.
        raise RuntimeError("A reader must not be called while a transaction is open.")

    answer = await reader.read(messages, [item.label for item in items])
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
