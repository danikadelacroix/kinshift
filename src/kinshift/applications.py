"""Applications: someone who wants to work as a caregiver, and what they have
told us (spec 008).

An application is a row of its own. It belongs to one person and is in one
stage: interviewing, ready for the owner, shortlisted, or closed. A person has
at most one; the database keeps that (rule 45). Each of the seven questions
has at most one saved answer, and every answer names the messages it came
from (rule 43).

Locks: an application is only ever touched while its person is locked, like an
enquiry. So the order everywhere is still the person, then the shift, then the
case.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, jobs
from kinshift.cases import NotFound, Refused
from kinshift.db import from_json, to_json

# The seven questions, in the order they are asked (section 3.2).
QUESTIONS = ("experience", "skills", "areas", "shifts", "pay", "situation_1", "situation_2")
# The five a reader fills in a form for, and the two that are the applicant's
# own words.
FACTS = QUESTIONS[:5]
SITUATIONS = QUESTIONS[5:]
SHIFTS = ("day", "night", "full")
PAY_PER = ("shift", "month")

STAGES = ("interviewing", "ready", "shortlisted", "closed")
# How a stage and a question are written, on the timeline and for a screen.
STAGE_WORDS = {"interviewing": "Interviewing", "ready": "Ready for you",
               "shortlisted": "Shortlisted", "closed": "Closed"}
QUESTION_WORDS = {"experience": "Experience", "skills": "Skills", "areas": "Areas",
                  "shifts": "Shift types", "pay": "Expected pay",
                  "situation_1": "First situation", "situation_2": "Second situation"}
SHIFT_WORDS = {"day": "Day", "night": "Night", "full": "24 hours"}
NOT_ANSWERED = "Not answered"

# A sandbox takes at most this many applicants made by the visitor (rule 46).
MAX_VISITOR_APPLICANTS = 5

# Rule 41: what is taken out of an applicant's message before it is saved.
# Seven or more digits in a row, allowing spaces and dashes (an Aadhaar number
# is twelve, a phone number ten), in any script's digits; and a PAN, which is
# five letters, four digits and a letter.
_ID_NUMBER = re.compile(r"\d(?:[\s-]?\d){6,}|\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
REPLACED = "[number]"


def without_id_numbers(body: str) -> tuple[str, bool]:
    """The message with every identity number replaced, and whether one was."""
    cleaned, found = _ID_NUMBER.subn(REPLACED, body)
    return cleaned, found > 0


def holds_id_number(words: str) -> bool:
    return _ID_NUMBER.search(words) is not None


class TooMany(Exception):
    """The sandbox already has as many applicants as it may (rule 46)."""


@dataclass(frozen=True)
class Answer:
    """One question's saved answer. `answered` is False for a question asked
    twice and still not answered (rule 44). A fact's `value` is what code
    checked; a situation has none, because its answer is the messages."""

    answered: bool
    value: Any = None
    message_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class Application:
    """An application as the deciding function sees it: no ids of its own, no
    database."""

    stage: str = "interviewing"
    answers: Mapping[str, Answer] = field(default_factory=dict)
    # The question that is open, and whether it has been asked twice.
    asked: str | None = None
    asked_twice: bool = False
    # They have been told once not to send ID numbers.
    warned: bool = False

    def next_open(self) -> str | None:
        """The first question with no saved answer, in order."""
        return next((question for question in QUESTIONS if question not in self.answers), None)


COLUMNS = ("id, seq, person_id, stage, asked, asked_twice, warned, opened_at, finished_at, "
           "decided_at, marked_by, marked_at, mark_failed_at")
# The job that holds a finished interview's two answers against the checklist
# (spec 009, section 3.3).
MARKING = "mark_application"


async def new_applicant(conn: AsyncConnection, tenant_id: UUID, *, phone: str | None = None,
                        language: str = "hinglish", made_by: str | None = None):
    """Someone who wants to apply. They have no name here, so they are listed
    as "Applicant 1", "Applicant 2".

    `made_by` says where they came from: "visitor" (the sandbox's button) or
    "simulator". A sandbox takes five of the first; past that this raises
    `TooMany`.

    The tenant's row is locked first, so two made at the same moment get
    different numbers and the limit cannot be passed by a double click.
    """
    await conn.execute(text("SELECT 1 FROM tenants WHERE id = :t FOR UPDATE"), {"t": tenant_id})
    counts = (
        await conn.execute(
            text("SELECT count(*) AS everyone, "
                 "count(*) FILTER (WHERE attrs ->> 'made_by' = 'visitor') AS by_visitor "
                 "FROM people WHERE role = 'applicant'")
        )
    ).one()
    if made_by == "visitor" and counts.by_visitor >= MAX_VISITOR_APPLICANTS:
        raise TooMany
    return (
        await conn.execute(
            text(
                "INSERT INTO people (tenant_id, role, name, phone, language, attrs) "
                "VALUES (:t, 'applicant', :name, :phone, :language, CAST(:attrs AS jsonb)) "
                "RETURNING id, name"
            ),
            {"t": tenant_id, "name": f"Applicant {counts.everyone + 1}", "phone": phone,
             "language": language, "attrs": to_json({"made_by": made_by} if made_by else {})},
        )
    ).one()


async def of_person(conn: AsyncConnection, person_id: UUID):
    """This person's application, if they have one. The caller holds the
    person's lock when it means to change it."""
    return (
        await conn.execute(
            text(f"SELECT {COLUMNS} FROM applications WHERE person_id = :p"), {"p": person_id}
        )
    ).first()


async def find(conn: AsyncConnection, application_id: UUID):
    """The application as it is now, without locking it. Raises NotFound."""
    row = (
        await conn.execute(text(f"SELECT {COLUMNS} FROM applications WHERE id = :id"),
                           {"id": application_id})
    ).first()
    if row is None:
        raise NotFound("There is no such application.")
    return row


async def answers(conn: AsyncConnection, application_id: UUID) -> dict[str, Answer]:
    rows = await conn.execute(
        text("SELECT question, answered, value, message_ids FROM application_answers "
             "WHERE application_id = :a"),
        {"a": application_id},
    )
    saved = {row.question: Answer(row.answered, from_json(row.value), tuple(row.message_ids))
             for row in rows}
    # In the order they are asked, whatever order they were saved in.
    return {question: saved[question] for question in QUESTIONS if question in saved}


async def as_application(conn: AsyncConnection, row: Any) -> Application:
    return Application(stage=row.stage, answers=await answers(conn, row.id), asked=row.asked,
                       asked_twice=row.asked_twice, warned=row.warned)


async def open_new(conn: AsyncConnection, tenant_id: UUID, person_id: UUID):
    """A first message from an applicant. The caller holds the person's lock,
    which is what makes "look, then open" safe."""
    row = (
        await conn.execute(
            text(f"INSERT INTO applications (tenant_id, person_id, opened_at) "
                 f"VALUES (:t, :p, tenant_now(:t)) RETURNING {COLUMNS}"),
            {"t": tenant_id, "p": person_id},
        )
    ).one()
    await step(conn, tenant_id, row.id, person_id, "application.opened",
               "Someone applied to work as a caregiver")
    return row


async def save(conn: AsyncConnection, tenant_id: UUID, application_id: UUID,
               application: Application) -> None:
    """Write the application as the deciding function left it, but not its
    answers (`save_answer`) and never a stage only the owner may set."""
    if application.stage not in ("interviewing", "ready"):
        raise ValueError("Only the owner's action shortlists or closes an application.")
    await conn.execute(
        text(
            """
            UPDATE applications SET stage = :stage, asked = :asked, asked_twice = :twice,
                warned = :warned,
                finished_at = CASE WHEN :stage = 'ready'
                                   THEN COALESCE(finished_at, tenant_now(:t)) END
            WHERE id = :id
            """
        ),
        {"t": tenant_id, "id": application_id, "stage": application.stage,
         "asked": application.asked, "twice": application.asked_twice,
         "warned": application.warned},
    )


async def save_answer(conn: AsyncConnection, tenant_id: UUID, application_id: UUID,
                      question: str, answer: Answer) -> bool:
    """Save one question's answer. False if that question already had one: the
    first answer stands, and the database keeps it to one."""
    saved = (
        await conn.execute(
            text(
                """
                INSERT INTO application_answers (tenant_id, application_id, question, answered,
                                                 value, message_ids, saved_at)
                VALUES (:t, :a, :question, :answered, CAST(:value AS jsonb), :ids,
                        tenant_now(:t))
                ON CONFLICT (application_id, question) DO NOTHING
                RETURNING id
                """
            ),
            {"t": tenant_id, "a": application_id, "question": question,
             "answered": answer.answered,
             "value": None if answer.value is None else to_json(answer.value),
             "ids": list(answer.message_ids)},
        )
    ).first()
    return saved is not None


async def decide(conn: AsyncConnection, tenant_id: UUID, application_id: UUID, stage: str,
                 allowed_from: tuple[str, ...]) -> bool:
    """The owner's decision: shortlisted or closed. The caller holds the
    person's lock. False, with nothing changed, if the application is no
    longer in a stage this may be done from."""
    changed = (
        await conn.execute(
            text("UPDATE applications SET stage = :stage, asked = NULL, asked_twice = false, "
                 "decided_at = tenant_now(:t) "
                 "WHERE id = :id AND stage = ANY(:allowed) RETURNING id"),
            {"t": tenant_id, "id": application_id, "stage": stage,
             "allowed": list(allowed_from)},
        )
    ).first()
    return changed is not None


async def ask_for_marks(conn: AsyncConnection, tenant_id: UUID, application_id: UUID) -> None:
    """Queue the marking of this application, in the transaction that made it
    due. Asked twice while the first is still waiting, it is still one job."""
    await jobs.enqueue(conn, tenant_id, MARKING, {"application_id": str(application_id)},
                       dedupe_key=f"mark:{application_id}")


def said(question: str, answer: Answer | None, skills: Mapping[str, str] | None = None) -> str:
    """An answer as one line of plain words, for the timeline and a screen.
    `skills` gives each skill's own name."""
    if answer is None:
        return ""
    if not answer.answered:
        return NOT_ANSWERED
    value = answer.value
    if question == "experience":
        return "Under a year" if value == 0 else f"{value} year" + ("" if value == 1 else "s")
    if question == "skills":
        names = [(skills or {}).get(key, key) for key in value]
        return ", ".join(names) if names else "None of these"
    if question == "areas":
        return ", ".join(value) if value else "None of them"
    if question == "shifts":
        return ", ".join(SHIFT_WORDS[shift] for shift in value)
    if question == "pay":
        return f"₹{value['amount']:,} a {value['per']}"
    return "In their own words"


async def step(conn: AsyncConnection, tenant_id: UUID, application_id: UUID, person_id: UUID,
               type: str, reason: str, **data: Any) -> None:
    """One step of an application on the timeline, with its reason."""
    await events.record(conn, tenant_id, type, subject_type="application",
                        subject_id=str(application_id), reason=reason,
                        data={"person_id": str(person_id), **data})


__all__ = [
    "FACTS", "QUESTIONS", "SITUATIONS", "Answer", "Application", "NotFound", "Refused",
    "TooMany",
]
