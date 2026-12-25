"""Simulated people (spec 002, section 3.4).

A sandbox has no real caregivers, and a test run needs thousands of them. This
module plays them. Each simulated person has fixed habits drawn from a seed, so
the same seed always gives the same people making the same choices.

Rule 10: the simulator only ever sends messages, through the same gateway real
messages use. It never changes a shift itself.

Because the simulator knows what its people mean, each message carries that
meaning with it, and no reader is asked. A simulated day therefore costs
nothing. Messages typed by a human visitor still go to the reader.
"""

import hashlib
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, gateway, jobs, tenants
from kinshift.interpreter import ABOUT, UNCLEAR, Interpretation
from kinshift.jobs import Job
from kinshift.router import OpenItem

SAY = {
    "accept": {"hinglish": "Haan, aa jaungi", "english": "Yes, I can come",
               "hindi": "हाँ, आ जाऊँगी"},
    "decline": {"hinglish": "Nahi ho payega", "english": "No, sorry", "hindi": "नहीं हो पाएगा"},
    "conditional": {"hinglish": "Haan par 9 baje ke baad", "english": "Yes but only after 9",
                    "hindi": "हाँ पर 9 बजे के बाद"},
    "confirm": {"hinglish": "Haan aa rahi hoon", "english": "Yes, I am coming",
                "hindi": "हाँ आ रही हूँ"},
    "check_in": {"hinglish": "Pahunch gayi", "english": "I have arrived", "hindi": "पहुँच गई"},
    "cancel": {"hinglish": "Aaj nahi aa paungi", "english": "I can't come today",
               "hindi": "आज नहीं आ पाऊँगी"},
}
# A "yes, but" sent the way people really send it: in two messages.
TWO_PARTS = {"hinglish": ("Haan", "par 9 baje ke baad"), "english": ("Yes", "but only after 9"),
             "hindi": ("हाँ", "पर 9 बजे के बाद")}

# One-tap replies offered to a visitor. They may be playing a man or a woman,
# so the yes is the bare word, which is not gendered.
ONE_TAP = {"hinglish": ("Haan", "Nahi ho payega"), "english": ("Yes", "No, sorry"),
           "hindi": ("हाँ", "नहीं हो पाएगा")}

CONFIRM_AFTER_REMINDER_SECONDS = 10 * 60
ARRIVE_BEFORE_START_SECONDS = 5 * 60
VISITOR_HEAD_START_SECONDS = 30 * 60
# In the console's demo people answer within three sandbox minutes, so a
# visitor sees the first case a few real seconds after pressing the button.
HARD_CASE_REPLY_SECONDS = 3 * 60


def roll(seed: int, *parts: object) -> float:
    """A number from 0 to 1 that is always the same for the same inputs."""
    digest = hashlib.sha256(":".join(str(p) for p in (seed, *parts)).encode()).digest()
    return int.from_bytes(digest[:6], "big") / 2**48


@dataclass(frozen=True)
class Persona:
    p_accept: float
    p_decline: float
    p_conditional: float  # whatever is left over is silence
    p_confirm: float
    p_arrive: float
    reply_delay: float
    two_part: bool


PERSON_KEY = "SELECT phone FROM people WHERE id = :p"
SHIFT_KEY = """
    SELECT c.name || '@' || to_char(s.starts_at AT TIME ZONE 'UTC', 'YYYYMMDD-HH24MI')
    FROM shifts s JOIN clients c ON c.id = s.client_id WHERE s.id = :s
"""


async def person_key(conn: AsyncConnection, person_id: UUID) -> str:
    """Who this is, in a form that is the same in every run. Database ids are
    random, so the dice are keyed on the phone number and the shift's client and
    start time instead. That is what makes a seed repeatable."""
    return (await conn.execute(text(PERSON_KEY), {"p": person_id})).scalar_one() or ""


async def shift_key(conn: AsyncConnection, shift_id: UUID) -> str:
    return (await conn.execute(text(SHIFT_KEY), {"s": shift_id})).scalar_one()


def persona(settings: dict, person_id: str) -> Persona:
    seed = settings.get("sim_seed", 0)
    # A sandbox is "reliable": everyone confirms and arrives unless the visitor
    # arranges otherwise, so the demo is not drowned in no-shows.
    reliable = bool(settings.get("sim_reliable"))
    return Persona(
        p_accept=0.25 + 0.45 * roll(seed, person_id, "accept"),
        p_decline=0.20,
        p_conditional=0.08,
        p_confirm=1.0 if reliable else 0.80 + 0.19 * roll(seed, person_id, "confirm"),
        p_arrive=1.0 if reliable else 0.88 + 0.11 * roll(seed, person_id, "arrive"),
        reply_delay=60 + 840 * roll(seed, person_id, "delay"),
        two_part=roll(seed, person_id, "two-part") < 0.3,
    )


