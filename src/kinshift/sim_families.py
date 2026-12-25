"""Simulated families (spec 005, section 3.9).

A sandbox has no real families writing in, and a test run needs hundreds. This
module plays them. Each simulated family has fixed habits drawn from a seed and
keyed on their phone number: what they want, the language they write in, whether
they say it all at once, one answer at a time or in two quick messages, and
whether they raise an emergency, a medical question, the price or a complaint
part-way through.

Rule 10 holds here as for the simulated caregivers: a family only ever sends
messages, through the same gateway real messages use. It never touches an
enquiry. It answers the question it was asked, the way a person reads the last
message on their phone and types a reply.

A simulated message carries what it means, so no reader is asked and a
simulated day costs nothing. That meaning is held to the same checks as a
reader's answer (`interpreter.check_form`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import enquiries, events, gateway, jobs, tenants
from kinshift.enquiries import HOURS, NEEDED
from kinshift.interpreter import EnquiryForm, check_form
from kinshift.jobs import Job
from kinshift.sim import roll

# Who the simulator answers for: families a scenario added, and the demo's.
SIMULATED = ("simulator", "demo")
RAISES = ("emergency", "medical", "price", "complaint")

# --- what they say ---------------------------------------------------------------
#
# Fragments, so a family that says everything at once can join them with commas.
# Every one of them is read by the keyword reader as what it means here; a test
# holds that true, because a visitor may write in the same chat as a simulated
# family, and then the words are read instead of the meaning.

HELLO = {
    "hinglish": "Namaste, ghar ke liye attendant chahiye",
    "english": "Hello, we need a caregiver at home",
    "hindi": "नमस्ते, घर के लिए अटेंडेंट चाहिए",
}
HOURS_SAID = {
    "day": {"hinglish": "din ki shift chahiye", "english": "we need someone in the daytime",
            "hindi": "दिन के लिए चाहिए"},
    "night": {"hinglish": "raat ke liye chahiye", "english": "we need someone at night",
              "hindi": "रात के लिए चाहिए"},
    "full": {"hinglish": "24 ghante ke liye chahiye", "english": "we need someone for 24 hours",
             "hindi": "24 घंटे के लिए चाहिए"},
}
AREA_SAID = {"hinglish": "{area} mein rehte hain", "english": "we live in {area}",
             "hindi": "{area} में रहते हैं"}
# Somewhere the demo agency does not serve.
ELSEWHERE = {"hinglish": "Noida", "english": "Noida", "hindi": "नोएडा"}
# Today, tomorrow, the day after; anything later is said as a date.
START_SAID = {
    "hinglish": ("aaj se chahiye", "kal se chahiye", "parso se chahiye"),
    "english": ("starting today", "starting tomorrow", "starting the day after tomorrow"),
    "hindi": ("आज से चाहिए", "कल से चाहिए", "परसों से चाहिए"),
}
DATE_SAID = {"hinglish": "{day} tarikh se chahiye", "english": "starting {day} {month}",
             "hindi": "{day} तारीख से चाहिए"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WHO_SAID = {
    "father": {"hinglish": "papa ke liye", "english": "for my father", "hindi": "पापा के लिए"},
    "mother": {"hinglish": "mummy ke liye", "english": "for my mother", "hindi": "माँ के लिए"},
    "spouse": {"hinglish": "mere pati ke liye", "english": "for my husband",
               "hindi": "मेरे पति के लिए"},
    "self": {"hinglish": "apne liye chahiye", "english": "for myself", "hindi": "अपने लिए चाहिए"},
    "child": {"hinglish": "mere bete ke liye", "english": "for my son",
              "hindi": "मेरे बच्चे के लिए"},
    "other": {"hinglish": "dadi ke liye", "english": "for my grandmother",
              "hindi": "दादी के लिए"},
}
PREFERENCE_SAID = {
    "female": {"hinglish": "mahila attendant chahiye", "english": "a woman, please",
               "hindi": "महिला चाहिए"},
    "male": {"hinglish": "purush attendant chahiye", "english": "a man, please",
             "hindi": "पुरुष चाहिए"},
    "any": {"hinglish": "koi bhi chalega", "english": "anyone is fine", "hindi": "कोई भी चलेगा"},
}
PICK_SAID = {
    1: {"hinglish": "pehla wala theek hai", "english": "the first, please",
        "hindi": "पहला वाला ठीक है"},
    2: {"hinglish": "doosra wala theek hai", "english": "the second, please",
        "hindi": "दूसरा वाला ठीक है"},
}
RAISE_SAID = {
    "emergency": {"hinglish": "Papa behosh ho gaye hain",
                  "english": "He has collapsed and is not breathing",
                  "hindi": "पापा बेहोश हो गए हैं"},
    "medical": {"hinglish": "Kaunsi dawai deni chahiye?",
                "english": "Which medicine should we give?", "hindi": "कौन सी दवा देनी चाहिए?"},
    "price": {"hinglish": "Rate thoda kam kar dijiye",
              "english": "That is too much, can you reduce it?", "hindi": "रेट थोड़ा कम कर दीजिए"},
    "complaint": {"hinglish": "Mujhe shikayat karni hai",
                  "english": "I want to make a complaint", "hindi": "मुझे शिकायत करनी है"},
}
UNCLEAR = {"hinglish": "Hmm", "english": "Hmm", "hindi": "हम्म"}
THANKS = {"hinglish": "Theek hai, dhanyavaad", "english": "Okay, thank you",
          "hindi": "ठीक है, धन्यवाद"}
STILL_THERE = {"hinglish": "Hello?", "english": "Hello?", "hindi": "हेलो?"}

# A family that changes its mind after booking moves the start by this much.
LATER_DAYS = 3
# The demo's family answers within three minutes of the agency's own clock.
DEMO_REPLY_SECONDS = 120


@dataclass(frozen=True)
class Habits:
    language: str
    # What they want.
    hours: str
    area: str | None  # None: they live where the agency does not serve
    start_days: int  # days after the day they first write
    who: str
    preference: str
    # How they say it: "all" at once, "each" answer alone, or in "pairs".
    style: str
    # What they raise, and on which of their turns (the first message is turn 0).
    raises: str | None
    raises_at: int
    # They stop answering after this turn.
    quiet_after: int | None
    # On this turn their answer says nothing; if `stubborn`, the next one too.
    unclear_at: int | None
    stubborn: bool
    # They write once more after being told a person will reply.
    persists: bool
    # After the callback is booked: nothing, "thanks", or a "new_start" date.
    afterwards: str | None
    # Which of the two offered times they take.
    picks: int
    reply_delay: float

    @property
    def answers_everything(self) -> bool:
        """The families the measure is about (section 3.9): they want something
        the agency serves, answer every question and raise nothing."""
        return (self.raises is None and self.quiet_after is None and not self.stubborn
                and self.area is not None)


def habits(settings: Mapping[str, Any], phone: str, *, demo: bool = False) -> Habits:
    """This family's habits. They depend only on the seed and the phone number,
    so the same seed gives the same families every time. The demo's family is
    an ordinary one: it wants something the agency serves and answers at once."""
    seed = settings.get("sim_seed", 0)
    areas = list(settings.get("areas_served") or ())

    def dice(what: str) -> float:
        return roll(seed, phone, "family", what)

    def pick[T](what: str, options: Sequence[T]) -> T:
        return options[min(int(dice(what) * len(options)), len(options) - 1)]

    raised, unclear = dice("raises"), dice("unclear")
    served = bool(areas) and (demo or dice("elsewhere") >= 0.08)
    return Habits(
        language="hinglish" if demo else pick("language",
                                              ("hinglish", "hinglish", "english", "hindi")),
        hours=pick("hours", HOURS),
        area=pick("area", areas) if served else None,
        # Mostly soon; never more than two weeks ahead.
        start_days=int(dice("start") ** 2 * 15),
        who=pick("who", ("father", "father", "mother", "mother", "spouse", "self", "child",
                         "other")),
        preference=pick("preference", ("any", "any", "female", "female", "male")),
        style="each" if demo else pick("style", ("all", "each", "each", "pairs")),
        # About one family in four raises something: 7% each.
        raises=None if demo or raised >= 0.28 else RAISES[int(raised / 0.07)],
        raises_at=1 + int(dice("raises-at") * 4),
        quiet_after=None if demo or dice("quiet") >= 0.10 else int(dice("quiet-after") * 4),
        unclear_at=None if demo or unclear >= 0.15 else 1 + int(dice("unclear-at") * 3),
        stubborn=not demo and unclear < 0.05,
        persists=dice("persists") < 0.4,
        afterwards=None if demo else pick("afterwards", (None, None, "thanks", "new_start")),
        picks=1 if dice("picks") < 0.6 else 2,
        reply_delay=60 + (DEMO_REPLY_SECONDS if demo else 840) * dice("delay"),
    )


def says(who: Habits, turn: int, *, today: date, first_day: date, kind: str | None = None,
         asked: str | None = None, again: bool = False) -> list[tuple[str, dict[str, Any]]]:
    """What this family sends on their nth turn: each message's words and what
    it means. Empty for silence.

    `kind`, `asked` and `again` describe the reply they are answering: what the
    front desk did, what it asked for, and whether it said "sorry, once more".
    `first_day` is the day they first wrote; their start date counts from it.
    """
    language = who.language

    def message(words: str, **meant: Any) -> tuple[str, dict[str, Any]]:
        return (words[0].upper() + words[1:],
                {"turn": turn, "details": {}, "area": None, "time": None, "flags": [],
                 "raises": None, "language": language, **meant})

    def start(days: int) -> tuple[str, dict[str, Any]]:
        # Never a day that has already gone: a family that first wrote late at
        # night and answers after midnight means the new day.
        wanted = max(first_day + timedelta(days=days), today)
        ahead = (wanted - today).days
        words = (START_SAID[language][ahead] if ahead <= 2 else
                 DATE_SAID[language].format(day=wanted.day, month=MONTHS[wanted.month - 1]))
        return words, {"details": {"start": str(wanted)}}

    def fragment(detail: str) -> tuple[str, dict[str, Any]]:
        """The words for one detail, uncapitalised, and what they mean."""
        if detail == "hours":
            return HOURS_SAID[who.hours][language], {"details": {"hours": who.hours}}
        if detail == "area":
            place = who.area or ELSEWHERE[language]
            # A place nobody serves is carried as it was said: code looks for
            # it in the message before it believes "elsewhere" (spec 007).
            meant = {"area": who.area} if who.area else {"area": "elsewhere", "place": place}
            return AREA_SAID[language].format(area=place), meant
        if detail == "start":
            return start(who.start_days)
        if detail == "who":
            return WHO_SAID[who.who][language], {"details": {"who": who.who}}
        return (PREFERENCE_SAID[who.preference][language],
                {"details": {"preference": who.preference}})

    def answer(detail: str) -> tuple[str, dict[str, Any]]:
        words, meant = fragment(detail)
        return message(words, **meant)

    if who.quiet_after is not None and turn > who.quiet_after:
        return []
    if kind in ("not_served", "after_hand_over", "noted"):
        return []
    if kind == "hand_over":
        return [message(STILL_THERE[language])] if who.persists else []
    if who.raises is not None and turn == who.raises_at:
        # Emergency wording is caught by code from the words themselves; the
        # others are what a reader would flag.
        flags = [] if who.raises == "emergency" else [who.raises]
        return [message(RAISE_SAID[who.raises][language], raises=who.raises, flags=flags)]
    if kind == "book":
        if who.afterwards == "thanks":
            return [message(THANKS[language])]
        if who.afterwards == "new_start":
            words, meant = start(who.start_days + LATER_DAYS)
            return [message(words, **meant)]
        return []
    if turn == 0:
        if who.style == "all":
            parts = [fragment(detail) for detail in ("who", "hours", "start", "area")]
            details = {key: value for _, meant in parts
                       for key, value in meant.get("details", {}).items()}
            where = {key: value for key, value in parts[-1][1].items() if key != "details"}
            return [message(", ".join(words for words, _ in parts), details=details, **where)]
        if who.style == "pairs":
            return [answer("who"), answer("hours")]
        return [message(HELLO[language])]
    if who.unclear_at is not None and (
        turn == who.unclear_at or (again and who.stubborn and turn == who.unclear_at + 1)
    ):
        return [message(UNCLEAR[language])]
    if kind == "offer":
        return [message(PICK_SAID[who.picks][language], time=who.picks)]
    if kind == "ask" and asked in (*NEEDED, "preference"):
        said = [answer(asked)]
        following = NEEDED.index(asked) + 1 if asked in NEEDED else len(NEEDED)
        if who.style == "pairs" and following < len(NEEDED):
            said.append(answer(NEEDED[following]))
        return said
    return []


def meaning(meant: Sequence[Mapping[str, Any]], context: dict[str, Any],
            bodies: list[str]) -> EnquiryForm:
    """What a batch of simulated messages means, as a checked form. It is held
    to the same rule as a reader's answer: only values code knows are kept,
    and a place nobody serves has to be in the messages themselves."""
    areas = context.get("areas", [])
    form: dict[str, Any] = {}
    flags: list[Any] = []
    for one in meant:
        details = one.get("details")
        form.update(details if isinstance(details, dict) else {})
        area = one.get("area")
        if area is not None:
            # A reader gives an area as its number on the list it was shown.
            form["area"] = areas.index(area) + 1 if area in areas else "elsewhere"
            form["place"] = one.get("place")
        if one.get("time") is not None:
            form["time"] = one["time"]
        flags += one.get("flags") if isinstance(one.get("flags"), list) else []
        form["language"] = one.get("language")
    return check_form({**form, "flags": flags}, context, bodies)


def told(meant: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The details a family gave over all its messages, the last word on each.
    This is what its enquiry should hold at the end."""
    details: dict[str, str] = {}
    for one in meant:
        details.update(one.get("details") or {})
        if one.get("area") not in (None, "elsewhere"):
            details["area"] = one["area"]
    return details


