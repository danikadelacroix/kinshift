"""What the owner's console shows (spec 004, sections 3.8 and 3.9).

Reading only. Everything the page needs to draw a case is worked out here: the
facts, the trail, and the list of what may be done to it right now. The page
shows that list and decides nothing itself (rule 14). To change anything the
page calls an action in `owner.py`, which checks again under the locks.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    applications,
    care_notes,
    care_weekly,
    cases,
    coordinator,
    enquiries,
    events,
    front_desk,
    gateway,
    marks,
    owner,
    recruiter,
    reports,
    shift_monitor,
    tenants,
)
from kinshift.db import from_json

# Who decided what, in the owner's words. The page shows these as they are.
SAID = {
    "sent": "Has not answered yet",
    "accepted": "Said yes",
    "declined": "Said no",
    "conditional": "Said yes, with a condition",
    "withdrawn": "Offer withdrawn before they answered",
    "expired": "Did not answer",
    # Was confirmed for the shift, then cancelled or did not turn up.
    "cancelled": "Said yes, then dropped out",
}

OPEN_SHOWN = 100
CLOSED_SHOWN = 10

_CASES = """
    SELECT k.id, k.kind, k.status, k.reason, k.outcome, k.notes, k.opened_at, k.closed_at,
           k.family_line_due_at, k.family_told_at,
           s.id AS shift_id, s.status AS shift_status, s.starts_at, s.ends_at,
           s.ends_at <= tenant_now(:t) AS ended,
           c.name AS client, COALESCE(c.prefs->>'area', c.pincode, '') AS area,
           b.name AS caregiver,
           p.id AS person_id, p.name AS person, p.role,
           EXISTS (SELECT 1 FROM conversations h
                   WHERE h.person_id = p.id AND h.human_control) AS held
    FROM cases k
    LEFT JOIN shifts s ON s.id = k.shift_id
    LEFT JOIN clients c ON c.id = s.client_id
    LEFT JOIN people b ON b.id = s.caregiver_id
    LEFT JOIN people p ON p.id = k.person_id
