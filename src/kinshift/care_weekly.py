"""The weekly question to a client's family (spec 011, sections 3.3 and 3.4).

Once a week a family is asked, in one fixed sentence, how the care has been.
"Fine" is saved. Anything else reaches the owner in the family's own words.

    set up                     one timer for each client that has a family
    the timer comes due        ask_move: the first reason not to ask wins
    -> asked, once             a row, the message that asked, a closing time
    the family writes          care_family.family_move, which this feeds
    -> settled                 fine, their own words, a problem, or not answered

Two things here only count and match, as the report's reading does: whether a
reply is a plain "fine", and whether a message is only a thank-you. The second
is the one place where a family's words reach no person, so code alone decides
it and every word must be on one list (rule 69).

Nothing acts on a weekly answer but the case it opens (rule 74).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import coordinator, events, gateway, jobs, tenants
from kinshift.db import from_json
from kinshift.locks import lock_person

# --- the agency's facts (section 3.1) -----------------------------------------

WEEKLY_DAYS = 7
WEEKLY_HOUR = 11
WEEKLY_OPEN_SECONDS = 48 * 3600

DEMO_FACTS: dict[str, Any] = {
    "care_weekly_question": {
        "english": "How has {client}'s care been this week? Reply Fine, or write here what "
                   "we should know.",
        "hinglish": "Is hafte {client} ki dekhbhaal kaisi rahi? Theek likh dijiye, ya jo "
                    "hamein pata hona chahiye woh yahin likh dijiye.",
        "hindi": "इस हफ़्ते {client} की देखभाल कैसी रही? ठीक लिख दीजिए, या जो हमें पता होना "
                 "चाहिए वह यहीं लिख दीजिए।",
        "again": {
            "english": "One word is enough: Fine. Or write what we should know.",
            "hinglish": "Ek shabd kaafi hai: Theek. Ya jo hamein pata hona chahiye woh "
                        "likh dijiye.",
            "hindi": "एक शब्द काफ़ी है: ठीक। या जो हमें पता होना चाहिए वह लिख दीजिए।"},
    },
}

# Why a question was not asked, as the timeline says it.
# How a week's question stands, in words a screen can show as they are.
HOW = {
    "open": "Asked, and not answered yet",
    "fine": "Answered: fine",
    "words": "Answered in their own words, to the owner",
    "problem": "A problem or a complaint, to the owner",
    "not_answered": "Not answered",
}
NOT_ASKED = {
    "no_visit": "Not asked this week: no completed visit for this client in the week",
    "care_case": "Not asked this week: a care case for this client is open",
    "chat_held": "Not asked this week: the owner holds their chat",
    "two_clients": "Not asked this week: the family is the contact for two clients or more",
    "no_family": "Not asked this week: the client has no family contact on file",
    "quiet_hours": "Not asked this week: it is quiet hours",
}


@dataclass(frozen=True)
class Facts:
    on: bool
    question: Mapping[str, Any]
    days: int
    hour: int
    open_seconds: float
    # The last week it is asked in; None for an agency that goes on. Only a
    # simulated agency sets it, so that its run comes to an end.
    last: int | None = None


def facts_from(settings: Mapping[str, Any]) -> Facts:
    return Facts(
        on=bool(settings.get("care_weekly")),
        question=settings.get("care_weekly_question") or DEMO_FACTS["care_weekly_question"],
        days=int(settings.get("care_weekly_days") or WEEKLY_DAYS),
        hour=int(settings.get("care_weekly_hour") or WEEKLY_HOUR),
        open_seconds=float(settings.get("care_weekly_open_seconds") or WEEKLY_OPEN_SECONDS),
        last=settings.get("care_weekly_last"),
    )


def question(facts: Facts, language: str, client: str, *, again: bool = False) -> str:
    """The sentence that asks: its first form, or the short second one."""
    forms = facts.question
    if again:
        forms = forms.get("again") or forms
    return (forms.get(language) or forms["hinglish"]).format(client=client)


# --- reading a reply by counting (section 3.4, rule 7) -------------------------

FINE, NOTHING, WORDS = "fine", "nothing", "words"

# A plain fine is one of these words, no "no word", no "but word", and five
# words or fewer, exactly as a plain yes is in a report. A sentence from a
# test set is never added here (CLAUDE.md).
_FINE = frozenset({
    "fine", "good", "great", "okay", "ok", "well", "nice", "excellent", "satisfied", "happy",
    "theek", "thik", "thek", "badhiya", "badiya", "accha", "acha", "achha", "achchha",
    "acchi", "achhi", "sahi", "mast",
    "ठीक", "बढ़िया", "अच्छा", "अच्छी", "सही",
})


def read_reply(said: str) -> str:
    """What a reply to the weekly question is, by counting and matching alone:
    a plain fine, nothing in it, or the family's own words."""
    words = coordinator.words_of(said)
    fine = any(word in _FINE for word in words)
    no = any(word in coordinator._NO for word in words)
    but = any(word in coordinator._BUT for word in words)
    if fine and not no and not but and len(words) <= coordinator.PLAIN_WORDS:
        return FINE
    # A bare "no" to "how has the care been" is not nothing: a person reads it.
    if not fine and not no and len(words) <= coordinator.NOTHING_WORDS:
        return NOTHING
    return WORDS


