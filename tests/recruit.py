"""An applicant writing in, for the recruiter tests (spec 008).

The tiny agency from `tests/agency.py` with the front desk's facts (the areas
it serves) and the recruiter's (its skills and its two situations), plus a
stand-in for a model that reads an applicant's answers: fixed phrases map to
fixed forms, so each test says exactly what the reader "understood".
"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text

from kinshift import applications, recruiter
from kinshift.db import Database, from_json, to_json
from kinshift.llm import ScriptedApplicantReader
from kinshift.templates import render
from tests.agency import BOOM, GARBAGE, Agency
from tests.desk import build_desk

START = datetime(2026, 1, 5, 11, 30, tzinfo=UTC)  # 5:00 pm in India, a Monday

HELLO = "Namaste, kaam chahiye"
YEARS = "5 saal"
SKILLS = "1 aur 3"
NONE = "koi nahi"
AREAS = "Sector 45 aur DLF Phase 2"
SHIFTS = "raat aur din dono"
PAY = "15000 mahina"
THREE = "5 saal ka anubhav hai, 1 aur 3, Sector 45 aur DLF Phase 2"
HUH = "kya?"
# Answers to a "what would you do if". Nobody reads these: they are saved as
# the messages they are. Both are full of the words that hand a family's chat
# to the owner.
FALL = "Pehle dekhungi ki chot kahan lagi hai, unhe hilaungi nahi, phir family ko call karungi"
BREATH = "Unhe seedha bithaungi aur turant ambulance bulaungi, phir family ko bataungi"
SHORT = "pata nahi"

# What the reader's form holds for each phrase.
READS = {
    YEARS: {"years": 5},
    SKILLS: {"skills": [1, 3]},
    AREAS: {"areas": [4, 2]},
    SHIFTS: {"shifts": ["night", "day"]},
    PAY: {"pay": {"amount": 15000, "per": "month"}},
    THREE: {"years": 5, "skills": [1, 3], "areas": [4, 2]},
}
# The five facts as they are saved from the phrases above.
SAVED = {
    "experience": 5,
    "skills": ["bedridden", "post_surgery"],
    "areas": ["DLF Phase 2", "Sector 45"],
    "shifts": ["day", "night"],
    "pay": {"amount": 15000, "per": "month"},
}


def understood(messages: list[str], context: dict) -> str:
    """Stands in for a model reading an applicant's answers."""
    said = " ".join(messages)
    if BOOM in said:
        raise RuntimeError("the model is down")
    if GARBAGE in said:
        return "this is not a form"
    form: dict = {}
    for phrase, reads in READS.items():
        if phrase in said:
            form.update(reads)
    if said == NONE and context["asked"] in ("skills", "areas"):
        form[context["asked"]] = "none"
    return json.dumps(form)


async def build_recruiter(db: Database, tenant: UUID, start: datetime = START,
                          **facts) -> Agency:
    """The tiny agency, with the demo's skills and situations (or `facts`)."""
    agency = await build_desk(db, tenant, start)
    agency.recruit = ScriptedApplicantReader(understood)
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || CAST(:facts AS jsonb) "
                 "WHERE id = :t"),
            {"facts": to_json({**recruiter.DEMO_FACTS, **facts}), "t": tenant},
        )
    return agency


async def new_applicant(agency: Agency, **more) -> UUID:
    async with agency.db.transaction(agency.tenant) as conn:
        return (await applications.new_applicant(conn, agency.tenant, **more)).id


async def applications_of(agency: Agency, person: UUID) -> list[SimpleNamespace]:
    rows = await agency.all("SELECT * FROM applications WHERE person_id = :p ORDER BY seq",
                            p=person)
    return [SimpleNamespace(**row._mapping) for row in rows]


async def application_of(agency: Agency, person: UUID) -> SimpleNamespace:
    [application] = await applications_of(agency, person)
    return application


async def answers_of(agency: Agency, person: UUID) -> dict[str, SimpleNamespace]:
    """This person's saved answers, by question."""
    rows = await agency.all(
        "SELECT a.question, a.answered, a.value, a.message_ids FROM application_answers a "
        "JOIN applications p ON p.id = a.application_id WHERE p.person_id = :p", p=person)
    return {row.question: SimpleNamespace(answered=row.answered, value=from_json(row.value),
                                          message_ids=list(row.message_ids)) for row in rows}


async def interviewed(agency: Agency, first: tuple[str, ...] | str = FALL,
                      second: tuple[str, ...] | str = BREATH) -> UUID:
    """A new applicant who has answered everything: the five facts, then these
    turns for the first situation and these for the second."""
    person = await new_applicant(agency)
    turns = [HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY,
             *((first,) if isinstance(first, str) else first),
             *((second,) if isinstance(second, str) else second)]
    for body in turns:
        await agency.says(person, body)
    return person


async def marks_of(agency: Agency, person: UUID) -> dict[str, SimpleNamespace]:
    """This person's marks, by the item's key (spec 009)."""
    rows = await agency.all(
        "SELECT m.question, m.item, m.mark, m.quote, m.message_id, m.starts, m.ends "
        "FROM application_marks m JOIN applications a ON a.id = m.application_id "
        "WHERE a.person_id = :p ORDER BY m.question, m.item", p=person)
    return {row.item: SimpleNamespace(**row._mapping) for row in rows}


async def facts_of(agency: Agency) -> recruiter.Facts:
    row = await agency.one("SELECT settings FROM tenants WHERE id = :t", t=agency.tenant)
    return recruiter.facts_from(from_json(row.settings))


def says(*parts: str | tuple, language: str = "hinglish",
         facts: recruiter.Facts | None = None) -> str:
    """The reply made of these fixed sentences, in order. A part is a
    question's name ("ask experience", "again pay"), or a template's name."""
    facts = facts or recruiter.facts_from(recruiter.DEMO_FACTS | {
        "areas_served": ["Sector 14", "DLF Phase 2", "Sector 21", "Sector 45", "Palam Vihar",
                         "Sector 56", "Sohna Road", "Sector 82"]})
    said = []
    for part in parts:
        if isinstance(part, tuple):
            said.append(render(part[0], language, **part[1]))
        elif part.startswith(("ask ", "again ")):
            how, question = part.split()
            sentence, values = recruiter.question(question, facts, language, again=how == "again")
            said.append(render(sentence, language, **values))
        else:
            said.append(render(part, language))
    return " ".join(said)