"""


async def list_cases(conn: AsyncConnection, tenant_id: UUID, state: str) -> list[dict]:
    """The inbox (newest first), or the last few settled cases."""
    order = ("WHERE k.status = 'closed' ORDER BY k.closed_at DESC, k.seq DESC LIMIT :n"
             if state == "closed" else
             "WHERE k.status = 'open' ORDER BY k.seq DESC LIMIT :n")
    rows = await conn.execute(
        text(_CASES + order),
        {"t": tenant_id, "n": CLOSED_SHOWN if state == "closed" else OPEN_SHOWN},
    )
    return await _who_wrote(conn, [_case(row) for row in rows])


async def one_case(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> dict:
    row = (
        await conn.execute(text(_CASES + "WHERE k.id = :c"), {"t": tenant_id, "c": case_id})
    ).first()
    if row is None:
        raise cases.NotFound("There is no such case.")
    return (await _who_wrote(conn, [_case(row)]))[0]


async def _who_wrote(conn: AsyncConnection, listed: list[dict]) -> list[dict]:
    """A care case's notes can be from the caregiver or from the family
    (spec 010, section 3.8). Each says who wrote it, so a page has no id to
    look up."""
    ids = sorted({note["by"] for case in listed for note in case["notes"] if note.get("by")})
    if not ids:
        return listed
    rows = await conn.execute(
        text("SELECT id, name, role FROM people WHERE id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": ids},
    )
    people = {str(row.id): (row.name, row.role) for row in rows}
    for case in listed:
        case["notes"] = [
            {**note, "who": people.get(note["by"], (None, None))[0],
             "role": people.get(note["by"], (None, None))[1]} if note.get("by") else note
            for note in case["notes"]
        ]
    return listed


async def case_in_full(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> dict:
    """One case with its trail, who was asked about its shift and what each
    said, and (while someone can still be assigned) every caregiver with one
    line on whether they can be."""
    case = await one_case(conn, tenant_id, case_id)
    shift_id = UUID(case["shift"]["id"]) if case["shift"] else None
    person_id = UUID(case["person"]["id"]) if case["person"] else None
    # A shift's case tells the shift's story; a chat's case tells the person's.
    trail = await events.about(conn, tenant_id, shift_id=shift_id,
                               person_id=None if shift_id else person_id)
    asked: list[dict] = []
    caregivers: list[dict] = []
    if shift_id is not None:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.name, o.status, o.wave, o.round FROM offers o "
                "JOIN people p ON p.id = o.caregiver_id WHERE o.shift_id = :s "
                "ORDER BY o.round, o.wave, o.score DESC, p.name"
            ),
            {"s": shift_id},
        )
        asked = [{"id": str(r.id), "name": r.name, "said": SAID[r.status], "wave": r.wave,
                  "search": r.round} for r in rows]
    if "assign" in case["actions"]:
        caregivers = await shift_monitor.caregivers_for(
            conn, tenant_id, await shift_monitor.look_at_shift(conn, shift_id))
    # A chat's case is one person's story: naming them on every step is noise.
    names = await _with_names(conn, trail) if shift_id else [
        {**events.as_dict(event), "who": None} for event in trail]
    return {**case, "trail": names, "asked": asked, "caregivers": caregivers}


async def _with_names(conn: AsyncConnection, trail: list[events.Event]) -> list[dict]:
    """Each step as the API sends it, plus `who`: the person the step is about
    (the caregiver an offer went to, the person whose chat a message is in), or
    nothing for a step about the shift alone. Without it a trail reads
    "Caregiver said no" eight times and the owner cannot tell who."""
    def person_of(event: events.Event) -> str | None:
        found = event.data.get("caregiver_id") or event.data.get("person_id")
        return str(found) if found else None

    def chat_of(event: events.Event) -> str | None:
        found = event.data.get("conversation_id")
        return str(found) if found else None

    people = {person_of(e) for e in trail} - {None}
    chats = {chat_of(e) for e in trail} - {None}
    names: dict[str, str] = {}
    if people:
        rows = await conn.execute(
            text("SELECT id, name FROM people WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": sorted(people)},
        )
        names.update({str(r.id): r.name for r in rows})
    if chats:
        rows = await conn.execute(
            text("SELECT c.id, p.name FROM conversations c JOIN people p ON p.id = c.person_id "
                 "WHERE c.id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": sorted(chats)},
        )
        names.update({str(r.id): r.name for r in rows})
    return [
        {**events.as_dict(e), "who": names.get(person_of(e) or "") or names.get(chat_of(e) or "")}
        for e in trail
    ]


async def chat(conn: AsyncConnection, person_id: UUID) -> dict:
    """Whose chat this is and who holds it. The console can open the chat of
    any caregiver or family member, with or without a case."""
    person = (
        await conn.execute(
            text("SELECT id, name, role FROM people WHERE id = :p "
                 "AND role IN ('caregiver', 'family', 'enquirer', 'applicant')"),
            {"p": person_id},
        )
    ).first()
    if person is None:
        raise cases.NotFound("There is no such person.")
    held = await gateway.held(conn, person_id)
    case_id = await cases.open_chat_case(conn, person_id)
    return {
        "person": {"id": str(person.id), "name": person.name, "role": person.role},
        **_chat_state(held), "case_id": str(case_id) if case_id else None,
    }


# --- enquiries (spec 005, section 3.10) ----------------------------------------

_ENQUIRIES = """
    SELECT e.id, e.stage, e.details, e.price_told, e.price_hours, e.offered, e.callback_at,
           e.handed_over_because, e.outcome, e.opened_at, e.closed_at,
           p.id AS person_id, p.name AS person,
           EXISTS (SELECT 1 FROM conversations h
                   WHERE h.person_id = p.id AND h.human_control) AS held
    FROM enquiries e JOIN people p ON p.id = e.person_id