def answer_to_offer(settings: dict, person_id: str, shift_id: str) -> str | None:
    """What this person will say if offered this shift: accept, decline,
    conditional, or None for silence. It depends only on the seed, the person
    and the shift, so it can be asked about people who were never offered it."""
    who = persona(settings, person_id)
    choice = roll(settings.get("sim_seed", 0), shift_id, person_id, "answer")
    for intent, share in (("accept", who.p_accept), ("decline", who.p_decline),
                          ("conditional", who.p_conditional)):
        if choice < share:
            return intent
        choice -= share
    return None


def meaning(sim: dict, items: list[OpenItem]) -> Interpretation:
    """Turn the meaning attached to a simulated message into an interpretation,
    held to the same rule as a reader's answer: it must be about something that
    is really open for this person."""
    wanted = ABOUT.get(sim.get("intent", ""))
    for item in items:
        if item.kind == wanted and str(item.shift_id) == sim.get("shift_id"):
            return Interpretation(sim["intent"], item)
    return UNCLEAR


# --- hooks called by the shift monitor ---------------------------------------


async def on_offer_sent(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID) -> None:
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("simulate_replies"):
        return
    row = (
        await conn.execute(
            text("SELECT caregiver_id, shift_id FROM offers WHERE id = :o"), {"o": offer_id}
        )
    ).one()
    who = await person_key(conn, row.caregiver_id)
    delay = persona(settings, who).reply_delay
    if str(row.shift_id) in settings.get("hard_shifts", ()):
        # The console's demo (spec 004, 3.10): the first person asked says "yes,
        # but", and everyone after them says no. It is still only a message.
        asked = (
            await conn.execute(text("SELECT count(*) FROM offers WHERE shift_id = :s"),
                               {"s": row.shift_id})
        ).scalar_one()
        await jobs.enqueue(
            conn, tenant_id, "sim_reply",
            {"offer_id": str(offer_id), "say": "conditional" if asked == 1 else "decline"},
            delay_seconds=min(delay, HARD_CASE_REPLY_SECONDS),
        )
        return
    if settings.get("visitor_shift") == str(row.shift_id):
        # The landing page's demo: a visitor answers this shift's first offer
        # themselves, and gets a head start on everyone else (spec 003, 3.3.7).
        if await _visitor_plays(conn, tenant_id, row.caregiver_id, row.shift_id):
            return
        delay += VISITOR_HEAD_START_SECONDS
    if settings.get("sim_faults"):
        # Round to whole minutes so several replies land at the same instant,
        # and make some people answer long after the shift is likely filled.
        delay = round(delay / 60) * 60
        which = await shift_key(conn, row.shift_id)
        if roll(settings.get("sim_seed", 0), which, who, "late") < 0.1:
            delay *= 6
    await jobs.enqueue(conn, tenant_id, "sim_reply", {"offer_id": str(offer_id)},
                       delay_seconds=delay)


async def _visitor_plays(conn: AsyncConnection, tenant_id: UUID, person_id: UUID,
                         shift_id: UUID) -> bool:
    """True if this is the shift's first offer, which the visitor answers. Offers
    go out best match first, so the visitor plays the best match."""
    offers = (
        await conn.execute(text("SELECT count(*) FROM offers WHERE shift_id = :s"),
                           {"s": shift_id})
    ).scalar_one()
    if offers != 1:
        return False
    person = (
        await conn.execute(text("SELECT name, language FROM people WHERE id = :p"),
                           {"p": person_id})
    ).one()
    language = person.language if person.language in SAY["accept"] else "hinglish"
    await events.record(
        conn, tenant_id, "demo.visitor_plays", subject_type="person", subject_id=str(person_id),
        reason="The visitor answers this offer themselves; nobody answers for them",
        data={"person_id": str(person_id), "name": person.name, "language": language,
              "shift_id": str(shift_id),
              "replies": list(ONE_TAP[language])},
    )
    return True


async def on_reminder_sent(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                           caregiver_id: UUID) -> None:
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("simulate_replies"):
        return
    who, which = await person_key(conn, caregiver_id), await shift_key(conn, shift_id)
    confirms = roll(settings.get("sim_seed", 0), which, who, "confirm")
    if confirms < persona(settings, who).p_confirm:
        await jobs.enqueue(
            conn, tenant_id, "sim_say",
            {"intent": "confirm", "shift_id": str(shift_id), "person_id": str(caregiver_id)},
            delay_seconds=CONFIRM_AFTER_REMINDER_SECONDS,
        )


