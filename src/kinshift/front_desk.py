"""The front desk: a family that is not yet a client writes in (spec 005).

Three parts, kept apart on purpose:

1. `next_move` decides. It is plain code with no database and no model in it:
   the enquiry as it stands and the checked form go in, one move comes out.
   Every rule about prices, hand-overs and callback times lives there, so it
   can be tested as a table of cases.
2. `look` and `read` are the slow half of a turn. A short read of what the
   enquiry holds, then (with no transaction open) the reader is asked.
3. `handle_turn` saves. It locks the person, looks at the enquiry again,
   decides from what it sees now, and writes the enquiry, the timeline steps
   and the reply in one transaction.

Emergency wording is caught by code here, before any reader is asked (rule 22).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    cases,
    enquiries,
    events,
    gateway,
    router,
    seed,
    shift_monitor,
    sim_families,
    spend,
)
from kinshift.db import from_json
from kinshift.enquiries import HOURS, NEEDED, Enquiry, rate_line, rupees
from kinshift.interpreter import NOTHING, EnquiryForm, interpret_enquiry
from kinshift.llm import DeskReader, KeywordDeskReader, at_its_limit
from kinshift.locks import lock_person
from kinshift.templates import render
from kinshift.worker import Apply

# The demo agency's facts (section 3.5). Invented, like everything in a sandbox.
DEMO_FACTS: dict[str, Any] = {
    "rate_card": {"day": 900, "night": 1000, "full": 1700},  # rupees a day
    "office_hours": [9, 19],
    "areas_served": [area for area, _ in seed.AREAS],
}

# How much notice a callback needs, in seconds on the agency's own clock.
CALLBACK_LEAD_SECONDS = 30 * 60
# A sandbox's clock runs fast, so there the notice is this long in real seconds
# (stretched by the clock's scale when the sandbox is made), or a visitor's
# chosen time would have passed while they were typing.
SANDBOX_LEAD_REAL_SECONDS = 180
SLOT = timedelta(minutes=30)
# How far ahead to look for a free callback time before giving up.
LOOK_AHEAD = timedelta(days=7)

# What a detail is called in a reason on the timeline.
WORDS = {"hours": "hours", "area": "area", "start": "start date",
         "who": "person who needs care", "preference": "caregiver preference"}

# What reads a message when the paid reader is over its limit (section 3.3).
KEYWORDS = KeywordDeskReader()


@dataclass(frozen=True)
class Facts:
    """What the agency has told us about itself. A price or a time the front
    desk says is always worked out from these, never from a model (rule 21)."""

    rate_card: Mapping[str, int]
    opens: int   # office hours, as hours of the day in the agency's time zone
    closes: int
    areas: tuple[str, ...]
    zone: ZoneInfo
    lead_seconds: float = CALLBACK_LEAD_SECONDS


def facts_from(settings: Mapping[str, Any], timezone: str) -> Facts:
    opens, closes = settings.get("office_hours") or (0, 0)
    return Facts(
        rate_card={hours: int(amount) for hours, amount in
                   (settings.get("rate_card") or {}).items() if hours in HOURS},
        opens=int(opens), closes=int(closes),
        areas=tuple(settings.get("areas_served") or ()),
        zone=ZoneInfo(timezone),
        lead_seconds=float(settings.get("callback_lead_seconds", CALLBACK_LEAD_SECONDS)),
    )


def free_times(facts: Facts, now: datetime, taken: frozenset[datetime] = frozenset(),
               count: int = 2) -> tuple[datetime, ...]:
    """The first half-hour slots that are inside office hours, far enough ahead
    and not already booked. Fewer than `count` if the week ahead has no more."""
    earliest = (now + timedelta(seconds=facts.lead_seconds)).astimezone(facts.zone)
    slot = earliest.replace(minute=0, second=0, microsecond=0)
    while slot < earliest:
        slot += SLOT
    found: list[datetime] = []
    last = slot + LOOK_AHEAD
    while slot < last and len(found) < count:
        # The office shuts at `closes`, so the last call starts half an hour before.
        if facts.opens <= slot.hour < facts.closes and slot not in taken:
            found.append(slot)
        slot += SLOT
    return tuple(found)


# --- emergency wording (rule 22) ----------------------------------------------

# Matched on the person's own words before any reader is asked. It errs on the
# side of a person: "Papa gir gaye the, ab attendant chahiye" is handed over
# too. That is the intended price of never missing a real one.
_EMERGENCY = re.compile(
    r"not breathing|can'?t breathe|cannot breathe|can ?not breathe|trouble breathing"
    r"|difficulty breathing|breathless|unconscious|unresponsive|not responding|passed out"
    r"|fainted|collapsed|chest pain|heart attack|stroke\b|seizure|fits\b|choking|bleeding"
    r"|\bblood\b|has fallen|fell down|had a fall|\bfallen\b|ambulance|emergency|\bdying\b"
    r"|saans nahi|sans nahi|saans ruk|sans ruk|saans phool|saans lene mein|behosh|hosh nahi"
    r"|seene mein dard|sine mein dard|chhati mein dard|chati mein dard|dil ka daura|\bdaura\b"
    r"|gir gay[aeiy]|gir gai|gir pad[aei]|gir gye|\bkhoon\b|\bkhun\b|bahut serious"
    r"|साँस नहीं|सांस नहीं|साँस रुक|सांस रुक|बेहोश|होश नहीं|सीने में दर्द|छाती में दर्द"
    r"|दिल का दौरा|दौरा|गिर गए|गिर गई|गिर गये|गिर गयी|गिर गया|गिर पड़|खून|एम्बुलेंस|एंबुलेंस"
    r"|इमरजेंसी|आपात"
)


def sounds_like_emergency(bodies: Sequence[str]) -> bool:
    return any(_EMERGENCY.search(body.lower()) for body in bodies)


# --- deciding (section 3.4) ---------------------------------------------------

# One fixed sentence and the values for its blanks.
Part = tuple[str, dict[str, str]]


@dataclass(frozen=True)
class Move:
    """What the front desk does about one batch of messages."""

    # ask, offer, book, noted, not_served, hand_over or after_hand_over
    kind: str
    # The enquiry as it should now be saved.
    enquiry: Enquiry
    # The reply: fixed sentences, in order. Nothing else is ever sent (rule 6).
    say: tuple[Part, ...]
    # Why, for the timeline; on a hand-over, also what the owner's case says.
    reason: str
    # The details this message added or changed.
    learned: dict[str, str]
    # The hours and the rate-card amount, when this reply tells a price.
    quote: tuple[str, int] | None = None
    # Do not say these exact words twice within a minute.
    once: bool = False


# A flag, the fixed sentence the person is told, and what the case says.
HAND_OVERS = (
    ("medical", "desk_medical", "A medical question"),
    ("price", "desk_price_talk", "Asked for a different price"),
    ("complaint", "coordinator_will_reply", "A complaint"),
)


def next_move(enquiry: Enquiry, form: EnquiryForm, facts: Facts, now: datetime, *,
              taken: frozenset[datetime] = frozenset(), emergency: bool = False,
              first: bool = False) -> Move:
    """Decide what to do. The first rule that applies wins.

    `taken` is the callback times other enquiries hold. `emergency` is what the
    code's own screen found in the words. `first` is true for the reply to the
    message that opened the enquiry.
    """
    emergency = emergency or "emergency" in form.flags
    if enquiry.stage == "handed_over":
        # Rule 24: a person has this enquiry now. Nothing is asked or saved.
        if not emergency:
            return Move("after_hand_over", enquiry, (("coordinator_will_reply", {}),),
                        "A message arrived after the enquiry was handed to the owner", {},
                        once=True)
        # An emergency is still told about 112, and the owner is told again.
        return Move("hand_over", enquiry, (("desk_emergency", {}),),
                    "Emergency wording in an enquiry", {}, once=True)

    learned = {key: value for key, value in form.details.items()
               if enquiry.details.get(key) != value}
    known = replace(enquiry, details={**enquiry.details, **learned})

    def hand_over(sentence: str, reason: str) -> Move:
        handed = replace(known, stage="handed_over", asked=None, asked_twice=False, offered=())
        return Move("hand_over", handed, ((sentence, {}),), reason, learned, once=True)

    # 1. Emergency wording.
    if emergency:
        return hand_over("desk_emergency", "Emergency wording in an enquiry")
    # 2. A medical question, an argument about the price, a complaint.
    for flag, sentence, reason in HAND_OVERS:
        if flag in form.flags:
            return hand_over(sentence, reason)
    # 3. Somewhere the agency does not serve.
    if form.elsewhere and "area" not in form.details:
        closed = replace(known, stage="closed", outcome="not_served", asked=None,
                         asked_twice=False, offered=())
        return Move("not_served", closed,
                    (("desk_not_served", {"areas": ", ".join(facts.areas)}),),
                    "The area is not one the agency serves", learned)
    # 4. Hours the rate card has no line for: no price is guessed (rule 21).
    hours = known.details.get("hours")
    if hours is not None and hours not in facts.rate_card:
        return hand_over("coordinator_will_reply", "No rate for the hours asked")

    # The price is told the first time the hours are known, and again if they change.
    quote = (hours, facts.rate_card[hours]) if hours and enquiry.price_hours != hours else None
    price: tuple[Part, ...] = ()
    if quote is not None:
        price = ((f"desk_price_{hours}", {"amount": rupees(quote[1])}),)
        known = replace(known, price_hours=hours)
    hello: tuple[Part, ...] = (("desk_hello", {}),) if first else ()

    def when(time: datetime) -> str:
        return router.when(time, facts.zone)

    def offer(reason: str, *before: Part) -> Move:
        times = free_times(facts, now, taken)
        if len(times) < 2:
            return hand_over("coordinator_will_reply", "No callback time was free")
        choosing = replace(known, stage="choosing", asked="time",
                           asked_twice=("desk_again", {}) in before, offered=times)
        say = (*hello, *before, *price,
               ("desk_offer_times", {"first": when(times[0]), "second": when(times[1])}))
        return Move("offer", choosing, say, reason, learned, quote)

    # 5. A time is already booked: anything new is saved, and the call stands.
    if enquiry.stage == "booked" and enquiry.callback_at is not None:
        return Move(
            "noted", known, (*price, ("desk_noted", {"when": when(enquiry.callback_at)})),
            "Saved a change after the callback was booked" if learned
            else "A message arrived after the callback was booked",
            learned, quote, once=not learned)
    # 6. Two times were offered and the reply picks one.
    if enquiry.stage == "choosing" and len(enquiry.offered) == 2 and form.time in (1, 2):
        chosen = enquiry.offered[form.time - 1]
        if chosen <= now or chosen in taken:
            return offer("The time picked was no longer free, so two new ones were offered",
                         ("desk_time_gone", {}))
        booked = replace(known, stage="booked", callback_at=chosen, asked=None,
                         asked_twice=False, offered=())
        return Move("book", booked, (*price, ("desk_booked", {"when": when(chosen)})),
                    f"The family picked the {'first' if form.time == 1 else 'second'} time",
                    learned, quote)
    # 7. Something was asked and the reply answered nothing. Ask once more, then
    #    hand over. No answer to the preference question is fine.
    again: tuple[Part, ...] = ()
    if enquiry.asked not in (None, "preference") and not learned:
        if enquiry.asked_twice:
            return hand_over("coordinator_will_reply",
                             "A reply was still unclear after one clarifying question")
        again = (("desk_again", {}),)

    def ask(detail: str, reason: str) -> Move:
        asking = replace(known, stage="collecting", asked=detail, asked_twice=bool(again),
                         preference_asked=known.preference_asked or detail == "preference",
                         offered=())
        return Move("ask", asking, (*hello, *again, *price, (f"desk_ask_{detail}", {})),
                    reason, learned, quote)

    # 8. A needed detail is missing: ask for the first one, never one we have.
    missing = next((detail for detail in NEEDED if detail not in known.details), None)
    if missing is not None:
        return ask(missing,
                   f"The reply did not answer; asked for the {WORDS[missing]} once more" if again
                   else f"Asked for the {WORDS[missing]}, the first detail still missing")
    # 9. The preference is asked once.
    if not known.preference_asked and "preference" not in known.details:
        return ask("preference", "Asked once which caregiver they would prefer")
    # 10. All four are known: offer two callback times.
    if again:
        return offer("The reply did not pick a time; offered two once more", *again)
    return offer("All four details are known, so two callback times were offered")


# --- the brief a writer is given (spec 006, section 3.3) -----------------------

# The replies a model may word. An emergency, a hand-over, "not served" and
# anything said after a hand-over are always the fixed sentences (rule 29).
WORDED = ("ask", "offer", "book", "noted")


def brief_for(move: Move, language: str) -> dict[str, Any] | None:
    """What a writer is given to word this reply from, or None if no model may
    word it.

    Every value here was produced by code: the move, the checked details, the
    rate card's price, the times the desk chose, and the fixed reply made from
    templates and those same values. Nothing a person typed is in it (rule 28).
    """
    if move.kind not in WORDED:
        return None
    facts: dict[str, str] = {}
    for sentence, values in move.say:
        if sentence.startswith("desk_price_"):
            facts["price"] = values["amount"]
        elif sentence == "desk_offer_times":
            facts["first"], facts["second"] = values["first"], values["second"]
        elif sentence in ("desk_booked", "desk_noted"):
            facts["when"] = values["when"]
    sentences = [sentence for sentence, _ in move.say]
    return {
        "move": move.kind,
        "language": language,
        "known": dict(move.enquiry.details),
        "ask": move.enquiry.asked if move.kind in ("ask", "offer") else None,
        "first": "desk_hello" in sentences,
        "again": "desk_again" in sentences,
        # The facts that must appear in the reply, exactly as written here.
        "facts": facts,
        # The fixed reply: the meaning to keep, and what is sent if the draft fails.
        "fixed": " ".join(render(sentence, language, **values) for sentence, values in move.say),
    }


# --- reading (section 3.3) ----------------------------------------------------


@dataclass(frozen=True)
class Seen:
    """What the short first read found, before any reader is asked."""

    held: bool
    emergency: bool
    # What the reader is shown about the enquiry; None if no reader is to be asked.
    context: dict[str, Any] | None
    # False once a paid reader's limit is spent: keywords read instead.
    may_use_model: bool
    # Which cap was spent, if one was (`spend.SANDBOX` or `spend.SITE`).
    spent: str | None = None


def context_for(enquiry: Enquiry, facts: Facts, now: datetime) -> dict[str, Any]:
    """What a reader is told about an enquiry: kinds and values only, no name
    and no phone number (rule 26). An area is given as its number on the list."""
    have: dict[str, Any] = dict(enquiry.details)
    if have.get("area") in facts.areas:
        have["area"] = facts.areas.index(have["area"]) + 1
    else:
        have.pop("area", None)
    choosing = enquiry.stage == "choosing"
    return {
        "today": str(now.astimezone(facts.zone).date()),
        "areas": list(facts.areas),
        "have": have,
        "asked": enquiry.asked,
        "offered": [router.when(time, facts.zone) for time in enquiry.offered] if choosing
        else [],
    }


async def look(conn: AsyncConnection, tenant_id: UUID, person_id: UUID, bodies: Sequence[str],
               *, uses_model: bool, simulated: bool,
               budget: spend.Budget | None = None) -> Seen:
    """The short read at the start of a turn. No lock is held, so everything
    found here is looked at again in `handle_turn`."""
    held = await gateway.held(conn, person_id)
    emergency = sounds_like_emergency(bodies)
    row = await enquiries.open_for(conn, person_id)
    enquiry = enquiries.as_enquiry(row) if row is not None else Enquiry()
    # Nothing is read while the owner holds the chat (rule 17), once code has
    # seen an emergency (rule 22), or after a hand-over (rule 24).
    if held or emergency or enquiry.stage == "handed_over":
        return Seen(held, emergency, None, False)
    facts, now = await _facts(conn, tenant_id)
    # A reader that costs nothing is not counted against the caps, and neither
    # is a message whose meaning the simulator already knows.
    spent = None
    if uses_model and not simulated:
        took = await (budget or spend.Budget()).take(conn, tenant_id)
        spent = None if took == spend.OK else took
    return Seen(held, emergency, context_for(enquiry, facts, now), spent is None, spent)


async def read(desk: DeskReader, seen: Seen, tenant_id: UUID, conversation_id: UUID,
               person_id: UUID, messages: Sequence[Any], *, wording: bool = False) -> Apply:
    """Ask the reader, with no transaction open (rule 3), and return the step
    that saves the outcome. `wording` says a writer is configured."""
    bodies = [message.body for message in messages]
    form: EnquiryForm | None = None
    meant = [from_json(message.sim) for message in messages if message.sim is not None]
    # A reply to a simulated family is never worded: a simulated day costs nothing.
    typed = len(meant) < len(messages)
    # Which limit made keywords read this turn, if one did.
    spent = seen.spent
    if seen.context is not None:
        if not typed:
            # Every message came from the simulator, which knows what its
            # families mean. No reader is asked, so a simulated day costs nothing.
            form = sim_families.meaning(meant, seen.context, bodies)
        else:
            try:
                form = await interpret_enquiry(desk if seen.may_use_model else KEYWORDS, bodies,
                                               seen.context)
            except Exception as error:
                if not at_its_limit(error):
                    raise
                # The provider refused for its rate limit. That is a limit like
                # our own caps, not a failure: keywords read this turn, now
                # (spec 006, section 7).
                form = await interpret_enquiry(KEYWORDS, bodies, seen.context)
                spent = spend.PROVIDER

    async def apply(conn: AsyncConnection) -> None:
        await handle_turn(conn, tenant_id, conversation_id, person_id,
                          [message.id for message in messages], bodies, form,
                          emergency=seen.emergency, held_when_read=seen.held,
                          word=wording and typed)
        if spent is not None:
            await spend.say_once(conn, tenant_id, spent)

    return apply


# --- saving (section 3.7) -----------------------------------------------------


async def handle_turn(conn: AsyncConnection, tenant_id: UUID, conversation_id: UUID,
                      person_id: UUID, message_ids: list[int], bodies: list[str],
                      form: EnquiryForm | None, *, emergency: bool,
                      held_when_read: bool = False, word: bool = False) -> None:
    """Act on one family's new messages. `form` is None when no reader was asked.
    With `word`, the reply is saved with a brief for a writer to word it from."""
    # The messages were read a moment ago with no lock held. Look again under
    # the person's lock: the owner may have taken the chat, or closed the enquiry.
    await lock_person(conn, person_id)
    if held_when_read or await gateway.held(conn, person_id):
        await shift_monitor.hold_messages(conn, tenant_id, person_id, conversation_id)
        return
    await conn.execute(
        text("UPDATE messages SET status = 'processed' WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)),
        {"ids": message_ids},
    )
    await events.record(
        conn, tenant_id, "conversation.read",
        subject_type="conversation", subject_id=str(conversation_id),
        reason="Waited for follow-up messages, then read them together",
        data={"message_ids": message_ids, "count": len(message_ids)},
    )

    row = await enquiries.open_for(conn, person_id)
    first = row is None
    if row is None:
        row = await enquiries.open_new(conn, tenant_id, person_id)
    enquiry = enquiries.as_enquiry(row)
    facts, now = await _facts(conn, tenant_id)
    taken = await enquiries.booked_times(conn, except_for=row.id)
    form = form or NOTHING

    def decide(taken: frozenset[datetime]) -> Move:
        return next_move(enquiry, form, facts, now, taken=taken, emergency=emergency,
                         first=first)

    async def save(move: Move) -> None:
        await enquiries.save(
            conn, tenant_id, row.id, move.enquiry,
            price_told=move.quote[1] if move.quote else None,
            handed_over_because=move.reason if move.kind == "hand_over" else None,
        )

    move = decide(taken)
    if move.kind == "book":
        # Another family can take the same time in the moment between deciding
        # and saving. Their booking is not saved yet, so it cannot be seen from
        # here; the database's own rule (rule 25) catches it. The savepoint
        # keeps the rest of this transaction alive when it does.
        try:
            async with conn.begin_nested():
                await save(move)
        except IntegrityError as error:
            if "enquiries_one_per_callback" not in str(error):
                raise
            move = decide(taken | {move.enquiry.callback_at})
            await save(move)
    else:
        await save(move)

    async def step(type: str, reason: str, **data: Any) -> None:
        await enquiries.step(conn, tenant_id, row.id, person_id, type, reason, **data)

    if move.learned:
        await step("enquiry.updated",
                   "Learned from the message: " + ", ".join(WORDS[key] for key in move.learned),
                   learned=move.learned)
    if move.quote is not None:
        hours, amount = move.quote
        await step("enquiry.quoted", "Told the price from the rate card",
                   hours=hours, amount=amount, line=rate_line(hours, amount))
    if move.kind == "offer":
        await step("enquiry.times_offered", move.reason,
                   times=[time.isoformat() for time in move.enquiry.offered])
    elif move.kind == "book":
        await step("enquiry.booked", move.reason,
                   callback_at=move.enquiry.callback_at.isoformat())
    elif move.kind == "not_served":
        await step("enquiry.closed", move.reason, outcome="not_served")
    elif move.kind == "hand_over":
        await events.record(
            conn, tenant_id, "owner.notified",
            subject_type="conversation", subject_id=str(conversation_id),
            reason=move.reason, data={"person_id": str(person_id), "messages": bodies},
        )
        # Rule 18: the case is opened in the same transaction as its cause, and
        # the hand-over step names it, so the two can be found together later
        # without comparing clocks.
        case_id = await cases.note_chat(conn, tenant_id, person_id, move.reason, bodies)
        await step("enquiry.handed_over", move.reason, case_id=str(case_id))
    elif move.kind == "after_hand_over":
        await cases.note_chat(conn, tenant_id, person_id, move.reason, bodies)

    language = await answer_language(conn, person_id, form.language, bodies)
    # The fixed sentence is what is saved, and what goes if the draft fails
    # (rule 6). A reply marked "once" is never worded: it is a repeat, and
    # "the same words" has to stay a thing code can compare.
    brief = brief_for(move, language) if word and not move.once else None
    message_id = await gateway.queue_reply(
        conn, tenant_id, conversation_id,
        " ".join(render(sentence, language, **values) for sentence, values in move.say),
        reason=move.reason, not_if_just_said=move.once, brief=brief,
    )
    # A simulated family reads the reply and answers it. That is all it does:
    # it sends a message (rule 10).
    await sim_families.on_reply(
        conn, tenant_id, person_id, kind=move.kind, asked=move.enquiry.asked,
        again=any(sentence == "desk_again" for sentence, _ in move.say), message_id=message_id,
    )


async def unreadable(conn: AsyncConnection, tenant_id: UUID, person_id: UUID,
                     case_id: UUID) -> None:
    """A family's message could not be read after every attempt. The owner has
    been told and has a case (`case_id`); the enquiry is theirs now too, so the
    front desk does not go on asking as if nothing had happened. The caller
    holds the person's lock."""
    row = await enquiries.open_for(conn, person_id)
    if row is None or row.stage == "handed_over":
        return
    reason = "A message could not be read after several attempts"
    handed = replace(enquiries.as_enquiry(row), stage="handed_over", asked=None,
                     asked_twice=False, offered=())
    await enquiries.save(conn, tenant_id, row.id, handed, handed_over_because=reason)
    await enquiries.step(conn, tenant_id, row.id, person_id, "enquiry.handed_over", reason,
                         case_id=str(case_id))


async def _facts(conn: AsyncConnection, tenant_id: UUID) -> tuple[Facts, datetime]:
    row = (
        await conn.execute(
            text("SELECT settings, timezone, tenant_now(id) AS now FROM tenants WHERE id = :t"),
            {"t": tenant_id},
        )
    ).one()
    return facts_from(from_json(row.settings), row.timezone), row.now


async def answer_language(conn: AsyncConnection, person_id: UUID, written_in: str | None,
                          bodies: Sequence[str]) -> str:
    """The language to answer in. It follows what the person writes
    (`written_in`), but a one-word message ("Hello", "Ok") is too little to
    change it on."""
    language = (
        await conn.execute(text("SELECT language FROM people WHERE id = :p"), {"p": person_id})
    ).scalar_one()
    words = sum(len(body.split()) for body in bodies)
    if written_in and written_in != language and words >= 3:
        await conn.execute(text("UPDATE people SET language = :l WHERE id = :p"),
                           {"l": written_in, "p": person_id})
        return written_in
    return language