"""


async def list_enquiries(conn: AsyncConnection, state: str) -> list[dict]:
    """Open enquiries (newest first), or the last few closed ones."""
    order = ("WHERE e.stage = 'closed' ORDER BY e.closed_at DESC, e.seq DESC LIMIT :n"
             if state == "closed" else
             "WHERE e.stage <> 'closed' ORDER BY e.seq DESC LIMIT :n")
    rows = await conn.execute(
        text(_ENQUIRIES + order), {"n": CLOSED_SHOWN if state == "closed" else OPEN_SHOWN})
    return [_enquiry(row) for row in rows]


async def one_enquiry(conn: AsyncConnection, enquiry_id: UUID) -> dict:
    row = (await conn.execute(text(_ENQUIRIES + "WHERE e.id = :id"), {"id": enquiry_id})).first()
    if row is None:
        raise cases.NotFound("There is no such enquiry.")
    return _enquiry(row)


async def enquiry_in_full(conn: AsyncConnection, tenant_id: UUID, enquiry_id: UUID) -> dict:
    """One enquiry with its trail: every step about this family, oldest first."""
    enquiry = await one_enquiry(conn, enquiry_id)
    trail = await events.about(conn, tenant_id, person_id=UUID(enquiry["person"]["id"]))
    # It is one family's story: naming them on every step is noise.
    return {**enquiry, "trail": [{**events.as_dict(event), "who": None} for event in trail]}


async def desk_facts(conn: AsyncConnection, tenant_id: UUID) -> dict:
    """The agency's facts as the screen shows them: sentences, not numbers to
    format. They are invented in a sandbox, and the screen says so."""
    row = (
        await conn.execute(text("SELECT settings, timezone FROM tenants WHERE id = :t"),
                           {"t": tenant_id})
    ).one()
    facts = front_desk.facts_from(from_json(row.settings), row.timezone)

    def hour(of_day: int) -> str:
        return f"{of_day % 12 or 12} {'am' if of_day < 12 else 'pm'}"

    return {
        "rate_card": [enquiries.rate_line(hours, facts.rate_card[hours])
                      for hours in enquiries.HOURS if hours in facts.rate_card],
        "office_hours": f"{hour(facts.opens)} to {hour(facts.closes)}",
        "areas": list(facts.areas),
    }


def _enquiry(row: Any) -> dict:
    details = from_json(row.details)
    price = None
    if row.price_told is not None and row.price_hours is not None:
        price = {"hours": row.price_hours, "amount": row.price_told,
                 "line": enquiries.rate_line(row.price_hours, row.price_told)}
    return {
        "id": str(row.id),
        "person": {"id": str(row.person_id), "name": row.person},
        "stage": row.stage,
        "details": details,
        # The needed details not yet known, in the order they are asked for.
        "missing": [detail for detail in enquiries.NEEDED if detail not in details],
        "price": price,
        "offered": from_json(row.offered),
        "callback_at": row.callback_at.isoformat() if row.callback_at else None,
        "handed_over_because": row.handed_over_because,
        "outcome": row.outcome,
        "opened_at": row.opened_at.isoformat(),
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "chat": {"person_id": str(row.person_id), "name": row.person, **_chat_state(row.held)},
        "actions": owner.allowed_for_enquiry(row.stage),
    }


# --- applications (spec 008, section 3.11) ---------------------------------------

_APPLICATIONS = """
    SELECT a.id, a.seq, a.stage, a.asked, a.opened_at, a.finished_at, a.decided_at,
           a.marked_by, a.marked_at, a.mark_failed_at,
           p.id AS person_id, p.name AS person, p.language,
           EXISTS (SELECT 1 FROM conversations h
                   WHERE h.person_id = p.id AND h.human_control) AS held,
           (SELECT max(m.occurred_at) FROM messages m JOIN conversations c
              ON c.id = m.conversation_id
             WHERE c.person_id = p.id AND m.direction = 'in') AS last_wrote_at
    FROM applications a JOIN people p ON p.id = a.person_id