# --- a thank-you (section 3.4, rule 8) ------------------------------------------

ACK_WORDS = 4
# Every word of the message must be one of these. The list is short on
# purpose: this is the only rule by which a family's words reach nobody.
_ACK = frozenset({
    "thanks", "thank", "you", "thankyou", "thanku", "thnx", "thx", "ty", "so", "much", "very",
    "ok", "okay", "okk", "k", "theek", "thik", "hai", "h", "ji", "bahut", "shukriya",
    "dhanyavaad", "dhanyavad", "dhanyawad", "dhanyawaad", "noted",
    "धन्यवाद", "शुक्रिया", "ठीक", "है", "जी", "बहुत", "ओके", "थैंक", "यू", "थैंक्स",
})
# Folded hands and a thumbs-up, with the marks a phone adds to them.
_SIGNS = ("\U0001F64F", "\U0001F44D")
_SIGN_MARKS = ("\ufe0f", "\u200d", "\U0001F3FB", "\U0001F3FC", "\U0001F3FD", "\U0001F3FE",
               "\U0001F3FF")


def is_acknowledgement(bodies: Sequence[str]) -> bool:
    """Whether these messages are only a thank-you: four words or fewer, no
    question mark, and every word on the list. A sign alone counts."""
    said = " ".join(bodies)
    if "?" in said or "\uff1f" in said:
        return False
    signs = sum(said.count(sign) for sign in _SIGNS)
    for mark in _SIGNS + _SIGN_MARKS:
        said = said.replace(mark, " ")
    words = coordinator.words_of(said)
    if not words and not signs:
        return False
    return len(words) <= ACK_WORDS and all(word in _ACK for word in words)


# --- whether to ask (section 3.3) -----------------------------------------------


@dataclass(frozen=True)
class AskSeen:
    """What the timer found under the family's lock."""

    # A visit of this client's was completed in the week.
    completed_visit: bool = False
    # A care case for this client is open.
    open_case: bool = False
    chat_held: bool = False
    # The client has a family contact, who is the contact for this many clients.
    family: bool = False
    clients: int = 0
    quiet: bool = False


def ask_move(seen: AskSeen) -> tuple[str | None, str]:
    """Whether to ask this week: why not, in a word, or None, and the sentence
    for the timeline. The first rule that applies wins."""
    if not seen.completed_visit:
        why = "no_visit"
    elif seen.open_case:
        why = "care_case"
    elif seen.chat_held:
        why = "chat_held"
    elif not seen.family:
        why = "no_family"
    elif seen.clients != 1:
        why = "two_clients"
    elif seen.quiet:
        why = "quiet_hours"
    else:
        return None, "Asked the family how the care has been this week"
    return why, NOT_ASKED[why]


# --- the timers ------------------------------------------------------------------


