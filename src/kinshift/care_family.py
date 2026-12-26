"""A client's family: the one line they are sent, and what they are answered
when they write (spec 010, sections 3.9 and 3.10).

The coordinator tells a family nothing about what happened on a visit and
never comments on anyone's health (rule 60). It has two things to say that
are its own: who is booked and whether they have arrived, read from the
shifts table; and that the coordinator, a person, will call. Everything else
is handed to the owner with the family's words.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    care_weekly,
    cases,
    coordinator,
    events,
    front_desk,
    gateway,
    jobs,
    router,
)
from kinshift.care_reading import FamilyRead
from kinshift.care_weekly import Weekly
from kinshift.locks import lock_person
from kinshift.templates import render

# Everything the coordinator can say to a family (rule I26).
SENTENCES = ("care_family_line", "care_family_told", "care_who_booked", "care_who_now",
             "care_who_arranging", "care_arrived", "care_not_arrived", "care_family_other",
             "coordinator_will_reply", "desk_emergency",
             # Spec 011: the note after a visit, and the two replies to a weekly answer.
             "care_note", "care_note_usual", "care_note_booked", "care_note_booked_usual",
             "care_weekly_noted", "care_weekly_words")

# Not said twice within a minute to a family that writes several times: each
# says only "a person will be in touch". A lookup is answered every time.
ONCE_A_MINUTE = {"coordinator_will_reply", "care_family_told", "care_family_other"}

# A family is told about visits from now until this far ahead, like a
# caregiver's own shifts (`router.OWN_SHIFT_HORIZON_HOURS`).
VISIT_HORIZON_HOURS = 36

# --- the family's line (section 3.9) --------------------------------------------


async def set_line(conn: AsyncConnection, tenant_id: UUID, case_id: UUID,
                   wait_seconds: float) -> None:
    """Start the wait for the family's line, once for a case. The timer carries
    the case's id (two steps are tied by an id, never by a time). The caller
    holds the shift's lock."""
    started = (
        await conn.execute(
            text(
                """
                UPDATE cases SET family_line_due_at = tenant_now(:t) + make_interval(secs => :w)
                WHERE id = :c AND family_line_due_at IS NULL AND family_told_at IS NULL
                RETURNING id
                """
            ),
            {"t": tenant_id, "c": case_id, "w": wait_seconds},
        )
    ).first()
    if started is not None:
        await jobs.enqueue(conn, tenant_id, "care_family_line", {"case_id": str(case_id)},
                           delay_seconds=wait_seconds)


def _until_six(now: datetime, zone: ZoneInfo) -> float:
    """Seconds from now until the next 6:00 in the agency's own time."""
    from kinshift.shift_monitor import QUIET_UNTIL_HOUR

    local = now.astimezone(zone)
    six = local.replace(hour=QUIET_UNTIL_HOUR, minute=0, second=0, microsecond=0)
    if six <= local:
        six += timedelta(days=1)
    return (six - local).total_seconds()