"""


async def list_applications(conn: AsyncConnection, tenant_id: UUID,
                            stage: str | None = None, *, model: bool = False) -> list[dict]:
    """Applications, newest first: all of them, or those in one stage. Never
    in any other order: no mark sorts or filters a list (rules 47 and 49).
    `model` says whether a model is there to mark answers."""
    rows = (
        await conn.execute(
            text(_APPLICATIONS + "WHERE CAST(:stage AS text) IS NULL OR a.stage = :stage "
                                 "ORDER BY a.seq DESC LIMIT :n"),
            {"stage": stage, "n": OPEN_SHOWN},
        )
    ).all()
    facts = await recruiter.facts_of(conn, tenant_id)
    return [_application(row, await applications.answers(conn, row.id), facts, model)
            for row in rows]


async def one_application(conn: AsyncConnection, tenant_id: UUID,
                          application_id: UUID, *, model: bool = False) -> dict:
    row = (
        await conn.execute(text(_APPLICATIONS + "WHERE a.id = :id"), {"id": application_id})
    ).first()
    if row is None:
        raise cases.NotFound("There is no such application.")
    return _application(row, await applications.answers(conn, row.id),
                        await recruiter.facts_of(conn, tenant_id), model)


async def application_in_full(conn: AsyncConnection, tenant_id: UUID,
                              application_id: UUID, *, model: bool = False) -> dict:
    """One application: each question as it is asked, its answer, the exact
    messages behind the answer, and every step about this person. Under each
    situation, the agency's checklist with a mark for each item (spec 009,
    section 3.10)."""
    listed = await one_application(conn, tenant_id, application_id, model=model)
    facts = await recruiter.facts_of(conn, tenant_id)
    answers = await applications.answers(conn, application_id)
    language = (
        await conn.execute(text("SELECT p.language FROM applications a JOIN people p "
                                "ON p.id = a.person_id WHERE a.id = :id"),
                           {"id": application_id})
    ).scalar_one()
    wanted = sorted({message for answer in answers.values() for message in answer.message_ids})
    messages = {
        row.id: {"id": row.id, "body": row.body, "at": row.occurred_at.isoformat()}
        for row in await conn.execute(
            text("SELECT id, body, occurred_at FROM messages WHERE id = ANY(:ids)"),
            {"ids": wanted})
    }
    times_asked = dict(
        (await conn.execute(
            text("SELECT data->>'question', count(*) FROM events "
                 "WHERE type = 'application.asked' AND subject_id = :id GROUP BY 1"),
            {"id": str(application_id)})).all()
    )
    skills = {skill.key: skill.english for skill in facts.skills}
    marked = {
        (row.question, row.item): row for row in await conn.execute(
            text("SELECT question, item, mark, quote, message_id, starts, ends "
                 "FROM application_marks WHERE application_id = :id"), {"id": application_id})
    }
    questions = []
    for question in applications.QUESTIONS:
        answer = answers.get(question)
        checklist = _checklist(question, facts, marked)
        questions.append({
            "question": question,
            "label": applications.QUESTION_WORDS[question],
            "asked": recruiter.reply((f"ask {question}",), facts, language),
            "times_asked": times_asked.get(question, 0),
            "state": _answer_state(question, answer, listed["asked"]),
            "said": applications.said(question, answer, skills) or None,
            "value": answer.value if answer else None,
            "messages": [messages[message] for message in (answer.message_ids if answer else ())
                         if message in messages],
            # A situation's items, each with its mark in words. A found one
            # has the applicant's own words and where they are in which of
            # the messages above. Empty for the five facts.
            "checklist": checklist,
            # "3 of 4 found", written here: a screen formats no count.
            "found": _found_of(checklist),
        })
    trail = await events.about(conn, tenant_id, person_id=UUID(listed["person"]["id"]))
    # It is one person's story: naming them on every step is noise.
    return {**listed, "questions": questions,
            "trail": [{**events.as_dict(event), "who": None} for event in trail]}


def _answer_state(question: str, answer: applications.Answer | None,
                  asked: str | None) -> str:
    """answered, not_answered (asked twice), asked (open now) or waiting."""
    if answer is not None:
        return "answered" if answer.answered else "not_answered"
    return "asked" if question == asked else "waiting"


def _checklist(question: str, facts: recruiter.Facts, marked: dict) -> list[dict]:
    if question not in applications.SITUATIONS:
        return []
    index = applications.SITUATIONS.index(question)
    items = facts.checklist[index] if index < len(facts.checklist) else ()
    listed = []
    for item in items:
        mark = marked.get((question, item.key))
        found = mark is not None and mark.mark == marks.FOUND
        listed.append({
            "item": item.key,
            "says": item.english,
            "mark": mark.mark if mark else None,
            "mark_label": marks.MARK_WORDS[mark.mark] if mark else None,
            "quote": {"text": mark.quote, "message_id": mark.message_id, "start": mark.starts,
                      "end": mark.ends} if found else None,
        })
    return listed


def _found_of(checklist: list[dict]) -> str | None:
    """One situation's marks as a sentence. Only ever inside one application,
    for one situation (rule 49): nothing adds these up or compares them."""
    given = [item["mark"] for item in checklist if item["mark"] is not None]
    if not given:
        return None
    if all(mark == marks.NO_ANSWER for mark in given):
        return marks.MARK_WORDS[marks.NO_ANSWER]
    return f"{given.count(marks.FOUND)} of {len(given)} found"


# Shown wherever keyword marks are (rule 52).
KEYWORD_CAUTION = ("Keyword matching looks for words. It cannot tell \"would\" from "
                   "\"would not\", so read each quote in its message.")


def _checked(row: Any) -> dict:
    """Whether an application has been held against the checklist, in words,
    and by what. Never how much was found: that is only inside the
    application (rule 49)."""
    state, label, by = "waiting", "Not checked yet", None
    if row.finished_at is None:
        state, label = "not_finished", "The interview is not finished"
    elif row.marked_by == marks.NOBODY:
        state, label = "nothing", "Neither situation was answered, so there was nothing to check"
    elif row.marked_by is not None:
        state, by = "checked", row.marked_by
        label = ("Checked by a model" if by == marks.MODEL else "Checked by keyword matching")
    elif row.mark_failed_at is not None:
        state, label = "failed", "The answers could not be checked. You can ask again."
    return {"state": state, "label": label, "by": by,
            "at": row.marked_at.isoformat() if row.marked_at else None,
            "caution": KEYWORD_CAUTION if by == marks.KEYWORDS else None}


def _application(row: Any, answers: dict[str, applications.Answer],
                 facts: recruiter.Facts, model: bool = False) -> dict:
    skills = {skill.key: skill.english for skill in facts.skills}
    return {
        "id": str(row.id),
        "person": {"id": str(row.person_id), "name": row.person},
        "stage": row.stage,
        "stage_label": applications.STAGE_WORDS[row.stage],
        # The question that is open now, if the interview is still going.
        "asked": row.asked,
        # The five facts as one line each. A screen shows `said` as it is.
        "facts": [
            {"question": question, "label": applications.QUESTION_WORDS[question],
             "state": _answer_state(question, answers.get(question), row.asked),
             "said": applications.said(question, answers.get(question), skills) or None,
             "value": answers[question].value if question in answers else None}
            for question in applications.FACTS
        ],
        # How many of the seven questions have an answer in their own words.
        "answered": sum(answer.answered for answer in answers.values()),
        "of": len(applications.QUESTIONS),
        "opened_at": row.opened_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "decided_at": row.decided_at.isoformat() if row.decided_at else None,
        "last_wrote_at": row.last_wrote_at.isoformat() if row.last_wrote_at else None,
        "chat": {"person_id": str(row.person_id), "name": row.person, **_chat_state(row.held)},
        "checked": _checked(row),
        "actions": owner.allowed_for_application(
            row.stage, finished=row.finished_at is not None, marked_by=row.marked_by,
            model=model),
    }


# --- reports after a visit (spec 010, section 3.12) --------------------------------

REPORTS_SHOWN = 100

_REPORTS = """
    SELECT r.id, r.state, r.asked, r.asked_twice, r.booking, r.opened_at, r.closes_at,
           r.ended_at, r.case_id,
           s.id AS shift_id, s.status AS shift_status, s.starts_at, s.ends_at,
           c.name AS client, COALESCE(c.prefs->>'area', c.pincode, '') AS area,
           p.id AS caregiver_id, p.name AS caregiver, p.language,
           (SELECT count(*) FROM shift_report_answers a
            WHERE a.report_id = r.id AND a.answer <> 'not_answered') AS answered
    FROM shift_reports r
    JOIN shifts s ON s.id = r.shift_id
    JOIN clients c ON c.id = s.client_id
    JOIN people p ON p.id = r.caregiver_id