def first_due(now: datetime, zone: ZoneInfo, facts: Facts) -> datetime:
    """When the first question is due: the agency's weekly hour, one period of
    days after the day it was set up."""
    local = now.astimezone(zone)
    return (local + timedelta(days=facts.days)).replace(
        hour=facts.hour, minute=0, second=0, microsecond=0)


async def _clock(conn: AsyncConnection, tenant_id: UUID) -> tuple[datetime, ZoneInfo]:
    row = (
        await conn.execute(
            text("SELECT tenant_now(:t) AS now, timezone FROM tenants WHERE id = :t"),
            {"t": tenant_id},
        )
    ).one()
    return row.now, ZoneInfo(row.timezone)


async def _timer(conn: AsyncConnection, tenant_id: UUID, client_id: UUID, week: int,
                 due: datetime, now: datetime) -> None:
    await jobs.enqueue(
        conn, tenant_id, "weekly_question",
        {"client_id": str(client_id), "week": week, "due_at": due.isoformat()},
        delay_seconds=max((due - now).total_seconds(), 0.0),
    )


async def start(conn: AsyncConnection, tenant_id: UUID) -> int:
    """Set the first weekly timer for every client that has a family. Called
    once, when an agency is set up. With the weekly question off it does
    nothing. Returns how many timers were made.

    The timers are made in the order of the families' phones: jobs due at the
    same moment run in the order they were made, so the order must be one a
    seed fixes (CLAUDE.md, "a query that makes jobs for many rows")."""
    facts = facts_from(await tenants.settings(conn, tenant_id))
    if not facts.on:
        return 0
    now, zone = await _clock(conn, tenant_id)
    due = first_due(now, zone, facts)
    clients = (
        await conn.execute(
            text("SELECT c.id FROM clients c JOIN people p ON p.id = c.family_id "
                 "ORDER BY p.phone NULLS LAST, c.name, c.id"))
    ).all()
    for client in clients:
        await _timer(conn, tenant_id, client.id, 1, due, now)
    return len(clients)


async def due(conn: AsyncConnection, tenant_id: UUID, client_id: UUID, week: int,
              due_at: str) -> None:
    """One client's weekly timer has come. Next week's is set whatever happens
    now, and a week is dealt with once however often its timer runs."""
    facts = facts_from(await tenants.settings(conn, tenant_id))
    if not facts.on:
        return
    client = (
        await conn.execute(text("SELECT id, name, family_id FROM clients WHERE id = :c"),
                           {"c": client_id})
    ).first()
    if client is None:
        return
    if client.family_id is not None:
        await lock_person(conn, client.family_id)
    now, zone = await _clock(conn, tenant_id)
    when = datetime.fromisoformat(due_at)
    made = (
        await conn.execute(
            text(
                """
                INSERT INTO weekly_questions (tenant_id, client_id, family_id, week, state, why,
                                              due_at, ended_at)
                VALUES (:t, :c, :f, :week, 'not_asked', 'pending', :due, tenant_now(:t))
                ON CONFLICT (client_id, week) DO NOTHING
                RETURNING id
                """
            ),
            {"t": tenant_id, "c": client_id, "f": client.family_id, "week": week, "due": when},
        )
    ).scalar_one_or_none()
    if made is None:
        return  # this week's timer has run already
    if facts.last is None or week < facts.last:
        await _timer(conn, tenant_id, client_id, week + 1, when + timedelta(days=facts.days),
                     now)
    await _decide(conn, tenant_id, facts, made, client, week, now, zone, lookback_days=facts.days)


