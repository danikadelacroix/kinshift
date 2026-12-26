"""The report after a shift, as rows (spec 010, sections 3.2 and 3.7).

A report is three fixed questions asked of the caregiver who completed one
booking of one shift. This module only reads and writes it. What to do with an
answer is decided in `coordinator.next_move`, which has no database in it.

A report is only ever touched while its caregiver is locked (`locks.py`), and
its case only while the shift is locked too. The database keeps the rest: one
report for a booking, one open report for a caregiver, one answer for a
question.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events

# In the order they are asked.
QUESTIONS = ("usual", "tasks", "more")
# What an answer can be saved as. The words themselves stay in the messages.
YES, NO, WRITTEN, NOT_ANSWERED = "yes", "no", "written", "not_answered"


@dataclass(frozen=True)
class Report:
    """A report as the deciding function sees it."""

    id: UUID | None = None
    shift_id: UUID | None = None
    booking: int = 0
    caregiver_id: UUID | None = None
    state: str = "open"
    asked: str | None = "usual"
    asked_twice: bool = False
    answers: Mapping[str, str] = field(default_factory=dict)
    case_id: UUID | None = None
    # Its care case is still waiting for the owner.
    case_open: bool = False
    client: str = ""

    def following(self, after: str) -> str | None:
        """The next question with no answer, after the one just settled."""
        later = QUESTIONS[QUESTIONS.index(after) + 1:]
        return next((question for question in later if question not in self.answers), None)


_REPORT = """
    SELECT r.id, r.shift_id, r.booking, r.caregiver_id, r.state, r.asked, r.asked_twice,
           r.case_id, COALESCE(k.status = 'open', false) AS case_open, c.name AS client,
           COALESCE((SELECT jsonb_object_agg(a.question, a.answer)
                     FROM shift_report_answers a WHERE a.report_id = r.id), '{}') AS answers
    FROM shift_reports r
    JOIN shifts s ON s.id = r.shift_id
    JOIN clients c ON c.id = s.client_id
    LEFT JOIN cases k ON k.id = r.case_id
"""


def _report(row: Any) -> Report:
    from kinshift.db import from_json

    return Report(row.id, row.shift_id, row.booking, row.caregiver_id, row.state, row.asked,
                  row.asked_twice, dict(from_json(row.answers)), row.case_id, row.case_open,
                  row.client)


async def of_caregiver(conn: AsyncConnection, person_id: UUID) -> Report | None:
    """The report this caregiver's next message belongs to: their open one, or
    failing that the latest one whose care case still waits for the owner
    (section 3.3, rule 3). None: nothing of theirs is the coordinator's."""
    row = (
        await conn.execute(
            text(
                _REPORT + """
                WHERE r.caregiver_id = :p
                  AND (r.state = 'open' OR (r.state = 'problem' AND k.status = 'open'))
                ORDER BY (r.state = 'open') DESC, r.seq DESC LIMIT 1
                """
            ),
            {"p": person_id},
        )
    ).first()
    return _report(row) if row else None


async def by_id(conn: AsyncConnection, report_id: UUID) -> Report | None:
    row = (await conn.execute(text(_REPORT + " WHERE r.id = :r"), {"r": report_id})).first()
    return _report(row) if row else None


async def open_new(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID, booking: int,
                   caregiver_id: UUID, open_seconds: float) -> UUID | None:
    """A report for this booking, with its first question open. None if the
    booking already has one: the database keeps one report for a booking."""
    return (
        await conn.execute(
            text(
                """
                INSERT INTO shift_reports (tenant_id, shift_id, booking, caregiver_id, asked,
                                           opened_at, said_at, closes_at)
                VALUES (:t, :s, :b, :p, :asked, tenant_now(:t), tenant_now(:t),
                        tenant_now(:t) + make_interval(secs => :open))
                ON CONFLICT (shift_id, booking) DO NOTHING
                RETURNING id
                """
            ),
            {"t": tenant_id, "s": shift_id, "b": booking, "p": caregiver_id,
             "asked": QUESTIONS[0], "open": open_seconds},
        )
    ).scalar_one_or_none()


async def save_answer(conn: AsyncConnection, tenant_id: UUID, report_id: UUID, question: str,
                      answer: str, message_ids: Sequence[int] = ()) -> bool:
    """Save one answer. False if the question already has one: a saved answer
    is never changed (rule 58), and the unique index is what keeps that."""
    saved = await conn.execute(
        text(
            """
            INSERT INTO shift_report_answers (tenant_id, report_id, question, answer,
                                              message_ids, saved_at)
            VALUES (:t, :r, :q, :a, :ids, tenant_now(:t))
            ON CONFLICT (report_id, question) DO NOTHING
            RETURNING id
            """
        ),
        {"t": tenant_id, "r": report_id, "q": question, "a": answer,
         "ids": [] if answer == NOT_ANSWERED else list(message_ids)},
    )
    return saved.first() is not None


async def asking(conn: AsyncConnection, tenant_id: UUID, report_id: UUID, question: str,
                 twice: bool) -> None:
    """This question is now the open one, asked once or twice."""
    await conn.execute(
        text("UPDATE shift_reports SET asked = :q, asked_twice = :twice, "
             "said_at = tenant_now(:t) WHERE id = :r"),
        {"t": tenant_id, "r": report_id, "q": question, "twice": twice},
    )


async def end(conn: AsyncConnection, tenant_id: UUID, report_id: UUID, state: str,
              case_id: UUID | None = None) -> None:
    """The report is over: finished, or a problem with its case."""
    await conn.execute(
        text("UPDATE shift_reports SET state = :state, asked = NULL, asked_twice = false, "
             "ended_at = tenant_now(:t), said_at = tenant_now(:t), "
             "case_id = COALESCE(:case, case_id) WHERE id = :r"),
        {"t": tenant_id, "r": report_id, "state": state, "case": case_id},
    )


async def step(conn: AsyncConnection, tenant_id: UUID, report: Report, type: str, reason: str,
               **data: Any) -> None:
    """One step of a report on the timeline."""
    await events.record(
        conn, tenant_id, type, subject_type="report", subject_id=str(report.id), reason=reason,
        data={"report_id": str(report.id), "shift_id": str(report.shift_id),
              "caregiver_id": str(report.caregiver_id), **data},
    )


async def finish_unanswered(conn: AsyncConnection, tenant_id: UUID, report: Report,
                            reason: str) -> None:
    """Close an open report as it stands: every question without an answer is
    saved as "not answered". Nothing is sent and no case is opened for silence
    (section 3.2). The caller holds the caregiver's lock."""
    missing = [question for question in QUESTIONS if question not in report.answers]
    for question in missing:
        await save_answer(conn, tenant_id, report.id, question, NOT_ANSWERED)
    await end(conn, tenant_id, report.id, "finished")
    await step(conn, tenant_id, report, "report.finished", reason, not_answered=missing)