"""


def _report(row: Any) -> dict:
    return {
        "id": str(row.id),
        "state": row.state,
        "asking": row.asked,
        "answered": row.answered,
        "opened_at": row.opened_at.isoformat(),
        "closes_at": row.closes_at.isoformat(),
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
        "shift": {"id": str(row.shift_id), "client": row.client, "area": row.area,
                  "starts_at": row.starts_at.isoformat(), "ends_at": row.ends_at.isoformat(),
                  "status": row.shift_status, "booking": row.booking},
        "caregiver": {"id": str(row.caregiver_id), "name": row.caregiver},
        "case_id": str(row.case_id) if row.case_id else None,
    }


async def list_reports(conn: AsyncConnection) -> list[dict]:
    """The latest reports, newest first."""
    rows = await conn.execute(text(_REPORTS + "ORDER BY r.seq DESC LIMIT :n"),
                              {"n": REPORTS_SHOWN})
    return [_report(row) for row in rows]


async def report_in_full(conn: AsyncConnection, tenant_id: UUID, report_id: UUID) -> dict:
    """One report: each question as its caregiver was asked it, what was
    answered or "not answered", how many times it was asked, their words where
    they used their own, the case if there is one, and the report's steps."""
    row = (await conn.execute(text(_REPORTS + "WHERE r.id = :r"), {"r": report_id})).first()
    if row is None:
        raise cases.NotFound("There is no such report.")
    facts = await coordinator.facts_of(conn, tenant_id)
    answers = {
        a.question: a for a in await conn.execute(
            text("SELECT question, answer, message_ids FROM shift_report_answers "
                 "WHERE report_id = :r"), {"r": report_id})
    }
    said_ids = sorted({i for a in answers.values() for i in a.message_ids})
    bodies = {
        m.id: m.body for m in await conn.execute(
            text("SELECT id, body FROM messages WHERE id = ANY(:ids)"), {"ids": said_ids})
    } if said_ids else {}
    trail = [
        events.Event(e.id, e.type, e.subject_type, e.subject_id, e.reason, from_json(e.data),
                     e.occurred_at)
        for e in await conn.execute(
            text("SELECT id, type, subject_type, subject_id, reason, data, occurred_at "
                 "FROM events WHERE subject_type = 'report' AND subject_id = :r ORDER BY id"),
            {"r": str(report_id)})
    ]
    asked = [e.data.get("question") for e in trail if e.type == "report.asked"]
    questions = []
    for key in reports.QUESTIONS:
        answer = answers.get(key)
        questions.append({
            "key": key,
            "question": coordinator.question(facts, key, row.language, row.client),
            "answer": answer.answer if answer else None,
            "asked": asked.count(key),
            "said": [bodies[i] for i in answer.message_ids if i in bodies] if answer else [],
        })
    return {
        **_report(row),
        "questions": questions,
        "case": await one_case(conn, tenant_id, row.case_id) if row.case_id else None,
        "note": await _note(conn, row.shift_id, row.booking),
        "trail": [events.as_dict(event) for event in trail],
    }