# --- adding families --------------------------------------------------------------


async def add(conn: AsyncConnection, tenant_id: UUID, settings: Mapping[str, Any], count: int,
              *, within_seconds: float) -> None:
    """Add families to a scenario. Each first writes at a moment drawn from the
    seed, some time in the next `within_seconds`."""
    seed = settings.get("sim_seed", 0)
    for number in range(count):
        phone = f"+91 00000 9{number:04d}"
        person = await enquiries.new_enquirer(
            conn, tenant_id, phone=phone, language=habits(settings, phone).language,
            made_by="simulator",
        )
        await jobs.enqueue(
            conn, tenant_id, "sim_family", {"person_id": str(person.id), "turn": 0},
            delay_seconds=60 + roll(seed, phone, "family", "writes-at") * within_seconds,
        )


async def demo(conn: AsyncConnection, tenant_id: UUID):
    """The sandbox's "show me an enquiry" (section 3.10): one more family, who
    writes in now and answers each question. Raises `enquiries.TooMany` past
    the limit. Nothing is changed here but a new person and a timer: the
    family still only sends messages."""
    # Locked before counting, so a double click cannot make two with one number.
    await conn.execute(text("SELECT 1 FROM tenants WHERE id = :t FOR UPDATE"), {"t": tenant_id})
    made = (
        await conn.execute(text(
            "SELECT count(*) FROM people WHERE role = 'enquirer' AND attrs ->> 'made_by' = 'demo'"
        ))
    ).scalar_one()
    person = await enquiries.new_enquirer(conn, tenant_id, phone=f"+91 00000 8{made:04d}",
                                          made_by="demo")
    await events.record(
        conn, tenant_id, "demo.family_writes", subject_type="person", subject_id=str(person.id),
        reason="Demo: a new family writes in and answers each question",
        data={"person_id": str(person.id), "name": person.name},
    )
    await jobs.enqueue(conn, tenant_id, "sim_family", {"person_id": str(person.id), "turn": 0})
    return person


