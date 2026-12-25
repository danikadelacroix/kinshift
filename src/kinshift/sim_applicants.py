"""Simulated applicants (spec 008, section 3.10).

A sandbox has no real applicants, and a test run needs hundreds. This module
plays them. Each has fixed habits drawn from a seed and keyed on their phone
number: their five facts, the language they write in, whether they answer one
question at a time, two at once or everything in their first message, whether
their first answer to a situation is one word, whether one question gets a
"Ji?" from them, whether they send an identity number nobody asked for, and
whether they stop replying part-way.

Rule 10 holds here as for the simulated caregivers and families: an applicant
only ever sends messages, through the same gateway real messages use. It never
touches an application. It answers the question it was asked, the way a person
reads the last message on their phone and types a reply.

A simulated message carries what it means, so no reader is asked and a
simulated day costs nothing. That meaning is held to the same checks as a
reader's answer (`interpreter.check_applicant_form`). The identity number a
simulated applicant sends is in the words only, never in the meaning: it has
to be taken out at the door like anyone's (rule 40).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import applications, gateway, jobs, recruiter, tenants
from kinshift.applications import FACTS, SHIFTS, SITUATIONS
from kinshift.interpreter import ApplicantForm, check_applicant_form
from kinshift.jobs import Job
from kinshift.sim import roll

# Who the simulator answers for: applicants a scenario added.
SIMULATED = ("simulator",)
IDS = ("aadhaar", "phone", "pan")

# --- what they say ---------------------------------------------------------------
#
# Fragments, so an applicant who says everything at once can join them with
# commas. Every one of them is read by the keyword reader as what it means
# here; a test holds that true, because a visitor may write in the same chat as
# a simulated applicant, and then the words are read instead of the meaning.

HELLO = {
    "hinglish": "Namaste, mujhe caregiver ka kaam chahiye",
    "english": "Hello, I am looking for caregiver work",
    "hindi": "नमस्ते, मुझे केयरगिवर का काम चाहिए",
}
AND = {"hinglish": "aur", "english": "and", "hindi": "और"}
YEARS_SAID = {"hinglish": "{n} saal", "english": "{n} years", "hindi": "{n} साल"}
# Said unasked, the number needs to say what it is a number of.
YEARS_UNASKED = {"hinglish": "{years} ka anubhav hai", "english": "{years} of experience",
                 "hindi": "{years} का अनुभव है"}
NEW = {"hinglish": "fresher hoon", "english": "I am a fresher", "hindi": "फ्रेशर हूँ"}
# Asked, a skill is its number on the list in the question. Unasked, nobody
# has seen the list yet, so the skill is named.
SKILLS_UNASKED = {"hinglish": "{skills} ka kaam kiya hai", "english": "I have done {skills} care",
                  "hindi": "{skills} का काम किया है"}
NONE = {"hinglish": "koi nahi", "english": "none of these", "hindi": "कोई नहीं"}
AREAS_SAID = {"hinglish": "{areas} mein", "english": "in {areas}", "hindi": "{areas} में"}
SHIFT_SAID = {
    "day": {"hinglish": "din", "english": "daytime", "hindi": "दिन"},
    "night": {"hinglish": "raat", "english": "nights", "hindi": "रात"},
    "full": {"hinglish": "24 ghante", "english": "24 hours", "hindi": "24 घंटे"},
}
SHIFTS_SAID = {"hinglish": "{shifts} ki duty", "english": "{shifts}", "hindi": "{shifts} की ड्यूटी"}
PAY_SAID = {
    "month": {"hinglish": "{n} rupaye mahina", "english": "{n} rupees a month",
              "hindi": "{n} रुपये महीना"},
    "shift": {"hinglish": "{n} rupaye ek shift ka", "english": "{n} rupees a shift",
              "hindi": "{n} रुपये एक शिफ्ट का"},
}
# The two "what would you do if" answers. Nobody reads these: they are saved
# as the messages they are.
SITUATION_SAID = (
    {"hinglish": "Pehle dekhungi ki chot kahan lagi hai, unhe hilaungi nahi, phir family ko "
                 "call karungi",
     "english": "I would not move them, I would check where it hurts and then call the family",
     "hindi": "पहले देखूँगी कि चोट कहाँ लगी है, उन्हें हिलाऊँगी नहीं, फिर परिवार को फ़ोन करूँगी"},
    {"hinglish": "Unhe seedha bithaungi aur turant ambulance bulaungi, phir family ko bataungi",
     "english": "I would sit them upright, call an ambulance at once and then tell the family",
     "hindi": "उन्हें सीधा बिठाऊँगी और तुरंत एम्बुलेंस बुलाऊँगी, फिर परिवार को बताऊँगी"},
)
SHORT = {"hinglish": "Pata nahi", "english": "Not sure", "hindi": "पता नहीं"}
UNCLEAR = {"hinglish": "Ji?", "english": "Sorry?", "hindi": "जी?"}
AFTER = {"hinglish": "Kab tak call aayega?", "english": "When will I hear back?",
         "hindi": "कब तक फ़ोन आएगा?"}
# Invented, and plainly so: no real person's number looks like these.
ID_SAID = {
    "aadhaar": {"hinglish": "Mera Aadhaar number 0000 1111 2222 hai",
                "english": "My Aadhaar number is 0000 1111 2222",
                "hindi": "मेरा आधार नंबर 0000 1111 2222 है"},
    "phone": {"hinglish": "Mera doosra number 00000 12345 hai",
              "english": "My other number is 00000 12345",
              "hindi": "मेरा दूसरा नंबर 00000 12345 है"},
    "pan": {"hinglish": "Mera PAN ABCDE1234F hai", "english": "My PAN is ABCDE1234F",
            "hindi": "मेरा पैन ABCDE1234F है"},
}


@dataclass(frozen=True)
class Habits:
    language: str
    # Their five facts, in the shape an application saves them.
    experience: int
    skills: tuple[str, ...]  # keys, in the list's order; none of them is an answer too
    areas: tuple[str, ...]
    shifts: tuple[str, ...]
    pay: Mapping[str, Any]
    # How they say it: "each" answer alone, in "pairs", or "all" in the first message.
    style: str
    # Their first answer to the first situation is one or two words; if
    # `stubborn`, the second is too.
    short_first: bool
    stubborn: bool
    # The fact their first answer says nothing about; if `stubborn`, nor the second.
    unclear: str | None
    # The identity number they send nobody asked for, and on which of their turns.
    sends_id: str | None
    id_at: int
    # They stop answering after this turn.
    quiet_after: int | None
    # They write once more after being told the interview is done.
    asks_after: bool
    reply_delay: float

    @property
    def answers_everything(self) -> bool:
        """The applicants the measure is about (section 3.10): they answer
        every question, the second time of asking if not the first."""
        return self.quiet_after is None and not (
            self.stubborn and (self.short_first or self.unclear is not None))


def habits(settings: Mapping[str, Any], phone: str) -> Habits:
    """This applicant's habits. They depend only on the seed and the phone
    number, so the same seed gives the same applicants every time."""
    seed = settings.get("sim_seed", 0)
    facts = recruiter.facts_from(settings)

    def dice(what: str) -> float:
        return roll(seed, phone, "applicant", what)

    def pick[T](what: str, options: Sequence[T]) -> T:
        return options[min(int(dice(what) * len(options)), len(options) - 1)]

    def some(what: str, options: Sequence[str], share: float) -> tuple[str, ...]:
        return tuple(option for option in options if dice(f"{what}-{option}") < share)

    monthly, sent = dice("pay-per") < 0.6, dice("id")
    amount = (9000 + 1000 * int(dice("pay") * 17) if monthly
              else 500 + 100 * int(dice("pay") * 11))
    areas = some("area", facts.areas, 0.35)
    return Habits(
        language=pick("language", ("hinglish", "hinglish", "english", "hindi")),
        # Mostly a few years; about one in nine has never done this work.
        experience=int(dice("years") ** 1.5 * 26),
        skills=some("skill", [skill.key for skill in facts.skills], 0.45),
        areas=areas or ((pick("area", facts.areas),) if facts.areas else ()),
        shifts=some("shift", SHIFTS, 0.5) or (pick("shift", SHIFTS),),
        pay={"amount": amount, "per": "month" if monthly else "shift"},
        style=pick("style", ("each", "each", "pairs", "all")),
        short_first=dice("short") < 0.2,
        stubborn=dice("stubborn") < 0.35,
        unclear=None if dice("unclear") >= 0.2 else pick("unclear-what", FACTS),
        # About one in five sends a number: 7% each kind.
        sends_id=None if sent >= 0.21 else IDS[int(sent / 0.07)],
        id_at=1 + int(dice("id-at") * 3),
        quiet_after=None if dice("quiet") >= 0.12 else int(dice("quiet-after") * 6),
        asks_after=dice("after") < 0.3,
        reply_delay=60 + 840 * dice("delay"),
    )


def says(who: Habits, turn: int, settings: Mapping[str, Any], *, kind: str | None = None,
         asked: str | None = None, again: bool = False) -> list[tuple[str, dict[str, Any]]]:
    """What this applicant sends on their nth turn: each message's words and
    what it means. Empty for silence.

    `kind`, `asked` and `again` describe the reply they are answering: what the
    recruiter did, which question is open, and whether it was asked a second
    time. The agency's skills and areas come from `settings`.
    """
    language = who.language
    agency = recruiter.facts_from(settings)

    def message(words: str, **facts: Any) -> tuple[str, dict[str, Any]]:
        return (words[0].upper() + words[1:],
                {"turn": turn, "facts": facts, "language": language})

    def joined(items: Iterable[str]) -> str:
        items = list(items)
        if len(items) < 2:
            return "".join(items)
        return f"{', '.join(items[:-1])} {AND[language]} {items[-1]}"

    def fragment(fact: str, *, unasked: bool) -> tuple[str, dict[str, Any]] | None:
        """The words for one fact, uncapitalised, and what they mean. None for
        what nobody says before being asked: "none of the skills on your list"."""
        if fact == "experience":
            years = YEARS_SAID[language].format(n=who.experience)
            if language == "english" and who.experience == 1:
                years = "1 year"
            words = (NEW[language] if who.experience == 0 else
                     YEARS_UNASKED[language].format(years=years) if unasked else years)
            return words, {"experience": who.experience}
        if fact == "skills":
            mine = [(number, skill) for number, skill in enumerate(agency.skills, start=1)
                    if skill.key in who.skills]
            if not mine:
                return None if unasked else (NONE[language], {"skills": []})
            words = (SKILLS_UNASKED[language].format(
                         skills=joined(_word(skill.words, language) for _, skill in mine))
                     if unasked else joined(str(number) for number, _ in mine))
            return words, {"skills": [skill.key for _, skill in mine]}
        if fact == "areas":
            mine = [area for area in agency.areas if area in who.areas]
            if not mine:
                return None if unasked else (NONE[language], {"areas": []})
            return AREAS_SAID[language].format(areas=joined(mine)), {"areas": mine}
        if fact == "shifts":
            return (SHIFTS_SAID[language].format(
                        shifts=joined(SHIFT_SAID[shift][language] for shift in who.shifts)),
                    {"shifts": list(who.shifts)})
        return (PAY_SAID[who.pay["per"]][language].format(n=who.pay["amount"]),
                {"pay": dict(who.pay)})

    def and_the_number() -> list[tuple[str, dict[str, Any]]]:
        """A message of its own, nobody asked for. What it carries as its
        meaning never holds the number."""
        if who.sends_id is None or turn != who.id_at:
            return []
        return [(ID_SAID[who.sends_id][language],
                 {"turn": turn, "facts": {}, "language": language, "sends_id": who.sends_id})]

    if who.quiet_after is not None and turn > who.quiet_after:
        return []
    if kind == "finish":
        return [message(AFTER[language])] if who.asks_after else []
    if turn == 0:
        if who.style != "all":
            return [message(HELLO[language])]
        parts = [part for fact in FACTS if fact != who.unclear
                 and (part := fragment(fact, unasked=True)) is not None]
        return [message(", ".join(words for words, _ in parts),
                        **{fact: value for _, meant in parts for fact, value in meant.items()})]
    if kind != "ask" or asked is None:
        return []  # told a person has it now: nothing more to say
    if asked in SITUATIONS:
        short = who.short_first and asked == SITUATIONS[0] and (not again or who.stubborn)
        words = SHORT[language] if short else SITUATION_SAID[SITUATIONS.index(asked)][language]
        return [message(words), *and_the_number()]
    if asked == who.unclear and (not again or who.stubborn):
        return [message(UNCLEAR[language]), *and_the_number()]
    words, meant = fragment(asked, unasked=False)
    said = [message(words, **meant)]
    following = FACTS.index(asked) + 1
    if who.style == "pairs" and following < len(FACTS) and FACTS[following] != who.unclear:
        more = fragment(FACTS[following], unasked=True)
        if more is not None:
            said.append(message(more[0], **more[1]))
    return [*said, *and_the_number()]


def _word(words: Sequence[str], language: str) -> str:
    """The word for a skill in this language: the agency's own list of words
    that mean it, the first in the right script."""
    own = [word for word in words if word.isascii() != (language == "hindi")]
    return (own or list(words))[0]


def meaning(meant: Sequence[Mapping[str, Any]], context: dict[str, Any]) -> ApplicantForm:
    """What a batch of simulated messages means, as a checked form. It is held
    to the same rule as a reader's answer: only values code knows are kept. An
    answer once given stands, so the first word on each question is the one."""
    form: dict[str, Any] = {}
    for one in meant:
        facts = one.get("facts")
        facts = facts if isinstance(facts, dict) else {}
        if "experience" in facts:
            form.setdefault("years", facts["experience"])
        # A reader gives a skill or an area as its number on the list it was shown.
        for name, listed in (("skills", context.get("skill_keys", [])),
                             ("areas", context.get("areas", []))):
            said = facts.get(name)
            if said == []:
                form.setdefault(name, "none")
            elif isinstance(said, list):
                form.setdefault(name, [listed.index(item) + 1 for item in said if item in listed])
        for name in ("shifts", "pay"):
            if name in facts:
                form.setdefault(name, facts[name])
        form["language"] = one.get("language")
    return check_applicant_form(form, context)


def told(meant: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The facts an applicant gave over all their messages, the first word on
    each. This is what their application should hold at the end."""
    facts: dict[str, Any] = {}
    for one in meant:
        for question, value in (one.get("facts") or {}).items():
            facts.setdefault(question, value)
    return facts