async def _note(conn: AsyncConnection, shift_id: UUID, booking: int) -> dict | None:
    """The note to the family about one booking (spec 011, section 3.9): sent,
    held or not sent, when, why in the timeline's own sentence, whether "told
    us" was in it and whether a model worded it. None until it is decided or
    held: a report still open has no note yet."""
    row = (
        await conn.execute(
            text(
                """
                SELECT n.id, n.state, n.waiting_for, n.why, n.told_us, n.decided_at,
                       n.family_id, p.name AS family, m.body, COALESCE(m.worded, false) AS worded
                FROM visit_notes n
                LEFT JOIN people p ON p.id = n.family_id
                LEFT JOIN messages m ON m.id = n.message_id
                WHERE n.shift_id = :s AND n.booking = :b
                """
            ),
            {"s": shift_id, "b": booking},
        )
    ).first()
    if row is None:
        return None
    why = {"held": care_notes.HELD.get(row.waiting_for),
           "not_sent": care_notes.NOT_SENT.get(row.why, row.why)}.get(row.state)
    return {
        "id": str(row.id),
        "state": row.state,
        "waiting_for": row.waiting_for if row.state == "held" else None,
        "why": why,
        "told_us": row.told_us,
        "worded": row.worded,
        "at": row.decided_at.isoformat() if row.decided_at else None,
        "family": {"id": str(row.family_id), "name": row.family} if row.family_id else None,
        "said": row.body,
    }