# --- the hook called by the front desk ---------------------------------------------


async def on_reply(conn: AsyncConnection, tenant_id: UUID, person_id: UUID, *, kind: str,
                   asked: str | None, again: bool, message_id: int | None) -> None:
    """The front desk has just replied to this person. If they are a simulated
    family, they will answer in a while."""
    if message_id is None:
        return  # nothing new was said to them
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("simulate_replies"):
        return
    person = (
        await conn.execute(
            text(
                """
                SELECT p.phone, p.attrs ->> 'made_by' AS made_by,
                       (SELECT max(CAST(m.sim ->> 'turn' AS integer)) FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.person_id = p.id AND m.direction = 'in'
                          AND m.sim ? 'turn') AS turn
                FROM people p WHERE p.id = :p
                """
            ),
            {"p": person_id},
        )
    ).one()
    if person.made_by not in SIMULATED:
        return
    turn = (person.turn if person.turn is not None else -1) + 1
    delay = habits(settings, person.phone, demo=person.made_by == "demo").reply_delay
    if settings.get("sim_faults"):
        # Whole minutes, so several replies land at the same instant, and some
        # families answer long after the time they were offered has gone.
        delay = round(delay / 60) * 60
        if roll(settings.get("sim_seed", 0), person.phone, "family", turn, "late") < 0.1:
            delay *= 6
    await jobs.enqueue(
        conn, tenant_id, "sim_family",
        {"person_id": str(person_id), "turn": turn, "kind": kind, "asked": asked,
         "again": again, "after": message_id},
        delay_seconds=delay,
    )