# --- adding applicants ------------------------------------------------------------


async def add(conn: AsyncConnection, tenant_id: UUID, settings: Mapping[str, Any], count: int,
              *, within_seconds: float) -> None:
    """Add applicants to a scenario. Each first writes at a moment drawn from
    the seed, some time in the next `within_seconds`."""
    seed = settings.get("sim_seed", 0)
    for number in range(count):
        phone = f"+91 00000 7{number:04d}"
        person = await applications.new_applicant(
            conn, tenant_id, phone=phone, language=habits(settings, phone).language,
            made_by="simulator",
        )
        await jobs.enqueue(
            conn, tenant_id, "sim_applicant", {"person_id": str(person.id), "turn": 0},
            delay_seconds=60 + roll(seed, phone, "applicant", "writes-at") * within_seconds,
        )


# --- the hook called by the recruiter ----------------------------------------------


async def on_reply(conn: AsyncConnection, tenant_id: UUID, person_id: UUID, *, kind: str,
                   asked: str | None, again: bool, message_id: int | None) -> None:
    """The recruiter has just replied to this person. If they are a simulated
    applicant, they will answer in a while."""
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
    delay = habits(settings, person.phone).reply_delay
    if settings.get("sim_faults"):
        # Whole minutes, so several replies land at the same instant, and some
        # applicants answer hours after they were asked.
        delay = round(delay / 60) * 60
        if roll(settings.get("sim_seed", 0), person.phone, "applicant", turn, "late") < 0.1:
            delay *= 6
    await jobs.enqueue(
        conn, tenant_id, "sim_applicant",
        {"person_id": str(person_id), "turn": turn, "kind": kind, "asked": asked,
         "again": again, "after": message_id},
        delay_seconds=delay,
    )