# --- the weekly question (spec 011, section 3.9) ------------------------------------

WEEKLY_SHOWN = 100

_WEEKLY = """
    SELECT w.id, w.week, w.state, w.why, w.asked_twice, w.due_at, w.asked_at, w.closes_at,
           w.ended_at, w.answer_message_ids, w.case_id,
           c.id AS client_id, c.name AS client,
           p.id AS family_id, p.name AS family, p.language
    FROM weekly_questions w
    JOIN clients c ON c.id = w.client_id
    LEFT JOIN people p ON p.id = w.family_id
"""


async def _weekly(conn: AsyncConnection, rows: list, facts: care_weekly.Facts) -> list[dict]:
    ids = sorted({i for row in rows for i in (row.answer_message_ids or ())})
    bodies = {
        m.id: m.body for m in await conn.execute(
            text("SELECT id, body FROM messages WHERE id = ANY(:ids)"), {"ids": ids})
    } if ids else {}

    def when(at: Any) -> str | None:
        return at.isoformat() if at else None

    return [{
        "id": str(row.id),
        "week": row.week,
        "state": row.state,
        # How it stands, in words a screen shows as they are.
        "how": (care_weekly.NOT_ASKED.get(row.why, row.why) if row.state == "not_asked"
                else care_weekly.HOW[row.state]),
        "asked_twice": row.asked_twice,
        "due_at": when(row.due_at),
        "asked_at": when(row.asked_at),
        "closes_at": when(row.closes_at),
        "ended_at": when(row.ended_at) if row.state != "open" else None,
        "client": {"id": str(row.client_id), "name": row.client},
        "family": {"id": str(row.family_id), "name": row.family} if row.family_id else None,
        # The question as this family was asked it; None for a week not asked.
        "question": (care_weekly.question(facts, row.language, row.client)
                     if row.asked_at and row.family_id else None),
        "said": [bodies[i] for i in (row.answer_message_ids or ()) if i in bodies],
        "case_id": str(row.case_id) if row.case_id else None,
    } for row in rows]