async def _decide(conn: AsyncConnection, tenant_id: UUID, facts: Facts, question_id: UUID,
                  client: Any, week: int, now: datetime, zone: ZoneInfo, *,
                  lookback_days: int) -> str | None:
    """Ask, or record why not. The caller holds the family's lock and has made
    the week's row. Returns why it was not asked, or None."""
    from kinshift import shift_monitor

    family = client.family_id
    # A family answers one question at a time: last week's, if it is still
    # open, is closed as it would be at its closing time.
    if family is not None:
        older = (
            await conn.execute(
                text("SELECT id FROM weekly_questions WHERE family_id = :f AND state = 'open' "
                     "FOR UPDATE"),
                {"f": family},
            )
        ).scalar_one_or_none()
        if older is not None:
            await settle(conn, tenant_id, older, "not_answered",
                         reason="Not answered before the next week's question came due")
    # A care case opens under its visit's lock. With this client's visits of
    # the week locked (after the person, the one order), "no care case is
    # open" is still true when the question is saved: a report that raises a
    # problem at this moment waits, and opens its case after the asking.
    await conn.execute(
        text("SELECT id FROM shifts WHERE client_id = :c "
             "AND status IN ('checked_in', 'completed') "
             "AND ends_at > tenant_now(:t) - make_interval(days => :days) "
             "ORDER BY id FOR UPDATE"),
        {"c": client.id, "t": tenant_id, "days": lookback_days})
    found = (
        await conn.execute(
            text(
                """
                SELECT
                  EXISTS (SELECT 1 FROM shifts s WHERE s.client_id = :c
                          AND s.status = 'completed'
                          AND COALESCE(s.checked_out_at, s.ends_at)
                              > tenant_now(:t) - make_interval(days => :days))
                    AS completed_visit,
                  EXISTS (SELECT 1 FROM cases k JOIN shifts s ON s.id = k.shift_id
                          WHERE k.kind = 'care' AND k.status = 'open' AND s.client_id = :c)
                    AS open_case,
                  (SELECT count(*) FROM clients WHERE family_id = :f) AS clients
                """
            ),
            {"c": client.id, "t": tenant_id, "days": lookback_days, "f": family},
        )
    ).one()
    hour = now.astimezone(zone).hour
    seen = AskSeen(
        completed_visit=found.completed_visit, open_case=found.open_case,
        chat_held=family is not None and await gateway.held(conn, family),
        family=family is not None, clients=found.clients,
        quiet=hour >= shift_monitor.QUIET_FROM_HOUR or hour < shift_monitor.QUIET_UNTIL_HOUR,
    )
    why, reason = ask_move(seen)
    data = {"question_id": str(question_id), "client_id": str(client.id),
            "family_id": str(family) if family else None, "week": week}
    if why is not None:
        await conn.execute(
            text("UPDATE weekly_questions SET why = :why WHERE id = :q"),
            {"why": why, "q": question_id})
        await events.record(conn, tenant_id, "care.weekly_not_asked", subject_type="weekly",
                            subject_id=str(question_id), reason=reason, data={**data, "why": why})
        return why
    assert family is not None
    language = (
        await conn.execute(text("SELECT language FROM people WHERE id = :p"), {"p": family})
    ).scalar_one()
    sent = await gateway.notify(conn, tenant_id, family,
                                question(facts, language, client.name),
                                reason="Asking the family how the care has been this week")
    await conn.execute(
        text(
            """
            UPDATE weekly_questions
            SET state = 'open', why = NULL, ended_at = NULL, asked_at = tenant_now(:t),
                message_id = :m, closes_at = tenant_now(:t) + make_interval(secs => :open)
            WHERE id = :q
            """
        ),
        {"t": tenant_id, "m": sent, "open": facts.open_seconds, "q": question_id},
    )
    await events.record(conn, tenant_id, "care.weekly_asked", subject_type="weekly",
                        subject_id=str(question_id), reason=reason,
                        data={**data, "message_id": sent, "time": 1})
    # The timer carries the question's id, and does nothing if it was answered.
    await jobs.enqueue(conn, tenant_id, "weekly_close", {"question_id": str(question_id)},
                       delay_seconds=facts.open_seconds)
    from kinshift import sim_reports

    await sim_reports.on_weekly(conn, tenant_id, question_id, family, again=False)
    return None


# --- the sandbox's demo: one family's timer, brought forward ------------------------


class CannotAsk(Exception):
    """Why nobody was asked, in a sentence for the visitor."""


NOBODY_YET = ("No family can be asked yet. The weekly question goes to a family whose client "
              "has had a visit end this week, with no care case open.")
AT_NIGHT = "It is night in this sandbox. A family is not written to between 9 pm and 6 am."


