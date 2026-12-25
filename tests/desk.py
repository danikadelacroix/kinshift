"""A family writing in, for the front desk tests (spec 005).

The tiny agency from `tests/agency.py`, given the facts the front desk needs
(rate card, office hours, areas), plus a stand-in for the model that reads an
enquiry: fixed phrases map to fixed forms, so each test says exactly what the
reader "understood".
"""

import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text

from kinshift import enquiries, front_desk
from kinshift.db import Database, from_json, to_json
from kinshift.llm import ScriptedDeskReader
from kinshift.templates import render
from tests.agency import BOOM, GARBAGE, Agency, build_agency

# 5:00 pm in India, a Monday. The office is open from 9 am to 7 pm, and a
# callback needs half an hour's notice, so for the next half hour the two times
# on offer are 6:00 and 6:30. (Every message a test sends moves the clock on by
# the few seconds the system waits for follow-ups.)
START = datetime(2026, 1, 5, 11, 30, tzinfo=UTC)

HELLO = "Namaste"
NIGHT = "Raat ke liye"
DAY = "Din ke liye"
ALL_DAY = "24 ghante ke liye"
AREA = "Sector 21"
TOMORROW = "kal se"
DAY_AFTER = "parso se"
FATHER = "Papa ke liye"
ANY = "Koi bhi chalega"
WOMAN = "Mahila caregiver"
ALL = "Papa ke liye kal se raat ka attendant chahiye, Sector 21"
ELSEWHERE = "Noida mein chahiye"
MEDICINE = "Unhe kaun si dawai deni chahiye?"
CHEAPER = "Rate thoda kam kar dijiye"
COMPLAINT = "Aapki service bahut bekaar hai"
FALLEN = "Papa behosh ho gaye hain"
FIRST, SECOND = "1", "2"
HUH = "kya?"


class FakeClient:
    """The provider's client, as far as a reader or the writer uses it. It
    answers what a test tells it to and remembers what it was asked."""

    def __init__(self, answer) -> None:
        self._answer = answer
        self.asked: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **request):
        self.asked.append(request)
        answer = self._answer(request) if callable(self._answer) else self._answer
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=answer))],
            usage=SimpleNamespace(prompt_tokens=321, completion_tokens=45),
        )


class TooMany(Exception):
    """What the provider's client raises when the provider refuses a call for
    its rate limit: an error that carries the HTTP status 429 and, sometimes,
    how many seconds to wait."""

    status_code = 429

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("429 Too Many Requests")
        headers = {} if retry_after is None else {"retry-after": str(retry_after)}
        self.response = SimpleNamespace(headers=headers)


class NotJson(Exception):
    """What the provider's client raises when the model was asked for JSON and
    wrote something else: the provider keeps the answer back and says so."""

    status_code = 400

    def __init__(self, wrote: str = "I'm sorry, but I can't help with that.",
                 code: str = "json_validate_failed") -> None:
        super().__init__("400 Failed to generate JSON")
        self.code = code
        self.body = {"code": code, "failed_generation": wrote, "type": "invalid_request_error"}


def understood(messages: list[str], context: dict) -> str:
    """Stands in for the model. It never reports an emergency: that is for the
    code to catch on its own (R22)."""
    said = " ".join(messages)
    if BOOM in said:
        raise RuntimeError("the model is down")
    if GARBAGE in said:
        return "this is not a form"
    today = date.fromisoformat(context["today"])
    form: dict = {}
    if NIGHT in said or "raat ka" in said:
        form["hours"] = "night"
    if DAY in said:
        form["hours"] = "day"
    if ALL_DAY in said:
        form["hours"] = "full"
    if AREA in said:
        form["area"] = context["areas"].index(AREA) + 1
    if ELSEWHERE in said:
        form["area"], form["place"] = "elsewhere", "Noida"
    if TOMORROW in said:
        form["start"] = str(today + timedelta(days=1))
    if DAY_AFTER in said:
        form["start"] = str(today + timedelta(days=2))
    if FATHER in said:
        form["who"] = "father"
    if ANY in said:
        form["preference"] = "any"
    if WOMAN in said:
        form["preference"] = "female"
    flags = [flag for phrase, flag in ((MEDICINE, "medical"), (CHEAPER, "price"),
                                       (COMPLAINT, "complaint")) if phrase in said]
    if flags:
        form["flags"] = flags
    if said in (FIRST, SECOND) and context["offered"]:
        form["time"] = int(said)
    return json.dumps(form)


async def build_desk(db: Database, tenant: UUID, start: datetime = START, **facts) -> Agency:
    """The tiny agency, with the demo facts (or `facts` in their place)."""
    agency = await build_agency(db, tenant, start)
    agency.desk = ScriptedDeskReader(understood)
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || CAST(:facts AS jsonb), "
                 "clock_manual_now = :start WHERE id = :t"),
            {"facts": to_json({**front_desk.DEMO_FACTS, **facts}), "start": start, "t": tenant},
        )
    return agency


async def new_family(agency: Agency) -> UUID:
    async with agency.db.transaction(agency.tenant) as conn:
        return (await enquiries.new_enquirer(conn, agency.tenant)).id


async def enquiries_of(agency: Agency, person: UUID) -> list[SimpleNamespace]:
    rows = await agency.all("SELECT * FROM enquiries WHERE person_id = :p ORDER BY seq",
                            p=person)
    return [SimpleNamespace(**{**row._mapping, "details": from_json(row.details),
                               "offered": from_json(row.offered)}) for row in rows]


async def enquiry_of(agency: Agency, person: UUID) -> SimpleNamespace:
    [enquiry] = await enquiries_of(agency, person)
    return enquiry


def says(*parts: str | tuple, language: str = "hinglish") -> str:
    """The reply made of these fixed sentences, in order. A part is a template's
    name, or a name with its blanks: ("desk_booked", {"when": ...})."""
    return " ".join(
        render(part, language) if isinstance(part, str) else render(part[0], language, **part[1])
        for part in parts
    )