async def list_weekly(conn: AsyncConnection, tenant_id: UUID) -> list[dict]:
    """The latest weekly questions, asked or not, newest first."""
    facts = care_weekly.facts_from(await tenants.settings(conn, tenant_id))
    rows = (await conn.execute(text(_WEEKLY + "ORDER BY w.seq DESC LIMIT :n"),
                               {"n": WEEKLY_SHOWN})).all()
    return await _weekly(conn, rows, facts)


async def weekly_in_full(conn: AsyncConnection, tenant_id: UUID, question_id: UUID) -> dict:
    """One week's question: the client, the family, when it was asked, how it
    ended, what the family wrote, the case if there is one, and its steps."""
    facts = care_weekly.facts_from(await tenants.settings(conn, tenant_id))
    row = (await conn.execute(text(_WEEKLY + "WHERE w.id = :q"), {"q": question_id})).first()
    if row is None:
        raise cases.NotFound("There is no such weekly question.")
    (shown,) = await _weekly(conn, [row], facts)
    trail = [
        events.Event(e.id, e.type, e.subject_type, e.subject_id, e.reason, from_json(e.data),
                     e.occurred_at)
        for e in await conn.execute(
            text("SELECT id, type, subject_type, subject_id, reason, data, occurred_at "
                 "FROM events WHERE subject_type = 'weekly' AND subject_id = :q ORDER BY id"),
            {"q": str(question_id)})
    ]
    return {
        **shown,
        "case": await one_case(conn, tenant_id, row.case_id) if row.case_id else None,
        "trail": [events.as_dict(event) for event in trail],
    }


async def actions_used(conn: AsyncConnection) -> int:
    return (
        await conn.execute(text("SELECT count(*) FROM events WHERE type = ANY(:types)"),
                           {"types": list(owner.ACTIONS)})
    ).scalar_one()


async def messages_used(conn: AsyncConnection) -> int:
    return (
        await conn.execute(text("SELECT count(*) FROM messages WHERE by_owner"))
    ).scalar_one()


def _chat_state(held: bool) -> dict[str, bool]:
    # Exactly one of the two is possible: the agent and the owner never both
    # talk to one person.
    return {"held": held, "can_take_over": not held, "can_write": held}


def _case(row: Any) -> dict:
    notes = from_json(row.notes)
    if row.kind in ("condition", "care"):
        # What raised it. A care case's later notes are in `notes`, each whole.
        words = notes[0]["messages"] if notes else []
    else:
        words = next((n["messages"] for n in reversed(notes) if n["messages"]), [])
    return {
        "id": str(row.id),
        "kind": row.kind,
        "status": row.status,
        "reason": row.reason,
        "outcome": row.outcome,
        "opened_at": row.opened_at.isoformat(),
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "shift": None if row.shift_id is None else {
            "id": str(row.shift_id), "client": row.client, "area": row.area,
            "starts_at": row.starts_at.isoformat(), "ends_at": row.ends_at.isoformat(),
            "status": row.shift_status, "ended": row.ended, "caregiver": row.caregiver,
        },
        "person": None if row.person_id is None else {
            "id": str(row.person_id), "name": row.person, "role": row.role,
        },
        "words": words,
        "notes": notes,
        # For a care case: when its client's family is sent the one line if
        # the case is still open, and when they were told (spec 010, 3.9).
        "family_line": None if row.kind != "care" else {
            "due_at": row.family_line_due_at.isoformat() if row.family_line_due_at else None,
            "told_at": row.family_told_at.isoformat() if row.family_told_at else None,
        },
        "chat": None if row.person_id is None else {
            "person_id": str(row.person_id), "name": row.person, **_chat_state(row.held),
        },
        "actions": owner.allowed(
            row.kind, is_open=row.status == "open", shift_status=row.shift_status,
            ended=bool(row.ended), held=row.held,
        ),
    }