async def ask_now(conn: AsyncConnection, tenant_id: UUID) -> UUID:
    """Ask one family now, by bringing its client's next weekly timer forward.
    Returns the question's id, or raises `CannotAsk`.

    It skips no rule. The family is the first, by phone, that every rule of
    `ask_move` would let be asked and that has not been asked within the
    week; `due` then decides again under the locks, as it does for a timer.
    The row is the week's own, next week's timer is set from the week's own
    time, and the timer brought forward finds its week dealt with."""
    from kinshift import shift_monitor

    facts = facts_from(await tenants.settings(conn, tenant_id))
    if not facts.on:
        raise CannotAsk("The weekly question is off for this agency.")
    now, zone = await _clock(conn, tenant_id)
    hour = now.astimezone(zone).hour
    if hour >= shift_monitor.QUIET_FROM_HOUR or hour < shift_monitor.QUIET_UNTIL_HOUR:
        raise CannotAsk(AT_NIGHT)
    candidates = (
        await conn.execute(
            text(
                """
                SELECT c.id, c.family_id FROM clients c JOIN people p ON p.id = c.family_id
                WHERE (SELECT count(*) FROM clients o WHERE o.family_id = c.family_id) = 1
                  AND EXISTS (SELECT 1 FROM shifts s WHERE s.client_id = c.id
                              AND s.status = 'completed'
                              AND COALESCE(s.checked_out_at, s.ends_at)
                                  > tenant_now(:t) - make_interval(days => :days))
                  AND NOT EXISTS (SELECT 1 FROM cases k JOIN shifts s ON s.id = k.shift_id
                                  WHERE k.kind = 'care' AND k.status = 'open'
                                    AND s.client_id = c.id)
                  AND NOT EXISTS (SELECT 1 FROM weekly_questions w
                                  WHERE w.family_id = c.family_id
                                    AND (w.state = 'open' OR w.asked_at
                                         > tenant_now(:t) - make_interval(days => :days)))
                ORDER BY p.phone NULLS LAST, c.name, c.id
                """
            ),
            {"t": tenant_id, "days": facts.days},
        )
    ).all()
    for client in candidates:
        if await gateway.held(conn, client.family_id):
            continue
        timer = (
            await conn.execute(
                text("SELECT payload FROM jobs WHERE tenant_id = :t AND kind = 'weekly_question' "
                     "AND status = 'queued' AND payload ->> 'client_id' = :c "
                     "ORDER BY CAST(payload ->> 'week' AS int) LIMIT 1"),
                {"t": tenant_id, "c": str(client.id)},
            )
        ).scalar_one_or_none()
        if timer is None:
            continue
        payload = from_json(timer)
        await due(conn, tenant_id, client.id, payload["week"], payload["due_at"])
        row = (
            await conn.execute(
                text("SELECT id, state, why FROM weekly_questions "
                     "WHERE client_id = :c AND week = :week"),
                {"c": client.id, "week": payload["week"]},
            )
        ).one()
        if row.state != "open":
            # It changed between the look and the locks. The caller's
            # transaction is given up, so the week is not used up by a demo.
            raise CannotAsk(NOT_ASKED.get(row.why, NOBODY_YET) + ".")
        return row.id
    raise CannotAsk(NOBODY_YET)


async def close(conn: AsyncConnection, tenant_id: UUID, question_id: UUID) -> None:
    """A question's closing time has come. If nobody answered it is closed as
    "not answered"; nothing is sent and no case is opened for silence."""
    row = (
        await conn.execute(text("SELECT family_id, state FROM weekly_questions WHERE id = :q"),
                           {"q": question_id})
    ).first()
    if row is None or row.state != "open":
        return
    if row.family_id is not None:
        await lock_person(conn, row.family_id)
    await settle(conn, tenant_id, question_id, "not_answered",
                 reason="Not answered by its closing time: nothing is sent and no case "
                        "is opened")


# --- an open question, under the family's lock -------------------------------------


@dataclass(frozen=True)
class Weekly:
    """A family's open weekly question, as their move sees it."""

    # It is the last thing the product said in their chat, and what is being
    # read was written after it. Both by message id, never by a time.
    last: bool = False
    asked_twice: bool = False
    id: UUID | None = None