async def line_due(conn: AsyncConnection, tenant_id: UUID, case_id: UUID, *,
                   moved: bool = False) -> None:
    """The owner's time is up. If the case is still open, its client's family
    gets the one line; in every other case the timeline says why they did not.

    "Once" is decided here, under the shift's and the case's locks, by the
    case's own column. The send job checks again, as for every "say it once"."""
    from kinshift import shift_monitor

    found = (
        await conn.execute(
            text("SELECT k.shift_id, c.family_id FROM cases k JOIN shifts s ON s.id = k.shift_id "
                 "JOIN clients c ON c.id = s.client_id WHERE k.id = :c AND k.kind = 'care'"),
            {"c": case_id},
        )
    ).first()
    if found is None:
        return
    # The one lock order: the person, then the shift, then the case.
    if found.family_id is not None:
        await lock_person(conn, found.family_id)
    shift = await shift_monitor.lock_shift(conn, found.shift_id)
    case = (
        await conn.execute(
            text("SELECT status, outcome, family_told_at FROM cases WHERE id = :c FOR UPDATE"),
            {"c": case_id},
        )
    ).one()

    async def step(type: str, reason: str, **more: Any) -> None:
        await events.record(
            conn, tenant_id, type, subject_type="case", subject_id=str(case_id), reason=reason,
            data={"case_id": str(case_id), "shift_id": str(found.shift_id),
                  "family_id": str(shift.family_id) if shift.family_id else None, **more},
        )

    if case.status != "open":
        await step("care.family_not_told",
                   f"The family was not told: the case was closed first ({case.outcome})")
        return
    if case.family_told_at is not None:
        return  # they wrote in about this visit themselves, and were told then
    if shift.family_id is None:
        await step("care.family_not_told",
                   "The family was not told: the client has no family contact on file")
        return
    if shift.family_id != found.family_id:
        raise RuntimeError("The client's family contact changed while the line was due.")
    if await gateway.held(conn, shift.family_id):
        # Not now and not later: the owner is talking to them.
        await step("care.family_not_told",
                   "The family was not told: the owner holds their chat")
        return
    hour = shift.now.astimezone(shift.zone).hour
    quiet = hour >= shift_monitor.QUIET_FROM_HOUR or hour < shift_monitor.QUIET_UNTIL_HOUR
    if quiet and not moved:
        wait = _until_six(shift.now, shift.zone)
        await conn.execute(
            text("UPDATE cases SET family_line_due_at = tenant_now(:t) + make_interval(secs => :w) "
                 "WHERE id = :c"),
            {"t": tenant_id, "c": case_id, "w": wait},
        )
        await jobs.enqueue(conn, tenant_id, "care_family_line",
                           {"case_id": str(case_id), "moved": True}, delay_seconds=wait)
        await step("care.line_moved", "Quiet hours: the family's line waits until six")
        return
    language = (
        await conn.execute(text("SELECT language FROM people WHERE id = :p"),
                           {"p": shift.family_id})
    ).scalar_one()
    sent = await gateway.notify(
        conn, tenant_id, shift.family_id,
        render("care_family_line", language, client=shift.client_name,
               when=router.when(shift.starts_at, shift.zone)),
        reason="Telling the family that the coordinator will call", not_if_just_said=True,
    )
    await conn.execute(text("UPDATE cases SET family_told_at = tenant_now(:t) WHERE id = :c"),
                       {"t": tenant_id, "c": case_id})
    # The message is named by its id, so rule I25 can see whose chat it went to.
    await step("care.family_told",
               "The case was still open when the owner's time ran out, so the family was "
               "told that the coordinator will call", message_id=sent)


# --- a client's family writes (section 3.10) -------------------------------------

_WHO = re.compile(
    r"\bwho\b|\bwhen\b|what time|which (nurse|attendant|caregiver)|\bkaun\b|\bkon\b|\bkab\b"
    r"|kitne baje|kis time|कौन|कब|कितने बजे"
)
_ARRIVED = re.compile(
    r"arrived|reached|has (she|he|the caregiver|anyone) come|is (she|he) (here|there)"
    r"|pahunch|pahuch|pohoch|aa gay[aei]|aa gai|aayi kya|aaya kya|aa chuk"
    r"|पहुँच|पहुंच|आ गई|आ गए|आ गया|आई क्या|आया क्या"
)
_CHANGE = re.compile(
    r"cancel|reschedul|\bchange|postpone|different (time|day|nurse|caregiver)|replace"
    r"|badal|mat bhej|na bhej|nahi chahiye|chhutti|chutti|band kar"
    r"|रद्द|बदल|मत भेज|नहीं चाहिए|छुट्टी|बंद कर"
)
_MONEY = re.compile(
    r"money|payment|\bpay\b|\bpaid\b|\bbill|invoice|\bfees?\b|charge|\brate|refund|discount"
    r"|paise|paisa|rupay|rupee|₹|\brs\b|bhugtan|पैसे|पैसा|बिल|फ़ीस|फीस|रुपय|भुगतान"
)
_MEDICAL = re.compile(
    r"medicine|tablet|\bdose|doctor|hospital|prescription|\bbp\b|sugar|insulin|injection"
    r"|treatment|\bdiet|physio|\bdawa|\bdava|\bgoli\b|daktar|ilaaj|\bilaj|parhez"
    r"|दवा|डॉक्टर|अस्पताल|इलाज|गोली|परहेज़|इंजेक्शन"
)