async def on_shifts_booked(conn: AsyncConnection, tenant_id: UUID,
                           shift_id: UUID | None) -> None:
    """Whoever is booked will try to arrive, a few minutes before the start."""
    if not (await tenants.settings(conn, tenant_id)).get("simulate_replies"):
        return
    await conn.execute(
        text(
            """
            INSERT INTO jobs (tenant_id, kind, payload, run_at)
            SELECT s.tenant_id, 'sim_say',
                   jsonb_build_object('intent', 'check_in', 'shift_id', s.id,
                                      'person_id', s.caregiver_id),
                   GREATEST(s.starts_at - make_interval(secs => :early),
                            tenant_now(:t) + interval '1 minute')
            FROM shifts s JOIN people p ON p.id = s.caregiver_id
            WHERE s.status IN ('scheduled', 'confirmed')
              AND (CAST(:shift AS uuid) IS NULL OR s.id = CAST(:shift AS uuid))
            ORDER BY s.starts_at, p.phone, s.id  -- one order: see shift_monitor._IN_ONE_ORDER
            """
        ),
        {"t": tenant_id, "shift": shift_id, "early": ARRIVE_BEFORE_START_SECONDS},
    )


# --- jobs ---------------------------------------------------------------------


async def sim_reply(conn: AsyncConnection, job: Job) -> None:
    """A simulated caregiver answers an offer, or stays silent."""
    offer_id = UUID(job.payload["offer_id"])
    row = (
        await conn.execute(
            text("SELECT caregiver_id, shift_id FROM offers WHERE id = :o"), {"o": offer_id}
        )
    ).first()
    if row is None:
        return
    settings = await tenants.settings(conn, job.tenant_id)
    # The hard-case demo fixes the answer; otherwise it is this person's habit.
    intent = job.payload.get("say") or answer_to_offer(
        settings, await person_key(conn, row.caregiver_id), await shift_key(conn, row.shift_id))
    if intent is not None:
        await _say(conn, job.tenant_id, settings, row.caregiver_id, intent, row.shift_id,
                   f"offer-{offer_id}")


async def sim_say(conn: AsyncConnection, job: Job) -> None:
    """A simulated caregiver confirms a reminder, arrives, or cancels."""
    person_id = UUID(job.payload["person_id"])
    shift_id = UUID(job.payload["shift_id"])
    intent = job.payload["intent"]
    settings = await tenants.settings(conn, job.tenant_id)
    if intent == "check_in":
        who, which = await person_key(conn, person_id), await shift_key(conn, shift_id)
        arrives = roll(settings.get("sim_seed", 0), which, who, "arrive")
        if arrives >= persona(settings, who).p_arrive:
            return  # this one does not turn up
    await _say(conn, job.tenant_id, settings, person_id, intent, shift_id,
               f"{intent}-{shift_id}-{job.id}")


async def _say(conn: AsyncConnection, tenant_id: UUID, settings: dict, person_id: UUID,
               intent: str, shift_id: UUID, key: str) -> None:
    row = (
        await conn.execute(
            text(
                """
                SELECT p.language, EXISTS (
                    SELECT 1 FROM conversations c
                    WHERE c.person_id = p.id AND c.channel = 'web') AS human
                FROM people p WHERE p.id = :p
                """
            ),
            {"p": person_id},
        )
    ).one()
    if row.human:
        return  # a visitor is playing this person; stay out of the way
    language = row.language if row.language in SAY[intent] else "hinglish"
    who, which = await person_key(conn, person_id), await shift_key(conn, shift_id)
    bodies: tuple[str, ...] = (SAY[intent][language],)
    if intent == "conditional" and persona(settings, who).two_part:
        bodies = TWO_PARTS[language]
    sim = {"intent": intent, "shift_id": str(shift_id)}
    faults = bool(settings.get("sim_faults"))
    for part, body in enumerate(bodies):
        message = gateway.Inbound(
            tenant_id=tenant_id, person_id=person_id, channel="sim",
            external_conversation_id=str(person_id),
            external_message_id=f"sim-{key}-{part}", body=body, sim=sim,
        )
        await gateway.receive(conn, message)
        if faults and roll(settings.get("sim_seed", 0), which, who, intent, part, "twice") < 0.2:
            await gateway.receive(conn, message)  # the channel delivers it twice