async def open_for(conn: AsyncConnection, person_id: UUID,
                   newest: int | None = None) -> Weekly | None:
    """This family's open weekly question, if there is one. The caller holds
    the family's lock, so nothing else can settle it meanwhile.

    `newest` is the id of the newest message being read. Words written before
    the question was asked do not answer it, even if it was asked before they
    were read (the question's timer can come due in the pause for follow-ups)."""
    row = (
        await conn.execute(
            text("SELECT id, asked_twice, message_id FROM weekly_questions "
                 "WHERE family_id = :p AND state = 'open' FOR UPDATE"),
            {"p": person_id},
        )
    ).first()
    if row is None:
        return None
    latest = (
        await conn.execute(
            text("SELECT max(m.id) FROM messages m JOIN conversations c "
                 "ON c.id = m.conversation_id WHERE c.person_id = :p "
                 "AND m.direction = 'out' AND m.status NOT IN ('cancelled', 'failed')"),
            {"p": person_id},
        )
    ).scalar_one()
    last = row.message_id is not None and latest == row.message_id
    if newest is not None and row.message_id is not None and newest < row.message_id:
        last = False
    return Weekly(last=last, asked_twice=row.asked_twice, id=row.id)


async def settle(conn: AsyncConnection, tenant_id: UUID, question_id: UUID, state: str, *,
                 reason: str, message_ids: Sequence[int] = (),
                 case_id: UUID | None = None) -> bool:
    """Settle an open question, once. False if it was settled already: a saved
    weekly answer is never changed (rule 68)."""
    row = (
        await conn.execute(
            text(
                """
                UPDATE weekly_questions
                SET state = :state, ended_at = tenant_now(:t), answer_message_ids = :ids,
                    case_id = :case
                WHERE id = :q AND state = 'open'
                RETURNING client_id, family_id, week
                """
            ),
            {"t": tenant_id, "q": question_id, "state": state, "ids": list(message_ids),
             "case": case_id},
        )
    ).first()
    if row is None:
        return False
    await events.record(
        conn, tenant_id,
        "care.weekly_closed" if state == "not_answered" else "care.weekly_answered",
        subject_type="weekly", subject_id=str(question_id), reason=reason,
        data={"question_id": str(question_id), "client_id": str(row.client_id),
              "family_id": str(row.family_id) if row.family_id else None, "week": row.week,
              "answer": state, "message_ids": list(message_ids),
              "case_id": str(case_id) if case_id else None},
    )
    return True


async def ask_again(conn: AsyncConnection, tenant_id: UUID, conversation_id: UUID,
                    person_id: UUID, question_id: UUID, language: str,
                    message_ids: Sequence[int]) -> None:
    """Ask the question a second time, in its short form (rule 44: never a
    third). The caller holds the family's lock."""
    facts = facts_from(await tenants.settings(conn, tenant_id))
    row = (
        await conn.execute(
            text("SELECT q.client_id, q.week, c.name FROM weekly_questions q "
                 "JOIN clients c ON c.id = q.client_id WHERE q.id = :q"),
            {"q": question_id},
        )
    ).one()
    reason = "Asked the weekly question a second time: the reply was not an answer"
    sent = await gateway.queue_reply(
        conn, tenant_id, conversation_id, question(facts, language, row.name, again=True),
        reason="Asking the weekly question once more")
    await conn.execute(
        text("UPDATE weekly_questions SET asked_twice = true, message_id = :m WHERE id = :q"),
        {"m": sent, "q": question_id})
    await events.record(
        conn, tenant_id, "care.weekly_asked", subject_type="weekly",
        subject_id=str(question_id), reason=reason,
        data={"question_id": str(question_id), "client_id": str(row.client_id),
              "family_id": str(person_id), "week": row.week, "message_id": sent, "time": 2,
              "message_ids": list(message_ids)})
    from kinshift import sim_reports

    await sim_reports.on_weekly(conn, tenant_id, question_id, person_id, again=True)