@dataclass(frozen=True)
class Visit:
    """One visit of a family's own client, as the shifts table has it."""

    shift_id: UUID
    status: str
    starts_at: datetime
    caregiver_id: UUID | None = None
    caregiver: str | None = None
    checked_in_at: datetime | None = None


@dataclass(frozen=True)
class FamilyMove:
    """One move. `kind` is one of: emergency, problem, lookup, hand_over, and
    since spec 011: fine, words, ask_again, not_answered, acknowledged."""

    kind: str
    say: str
    reason: str
    # What becomes of an open weekly question: fine, words, problem or
    # not_answered. None leaves it as it is.
    weekly: str | None = None


def for_a_reader(bodies: Sequence[str]) -> bool:
    """Whether a model may be given these messages (spec 011, section 3.6):
    not what a list caught, and not a thank-you. Those are decided by code
    alone, so there is nothing for a model to add and nothing it may undo."""
    return not (front_desk.sounds_like_emergency(bodies)
                or coordinator.sounds_like_problem(bodies)
                or coordinator.sounds_like_complaint(bodies)
                or care_weekly.is_acknowledgement(bodies))


# What a model's reading of "about" hands to a person, in the owner's words.
_READ_AS = {"change": "Asked to change a visit, as a model read it",
            "money": "Asked about money, as a model read it",
            "medical": "Asked a medical question, as a model read it"}