# --- the job ------------------------------------------------------------------------


async def act(conn: AsyncConnection, job: Job) -> None:
    """A simulated family writes: their first message, or an answer."""
    person_id = UUID(job.payload["person_id"])
    person = (
        await conn.execute(
            text(
                """
                SELECT p.phone, p.attrs ->> 'made_by' AS made_by,
                       EXISTS (SELECT 1 FROM conversations c
                               WHERE c.person_id = p.id AND c.channel = 'web') AS human,
                       (SELECT min(m.occurred_at) FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.person_id = p.id AND m.direction = 'in') AS first_wrote,
                       t.timezone, tenant_now(t.id) AS now
                FROM people p JOIN tenants t ON t.id = p.tenant_id WHERE p.id = :p
                """
            ),
            {"p": person_id},
        )
    ).first()
    if person is None or person.made_by not in SIMULATED:
        return
    if person.human:
        return  # a visitor is writing as this family; stay out of the way
    after = job.payload.get("after")
    if after is not None:
        # People answer the last thing they were told. If something newer has
        # been said since this answer was due, that message has its own coming.
        newer = (
            await conn.execute(
                text("SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id "
                     "WHERE c.person_id = :p AND m.direction = 'out' AND m.id > :after LIMIT 1"),
                {"p": person_id, "after": after},
            )
        ).first()
        if newer is not None:
            return
    settings = await tenants.settings(conn, job.tenant_id)
    zone = ZoneInfo(person.timezone)
    turn = int(job.payload["turn"])
    said = says(
        habits(settings, person.phone, demo=person.made_by == "demo"), turn,
        today=person.now.astimezone(zone).date(),
        first_day=(person.first_wrote or person.now).astimezone(zone).date(),
        kind=job.payload.get("kind"), asked=job.payload.get("asked"),
        again=bool(job.payload.get("again")),
    )
    faults = bool(settings.get("sim_faults"))
    for part, (body, meant) in enumerate(said):
        message = gateway.Inbound(
            tenant_id=job.tenant_id, person_id=person_id, channel="sim",
            external_conversation_id=str(person_id),
            external_message_id=f"sim-family-{turn}-{part}", body=body, sim=meant,
        )
        await gateway.receive(conn, message)
        if faults and roll(settings.get("sim_seed", 0), person.phone, "family", turn, part,
                           "twice") < 0.2:
            await gateway.receive(conn, message)  # the channel delivers it twice