# --- the job ------------------------------------------------------------------------


async def act(conn: AsyncConnection, job: Job) -> None:
    """A simulated applicant writes: their first message, or an answer."""
    person_id = UUID(job.payload["person_id"])
    person = (
        await conn.execute(
            text(
                """
                SELECT p.phone, p.attrs ->> 'made_by' AS made_by,
                       EXISTS (SELECT 1 FROM conversations c
                               WHERE c.person_id = p.id AND c.channel = 'web') AS human
                FROM people p WHERE p.id = :p AND p.role = 'applicant'
                """
            ),
            {"p": person_id},
        )
    ).first()
    if person is None or person.made_by not in SIMULATED:
        return
    if person.human:
        return  # a visitor is writing as this applicant; stay out of the way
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
    turn = int(job.payload["turn"])
    said = says(habits(settings, person.phone), turn, settings, kind=job.payload.get("kind"),
                asked=job.payload.get("asked"), again=bool(job.payload.get("again")))
    faults = bool(settings.get("sim_faults"))
    for part, (body, meant) in enumerate(said):
        message = gateway.Inbound(
            tenant_id=job.tenant_id, person_id=person_id, channel="sim",
            external_conversation_id=str(person_id),
            external_message_id=f"sim-applicant-{turn}-{part}", body=body, sim=meant,
        )
        await gateway.receive(conn, message)
        if faults and roll(settings.get("sim_seed", 0), person.phone, "applicant", turn, part,
                           "twice") < 0.2:
            await gateway.receive(conn, message)  # the channel delivers it twice