def family_move(bodies: Sequence[str], *, clients: int, visit: Visit | None,
                weekly: Weekly | None = None, read: FamilyRead | None = None) -> FamilyMove:
    """What to do with a client's family's messages. The first rule that
    applies wins. `clients` is how many clients they are the contact for,
    `visit` their client's next visit that has not ended, and `weekly` their
    open weekly question, if they have one. `read` is a model's reading of
    the same messages, when one was asked: it is held beside code's own, and
    where the two disagree the one that sends more to a person wins."""
    said = " ".join(bodies).lower()
    about = read.about if read is not None else None
    # Wording on a list settles an open weekly question as a problem, whatever
    # was said last: the owner has their words, so nothing more is asked.
    settles = "problem" if weekly is not None else None
    # 2. Emergency wording.
    if front_desk.sounds_like_emergency(bodies):
        return FamilyMove("emergency", "desk_emergency",
                          "Emergency wording from a client's family", settles)
    # 3. A problem or a complaint: their words go to the owner, and they are
    #    told at once that a person will call.
    if coordinator.sounds_like_problem(bodies):
        return FamilyMove("problem", "care_family_told", "A client's family reported a problem",
                          settles)
    if coordinator.sounds_like_complaint(bodies):
        return FamilyMove("problem", "care_family_told", "A client's family complained",
                          settles)

    def roster(with_someone: str, checked_in: str) -> FamilyMove:
        if clients != 1:
            return FamilyMove("hand_over", "coordinator_will_reply",
                              "Asked about a visit, and is the contact for "
                              f"{clients} clients")
        if visit is None:
            return FamilyMove("hand_over", "coordinator_will_reply",
                              "Asked about a visit, and none is on the roster for the next "
                              f"{VISIT_HORIZON_HOURS} hours")
        if visit.caregiver is None:
            return FamilyMove("lookup", "care_who_arranging",
                              "Asked about a visit that has no caregiver yet")
        if visit.status == "checked_in":
            return FamilyMove("lookup", checked_in, "Answered from the roster")
        return FamilyMove("lookup", with_someone, "Answered from the roster")

    # A person's business, by code's own lists: a change, money, medicine.
    persons = next((reason for words, reason in (
        (_CHANGE, "Asked to change a visit"), (_MONEY, "Asked about money"),
        (_MEDICAL, "Asked a medical question")) if words.search(said)), None)
    if about is None:
        # No model's reading: code's own rules, as before there was one.
        # 4. Who is coming, or when.
        if _WHO.search(said):
            return roster("care_who_booked", "care_who_now")
        # 5. Whether she has arrived.
        if _ARRIVED.search(said):
            return roster("care_not_arrived", "care_arrived")
        # 6. A change to a visit, money, a medical question: a person answers.
        if persons is not None:
            return FamilyMove("hand_over", "coordinator_will_reply", persons)
    else:
        # A model read them too (spec 011, section 3.6). What it calls a
        # complaint is one, as rule 3: no list has to know the words.
        if about == "complaint":
            return FamilyMove("problem", "care_family_told",
                              "A client's family complained, as a model read it", settles)
        # An answer from the roster needs both: the model says that is what
        # they ask, and code finds nothing in it that is a person's business.
        # Either one alone hands over.
        if about in ("who_or_when", "arrived"):
            if persons is not None:
                return FamilyMove("hand_over", "coordinator_will_reply", persons)
            return (roster("care_who_booked", "care_who_now") if about == "who_or_when"
                    else roster("care_not_arrived", "care_arrived"))
        if about in _READ_AS:
            return FamilyMove("hand_over", "coordinator_will_reply", _READ_AS[about])
        # "Other" from the model. If code's lists found a roster question or
        # a person's business in it, a person answers.
        if persons is not None:
            return FamilyMove("hand_over", "coordinator_will_reply", persons)
        if _WHO.search(said) or _ARRIVED.search(said):
            return FamilyMove("hand_over", "coordinator_will_reply",
                              "Asked about a visit, and a model read something else in it")
    # 7. The weekly question is the last thing we said to them (spec 011,
    #    section 3.4): this is its answer. Read by counting, as a report is.
    if weekly is not None and weekly.last:
        reply = care_weekly.read_reply(" ".join(bodies))
        theirs = read.weekly if read is not None else None
        if theirs == "words":
            # Where the two disagree about a fine, a person reads it.
            reply = care_weekly.WORDS
        elif theirs == "fine":
            # A model's fine is kept only if code allows it (rule 70).
            reply = (care_weekly.FINE if coordinator.allows_plain(" ".join(bodies))
                     else care_weekly.WORDS)
        if reply == care_weekly.FINE:
            return FamilyMove("fine", "care_weekly_noted",
                              "Answered the weekly question: fine", "fine")
        if reply == care_weekly.NOTHING:
            if weekly.asked_twice:
                # Never a third asking (rule 68). Nothing is sent.
                return FamilyMove("not_answered", "",
                                  "The second reply to the weekly question was not an answer "
                                  "either: saved as not answered", "not_answered")
            return FamilyMove("ask_again", "", "The reply to the weekly question was not "
                                               "an answer: asked once more")
        return FamilyMove("words", "care_weekly_words",
                          "Answered the weekly question in their own words", "words")
    # 8. Only a thank-you: kept, and nothing is sent. The one rule by which a
    #    family's words reach no person, so code alone decides it (rule 69).
    if care_weekly.is_acknowledgement(bodies):
        return FamilyMove("acknowledged", "",
                          "Only a thank-you: kept, nothing sent and no case opened")
    # 9. Anything else.
    return FamilyMove("hand_over", "care_family_other",
                      "A client's family wrote something the coordinator does not answer")


def clock_time(at: datetime, zone: ZoneInfo) -> str:
    """A time of day as people say it, for example "8:05 am"."""
    local = at.astimezone(zone)
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"


@dataclass(frozen=True)
class FamilySeen:
    clients: int
    client: str | None = None
    visit: Visit | None = None
    # Their client's latest visit that has started: what a problem is about.
    latest: UUID | None = None
    zone: ZoneInfo = ZoneInfo("Asia/Kolkata")


async def is_a_clients(conn: AsyncConnection, person_id: UUID) -> bool:
    """Whether this person is the family contact of a client. A family that is
    not (yet) one is answered as before."""
    return bool((
        await conn.execute(text("SELECT EXISTS (SELECT 1 FROM clients WHERE family_id = :p)"),
                           {"p": person_id})
    ).scalar_one())


async def look(conn: AsyncConnection, tenant_id: UUID, person_id: UUID) -> FamilySeen:
    """What the shifts table says for this family, read with no lock. A lookup
    changes nothing, so nothing here needs one."""
    zone = ZoneInfo(
        (await conn.execute(text("SELECT timezone FROM tenants WHERE id = :t"),
                            {"t": tenant_id})).scalar_one())
    own = (
        await conn.execute(text("SELECT id, name FROM clients WHERE family_id = :p ORDER BY id"),
                           {"p": person_id})
    ).all()
    if len(own) != 1:
        return FamilySeen(len(own), zone=zone)
    client = own[0]
    row = (
        await conn.execute(
            text(
                """
                SELECT s.id, s.status, s.starts_at, s.caregiver_id, s.checked_in_at, p.name
                FROM shifts s LEFT JOIN people p ON p.id = s.caregiver_id
                WHERE s.client_id = :c
                  AND s.status IN ('scheduled', 'confirmed', 'checked_in', 'open', 'searching',
                                   'escalated')
                  AND s.ends_at > tenant_now(:t)
                  AND s.starts_at <= tenant_now(:t) + make_interval(hours => :horizon)
                ORDER BY s.starts_at, s.id LIMIT 1
                """
            ),
            {"c": client.id, "t": tenant_id, "horizon": VISIT_HORIZON_HOURS},
        )
    ).first()
    booked = row is not None and row.status in ("scheduled", "confirmed", "checked_in")
    visit = row and Visit(row.id, row.status, row.starts_at,
                          row.caregiver_id if booked else None, row.name if booked else None,
                          row.checked_in_at)
    latest = (
        await conn.execute(
            text("SELECT id FROM shifts WHERE client_id = :c AND starts_at <= tenant_now(:t) "
                 "AND status IN ('checked_in', 'completed') ORDER BY starts_at DESC, id LIMIT 1"),
            {"c": client.id, "t": tenant_id},
        )
    ).scalar_one_or_none()
    return FamilySeen(1, client.name, visit or None, latest, zone)


async def handle_family(conn: AsyncConnection, tenant_id: UUID, conversation_id: UUID,
                        person_id: UUID, message_ids: list[int], bodies: list[str],
                        read: FamilyRead | None = None) -> FamilyMove | None:
    """Act on a client's family's new messages. `read` is a model's reading of
    them, made before any lock, when one was asked. Returns the move, or None
    if the owner holds the chat."""
    from kinshift import shift_monitor

    await lock_person(conn, person_id)
    if await gateway.held(conn, person_id):
        await shift_monitor.hold_messages(conn, tenant_id, person_id, conversation_id)
        return None
    await conn.execute(
        text("UPDATE messages SET status = 'processed' WHERE id IN :ids")
        .bindparams(bindparam("ids", expanding=True)),
        {"ids": message_ids},
    )
    await events.record(
        conn, tenant_id, "conversation.read", subject_type="conversation",
        subject_id=str(conversation_id),
        reason="Waited for follow-up messages, then read them together",
        data={"message_ids": message_ids, "count": len(message_ids),
              # With a model asked: what it filled in, never anyone's words.
              **({"about": read.about, "weekly": read.weekly} if read is not None else {})},
    )
    # The roster as it is now, not as it was when the job started. The same
    # goes for their weekly question: under their lock nothing else settles it.
    seen = await look(conn, tenant_id, person_id)
    weekly = await care_weekly.open_for(conn, person_id,
                                        newest=max(message_ids, default=None))
    move = family_move(bodies, clients=seen.clients, visit=seen.visit, weekly=weekly,
                       read=read)
    # An answer from the roster is read under the visit's lock (the one order:
    # the person, then the shift), so "she is booked" can never land on the
    # timeline after her cancellation. Rule I27 depends on it. Locking changes
    # no row. If the next visit is a different one once the lock is held (the
    # first has just ended), that one is locked and read instead.
    for _ in range(3):
        if move.kind != "lookup" or seen.visit is None:
            break
        locked = seen.visit.shift_id
        await shift_monitor.lock_shift(conn, locked)
        seen = await look(conn, tenant_id, person_id)
        move = family_move(bodies, clients=seen.clients, visit=seen.visit, weekly=weekly,
                           read=read)
        if seen.visit is not None and seen.visit.shift_id == locked:
            break
    else:
        move = FamilyMove("hand_over", "coordinator_will_reply",
                          "Asked about a visit while the roster was changing")
    language = await coordinator._language(conn, person_id, bodies)

    async def say(sentence: str, reason: str, **values: str) -> int | None:
        return await gateway.queue_reply(
            conn, tenant_id, conversation_id, render(sentence, language, **values),
            reason=reason, not_if_just_said=sentence in ONCE_A_MINUTE)

    async def hand_over(reason: str) -> UUID:
        await events.record(
            conn, tenant_id, "owner.notified", subject_type="conversation",
            subject_id=str(conversation_id), reason=reason,
            data={"person_id": str(person_id), "messages": bodies,
                  "message_ids": message_ids})
        return await cases.note_chat(conn, tenant_id, person_id, reason, bodies)

    async def settle(case_id: UUID | None = None) -> None:
        """Save what became of their weekly question, once."""
        if weekly is not None and weekly.id is not None and move.weekly is not None:
            await care_weekly.settle(conn, tenant_id, weekly.id, move.weekly,
                                     reason=move.reason, message_ids=message_ids,
                                     case_id=case_id)

    if move.kind == "lookup":
        visit = seen.visit
        assert visit is not None
        values = {"when": router.when(visit.starts_at, seen.zone)}
        if visit.caregiver is not None:
            values["caregiver"] = visit.caregiver
            values["client"] = seen.client or ""
        if visit.checked_in_at is not None:
            values["time"] = clock_time(visit.checked_in_at, seen.zone)
        used = {name: value for name, value in values.items()
                if "{" + name + "}" in render_raw(move.say, language)}
        sent = await say(move.say, "Answering from the roster", **used)
        # The one step a lookup leaves (check 250), and what rule I27 reads.
        await events.record(
            conn, tenant_id, "care.answered_family", subject_type="shift",
            subject_id=str(visit.shift_id), reason=move.reason,
            data={"family_id": str(person_id), "shift_id": str(visit.shift_id),
                  "caregiver_id": str(visit.caregiver_id) if visit.caregiver_id else None,
                  "sentence": move.say, "message_id": sent, "message_ids": message_ids})
    elif move.kind in ("problem", "emergency"):
        if seen.latest is None:
            # No visit of their client's to hang it on: a person still gets it.
            case_id = await hand_over(move.reason)
        else:
            await shift_monitor.lock_shift(conn, seen.latest)
            case_id = await cases.note_care(conn, tenant_id, seen.latest, person_id,
                                            move.reason, bodies, message_ids=message_ids)
            # They have been told now, so the case's timer has nothing to send.
            await conn.execute(
                text("UPDATE cases SET family_told_at = COALESCE(family_told_at, tenant_now(:t)) "
                     "WHERE id = :c"),
                {"t": tenant_id, "c": case_id})
        await settle(case_id)
        await say(move.say, "Telling the family that a person will call")
    elif move.kind == "fine":
        await settle()
        await say(move.say, "Thanking the family for their weekly answer")
    elif move.kind == "words":
        # Their own words, whole, to a person (rule 69).
        await settle(await hand_over(move.reason))
        await say(move.say, "Telling the family that the coordinator will read this")
    elif move.kind == "ask_again":
        assert weekly is not None and weekly.id is not None
        await care_weekly.ask_again(conn, tenant_id, conversation_id, person_id, weekly.id,
                                    language, message_ids)
    elif move.kind == "not_answered":
        await settle()
    elif move.kind == "acknowledged":
        # The one step a thank-you leaves. The message itself is kept.
        await events.record(
            conn, tenant_id, "care.acknowledged", subject_type="conversation",
            subject_id=str(conversation_id), reason=move.reason,
            data={"family_id": str(person_id), "message_ids": message_ids})
    else:
        await hand_over(move.reason)
        await say(move.say, "Handed to the owner")
    return move


def render_raw(sentence: str, language: str) -> str:
    """A fixed sentence with its blanks still in it."""
    from kinshift.templates import TEMPLATES

    versions = TEMPLATES[sentence]
    return versions.get(language, versions["hinglish"])
