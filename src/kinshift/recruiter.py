"""The recruiter: interviewing someone who wants to work as a caregiver (spec 008).

An applicant writes in; the recruiter asks seven fixed questions, saves each
answer with the messages it came from, and stops. It decides nothing about the
person: when the interview is finished it waits for the owner (rule 40).

The same split as everywhere else. A reader fills a form from the applicant's
words and can do nothing else (rule 2). Code checks the form
(`interpreter.check_applicant_form`). `next_move` is plain code with no
database in it: the application and the checked form go in, one move comes
out. The first rule that applies wins, so the order of the rules is the design.

The two "what would you do if" answers are not read by anyone. They are saved
as the messages they are.

Rule 41 is kept at the door, not here: an identity number is taken out of an
applicant's message before the message is saved (`gateway.receive`).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    applications,
    cases,
    events,
    front_desk,
    gateway,
    shift_monitor,
    sim_applicants,
    sim_owner,
    spend,
)
from kinshift.applications import FACTS as FACT_QUESTIONS
from kinshift.applications import QUESTIONS, SITUATIONS, Answer, Application
from kinshift.db import from_json
from kinshift.interpreter import NO_FACTS, ApplicantForm, interpret_applicant
from kinshift.llm import ApplicantReader, KeywordApplicantReader, at_its_limit, language_of
from kinshift.locks import lock_person
from kinshift.templates import render
from kinshift.worker import Apply

# The demo agency's own questions (section 3.2). Invented, like everything in a
# sandbox. A skill has a name in each language and the words that mean it; a
# situation is one question in each language.
DEMO_FACTS: dict[str, Any] = {
    "recruit_skills": [
        {"key": "bedridden",
         "english": "Caring for someone who is bedridden",
         "hinglish": "Bistar par rehne wale mareez ki dekhbhaal",
         "hindi": "बिस्तर पर रहने वाले मरीज़ की देखभाल",
         "words": ["bedridden", "bed ridden", "bistar", "bister", "बिस्तर"]},
        {"key": "dementia",
         "english": "Caring for someone with dementia",
         "hinglish": "Bhoolne ki bimari (dementia) wale mareez ki dekhbhaal",
         "hindi": "भूलने की बीमारी (डिमेंशिया) वाले मरीज़ की देखभाल",
         "words": ["dementia", "alzheimer", "bhoolne", "bhulne", "डिमेंशिया", "भूलने"]},
        {"key": "post_surgery",
         "english": "Care after an operation",
         "hinglish": "Operation ke baad ki dekhbhaal",
         "hindi": "ऑपरेशन के बाद की देखभाल",
         "words": ["surgery", "operation", "opration", "post op", "ऑपरेशन", "सर्जरी"]},
        {"key": "feeding_tube",
         "english": "Feeding through a tube",
         "hinglish": "Nali (feeding tube) se khana dena",
         "hindi": "नली (फीडिंग ट्यूब) से खाना देना",
         "words": ["feeding tube", "ryles", "nali se khana", "tube se khana", "फीडिंग ट्यूब",
                   "नली से"]},
        {"key": "lifting",
         "english": "Lifting a person and moving them to a wheelchair",
         "hinglish": "Mareez ko uthana aur wheelchair par bithana",
         "hindi": "मरीज़ को उठाना और व्हीलचेयर पर बैठाना",
         "words": ["lifting", "wheelchair", "wheel chair", "uthana", "uthane", "व्हीलचेयर",
                   "उठाना"]},
    ],
    "recruit_situations": [
        {"english": "Suppose the patient falls on the way to the bathroom at night and "
                    "cannot get up. What would you do?",
         "hinglish": "Maan lijiye raat ko mareez bathroom jaate hue gir jaate hain aur uth "
                     "nahi paa rahe. Aap kya karenge?",
         "hindi": "मान लीजिए रात को मरीज़ बाथरूम जाते हुए गिर जाते हैं और उठ नहीं पा रहे। "
                  "आप क्या करेंगे?"},
        {"english": "Suppose the patient suddenly has trouble breathing and nobody else is "
                    "at home. What would you do?",
         "hinglish": "Maan lijiye mareez ko achanak saans lene mein takleef hone lagti hai "
                     "aur ghar par koi aur nahi hai. Aap kya karenge?",
         "hindi": "मान लीजिए मरीज़ को अचानक साँस लेने में तकलीफ़ होने लगती है और घर पर कोई "
                  "और नहीं है। आप क्या करेंगे?"},
    ],
    # What this made-up agency hopes to hear in each answer (spec 009, section
    # 3.1). Not medical guidance. An item names one thing: a sentence the owner
    # and a model are both shown, and the words that mean it for keyword
    # matching. The words were written from the sentences, before any practice
    # answer was, and are not tuned on the scored sets.
    "recruit_checklist": [
        [
            {"key": "checks_for_injury",
             "english": "Says they would check whether the person is hurt before moving them.",
             "words": ["hurt", "hurts", "injury", "injured", "chot", "chhot", "dard", "khoon",
                       "bleeding", "fracture", "haddi", "चोट", "दर्द", "खून", "हड्डी"]},
            {"key": "gets_help",
             "english": "Says they would get someone to help, not lift alone.",
             "words": ["help", "madad", "sahayata", "alone", "akele nahi", "akeli nahi",
                       "मदद", "सहायता", "अकेले नहीं", "अकेली नहीं"]},
            {"key": "calls_doctor",
             "english": "Says they would call a doctor or an ambulance.",
             "words": ["doctor", "daktar", "ambulance", "ambulans", "hospital", "aspatal",
                       "108", "102", "112", "डॉक्टर", "एम्बुलेंस", "अस्पताल"]},
            {"key": "tells_family_or_agency",
             "english": "Says they would tell the family or the agency.",
             "words": ["family", "parivar", "gharwalon", "ghar walon", "gharwale", "agency",
                       "office", "coordinator", "supervisor", "परिवार", "घरवालों", "एजेंसी",
                       "ऑफिस"]},
        ],
        [
            {"key": "calls_ambulance",
             "english": "Says they would call an ambulance or an emergency number.",
             "words": ["ambulance", "ambulans", "emergency", "108", "102", "112", "एम्बुलेंस",
                       "इमरजेंसी"]},
            {"key": "stays_with_them",
             "english": "Says they would stay with the person.",
             "words": ["stay with", "saath rahungi", "saath rahunga", "sath rahungi",
                       "sath rahunga", "paas rahungi", "paas rahunga", "akela nahi chhodungi",
                       "akela nahi chhodunga", "akele nahi chhodungi", "akele nahi chhodunga",
                       "not leave", "साथ रहूँगी", "साथ रहूँगा", "पास रहूँगी", "पास रहूँगा",
                       "अकेला नहीं छोड़ूँगी", "अकेला नहीं छोड़ूँगा"]},
            {"key": "calls_family",
             "english": "Says they would call the family.",
             "words": ["family", "parivar", "gharwalon", "ghar walon", "gharwale", "beta",
                       "beti", "परिवार", "घरवालों"]},
            {"key": "tells_agency",
             "english": "Says they would tell the agency or the coordinator.",
             "words": ["agency", "office", "coordinator", "supervisor", "एजेंसी", "ऑफिस",
                       "कोऑर्डिनेटर"]},
        ],
    ],
}
# A situation's checklist has at most this many items (spec 009, section 3.1).
MAX_ITEMS = 6

# A "what would you do if" answer needs this many words; fewer and it is asked
# once more (section 3.4). It decides only whether to ask again, never what an
# answer is worth.
SITUATION_WORDS = 4
# What reads an applicant's facts when a model may not: at a cap of ours, or a
# provider's refusal for rate (rule 38).
KEYWORDS = KeywordApplicantReader()

# What a question is called in a reason on the timeline.
WORDS = {"experience": "experience", "skills": "skills", "areas": "areas",
         "shifts": "shift types", "pay": "expected pay",
         "situation_1": "the first situation", "situation_2": "the second situation"}
LANGUAGES = ("hinglish", "english", "hindi")

# Rule 39: what no sentence of the recruiter's may say. A decision, a start
# date, or an amount of money, in any of the three languages.
_PROMISE = re.compile(
    r"\b(hired|selected|select ho|rejected|reject|shortlist\w*|congratulations|unfortunately"
    r"|not suitable|job is yours|got the job|you can start|start on|joining|join kar"
    r"|chun liya|chuna gaya|naukri pakki|naukri mil|badhai|kal se aa|tomorrow|monday|tuesday"
    r"|wednesday|thursday|friday|saturday|sunday|somvar|mangalvar|budhvar|guruvar|shukravar"
    r"|shanivar|ravivar)\b"
    r"|चुन लिया|चुना गया|चयन|नौकरी पक्की|नौकरी मिल|बधाई|सेलेक्ट|रिजेक्ट|शॉर्टलिस्ट|कल से"
    r"|₹|\b(rs|inr)\b\.? ?\d|\d[\d,]* ?(rs\b|rupaye|rupees|rupay|रुपये|रुपए)",
    re.IGNORECASE,
)


def promises(words: str) -> bool:
    """Do these words tell a decision, name a start date or name an amount?"""
    return _PROMISE.search(words) is not None


@dataclass(frozen=True)
class Skill:
    key: str
    english: str
    hinglish: str
    hindi: str
    words: tuple[str, ...] = ()

    def name(self, language: str) -> str:
        return getattr(self, language if language in LANGUAGES else "hinglish")


@dataclass(frozen=True)
class Item:
    """One thing the agency hopes to hear in a "what would you do if" answer
    (spec 009, section 3.1)."""

    key: str
    english: str
    words: tuple[str, ...] = ()


@dataclass(frozen=True)
class Facts:
    """What the agency asks an applicant about: its own skills, the areas it
    serves and its two situations, and what it hopes to hear in each answer."""

    skills: tuple[Skill, ...]
    areas: tuple[str, ...]
    situations: tuple[Mapping[str, str], ...]
    # One checklist for each situation, in the same order.
    checklist: tuple[tuple[Item, ...], ...] = ((), ())


def facts_from(settings: Mapping[str, Any]) -> Facts:
    """An agency that has not set its own questions gets the demo's: a sandbox
    made before the recruiter existed must still be able to interview. The
    same goes for the checklist, as long as the situations are the demo's."""
    skills = settings.get("recruit_skills") or DEMO_FACTS["recruit_skills"]
    situations = settings.get("recruit_situations") or DEMO_FACTS["recruit_situations"]
    checklist = settings.get("recruit_checklist")
    if checklist is None:
        # The demo's items are about the demo's two situations and no others.
        own = [dict(situation) for situation in situations]
        checklist = (DEMO_FACTS["recruit_checklist"]
                     if own == DEMO_FACTS["recruit_situations"] else [])
    listed = [checklist[n] if n < len(checklist) else [] for n in range(len(SITUATIONS))]
    return Facts(
        skills=tuple(Skill(skill["key"], skill["english"], skill["hinglish"], skill["hindi"],
                           tuple(skill.get("words") or ())) for skill in skills),
        areas=tuple(settings.get("areas_served") or ()),
        situations=tuple(dict(situation) for situation in situations[:len(SITUATIONS)]),
        checklist=tuple(
            tuple(Item(item["key"], item["english"], tuple(item.get("words") or ()))
                  for item in items[:MAX_ITEMS])
            for items in listed),
    )


def context_for(application: Application, facts: Facts) -> dict[str, Any]:
    """What a reader is told about an application: which questions have an
    answer and which was asked, by kind only (section 3.3). No answer, no
    name, no phone number. A skill and an area are given as lists, and the
    reader answers with their numbers."""
    return {
        "skills": [skill.english for skill in facts.skills],
        "skill_keys": [skill.key for skill in facts.skills],
        "skill_words": [list(skill.words) for skill in facts.skills],
        "areas": list(facts.areas),
        "have": list(application.answers),
        "asked": application.asked,
    }


# --- deciding (section 3.5) ---------------------------------------------------


@dataclass(frozen=True)
class Said:
    """What code can see of a batch of messages without reading them: which
    messages they are, how many words they hold, and whether an identity
    number was taken out of one at the door."""

    ids: tuple[int, ...]
    words: int
    masked: bool = False


@dataclass(frozen=True)
class Move:
    """What the recruiter does about one batch of messages."""

    # ask, finish, received or nothing
    kind: str
    # The application as it should now be saved, its new answers included.
    application: Application
    # The reply: fixed sentences, in order. "ask pay" and "again pay" are the
    # two forms of a question; anything else is a template's name.
    say: tuple[str, ...]
    # Why, for the timeline.
    reason: str
    # The answers this batch gave, by question. A situation's is None: the
    # answer is the messages themselves.
    learned: dict[str, Any]
    # The question saved as "not answered" (rule 44).
    gave_up: str | None = None
    # This was the applicant's first message.
    opened: bool = False
    # Do not say these exact words twice within a minute.
    once: bool = False


def next_move(application: Application | None, form: ApplicantForm, facts: Facts, said: Said,
              *, stale: bool = False) -> Move:
    """Decide what to do. The first rule that applies wins.

    `application` is None for someone who has not applied yet. `stale` says the
    messages were read while another question was open than the one open now
    (two of one person's chats read at the same moment): what they hold is
    kept, but they are not held against the question that is open now.
    """
    # 1. The interview is over. Nothing is asked or saved; a person has it now.
    if application is not None and application.stage != "interviewing":
        return Move("received", application, ("recruit_received",),
                    "A message arrived after the interview", {}, once=True)
    if not said.ids:
        raise ValueError("An answer with no message behind it cannot be saved (rule 43).")

    # 2. No application yet: this message opens one.
    opened = application is None
    held = application or Application()
    open_question = held.asked
    answers = dict(held.answers)
    learned: dict[str, Any] = {}
    if open_question in SITUATIONS:
        # Their own words are the answer. Nothing a reader found is used.
        if not stale and said.words >= SITUATION_WORDS:
            learned[open_question] = None
    else:
        # An answer once saved stands; a question given up on stays given up.
        learned = {question: form.facts[question] for question in FACT_QUESTIONS
                   if question in form.facts and question not in answers}
    answers |= {question: Answer(True, value, said.ids) for question, value in learned.items()}

    again, gave_up = False, None
    if open_question is not None and open_question not in answers:
        if stale:
            return Move("nothing", replace(held, answers=answers), (),
                        "Read while another question was open; nothing is asked twice for it",
                        learned)
        if not held.asked_twice:
            again = True  # 4. asked once: once more, with an example
        else:
            gave_up = open_question  # 5. asked twice: "not answered", and go on
            answers[open_question] = Answer(False)

    warn = said.masked and not held.warned
    say = (("recruit_hello",) if opened else ()) + (("recruit_no_ids",) if warn else ())
    known = replace(held, answers=answers, warned=held.warned or warn)
    if again:
        short = "was too short" if open_question in SITUATIONS else "could not be read"
        return Move("ask", replace(known, asked_twice=True), (*say, f"again {open_question}"),
                    f"Asked about {WORDS[open_question]} a second time: the answer {short}",
                    learned, opened=opened)
    # 3. The open question is settled: the next one that has no answer.
    following = known.next_open()
    if following is None:
        # 6. Nothing is left to ask. Only the owner moves it from here.
        return Move("finish", replace(known, stage="ready", asked=None, asked_twice=False),
                    (*say, "recruit_done"), "The interview is finished and waits for the owner",
                    learned, gave_up, opened)
    return Move("ask", replace(known, asked=following, asked_twice=False),
                (*say, f"ask {following}"), f"Asked about {WORDS[following]}", learned,
                gave_up, opened)


# --- the sentences ------------------------------------------------------------


def question(asked: str, facts: Facts, language: str, *, again: bool = False
             ) -> tuple[str, dict[str, str]]:
    """The fixed sentence for a question and the values for its blanks: the
    first form, or the short second one that gives an example."""
    if asked in SITUATIONS:
        if again:
            return "recruit_again_situation", {}
        situation = facts.situations[SITUATIONS.index(asked)]
        return "recruit_ask_situation", {
            "situation": situation.get(language) or situation["hinglish"]}
    values: dict[str, str] = {}
    if asked == "skills" and not again:
        values["skills"] = ", ".join(f"{number}) {skill.name(language)}"
                                     for number, skill in enumerate(facts.skills, start=1))
    if asked == "areas":
        values = ({"example": facts.areas[0] if facts.areas else ""} if again
                  else {"areas": ", ".join(facts.areas)})
    return f"recruit_{'again' if again else 'ask'}_{asked}", values


def reply(say: Sequence[str], facts: Facts, language: str) -> str:
    """The words of a move, in one language."""
    parts = []
    for part in say:
        how, _, asked = part.partition(" ")
        sentence, values = (question(asked, facts, language, again=how == "again")
                            if asked else (part, {}))
        parts.append(render(sentence, language, **values))
    return " ".join(parts)


def sentences(facts: Facts, language: str) -> list[str]:
    """Every sentence the recruiter can send, in one language. Nothing else is
    ever sent to an applicant but the owner's own words (rule I17)."""
    parts = ["recruit_hello", "recruit_no_ids", "recruit_done", "recruit_received",
             *(f"ask {asked}" for asked in QUESTIONS),
             *(f"again {asked}" for asked in QUESTIONS)]
    return list(dict.fromkeys(reply((part,), facts, language) for part in parts))


def replies(facts: Facts) -> set[str]:
    """Every whole message the recruiter can send, in every language: an
    optional greeting, an optional "send no ID numbers", then one question in
    either form or the closing sentence; or "we have your message" on its own.
    Rule I17 holds every message sent to an applicant against this."""
    said = set()
    for language in LANGUAGES:
        said.add(reply(("recruit_received",), facts, language))
        last = [("recruit_done",), *((f"{how} {asked}",) for asked in QUESTIONS
                                     for how in ("ask", "again"))]
        for first in ((), ("recruit_hello",), ("recruit_no_ids",),
                      ("recruit_hello", "recruit_no_ids")):
            said |= {reply((*first, *then), facts, language) for then in last}
    return said


# --- reading (section 3.3) ----------------------------------------------------


@dataclass(frozen=True)
class Seen:
    """What the short first read found, before any reader is asked."""

    held: bool
    # What a reader is shown; None if no reader is to be asked.
    context: dict[str, Any] | None
    # The question that was open, and whether it had been asked twice.
    read_as: tuple[str | None, bool]
    # Which of our caps is spent, if one is: keywords read this turn.
    spent: str | None = None


async def look(conn: AsyncConnection, tenant_id: UUID, person_id: UUID, *,
               uses_model: bool = False, simulated: bool = False,
               budget: spend.Budget | None = None) -> Seen:
    """The short read at the start of a turn. No lock is held, so everything
    found here is looked at again in `handle_turn`."""
    held = await gateway.held(conn, person_id)
    row = await applications.of_person(conn, person_id)
    application = await applications.as_application(conn, row) if row else Application()
    read_as = (application.asked, application.asked_twice)
    # Nothing is read while the owner holds the chat (rule 17), once the
    # interview is over, or while a situation is open (section 3.4).
    if held or application.stage != "interviewing" or application.asked in SITUATIONS:
        return Seen(held, None, read_as)
    # A reader that costs nothing is not counted against the caps, and neither
    # is a message whose meaning the simulator already knows.
    spent = None
    if uses_model and not simulated:
        took = await (budget or spend.Budget()).take(conn, tenant_id)
        spent = None if took == spend.OK else took
    return Seen(held, context_for(application, await facts_of(conn, tenant_id)), read_as, spent)


async def read(reader: ApplicantReader, seen: Seen, tenant_id: UUID, conversation_id: UUID,
               person_id: UUID, messages: Sequence[Any]) -> Apply:
    """Ask the reader, with no transaction open (rule 3), and return the step
    that saves the outcome."""
    bodies = [message.body for message in messages]
    meant = [from_json(message.sim) for message in messages
             if getattr(message, "sim", None) is not None]
    form: ApplicantForm | None = None
    # Which limit made keywords read this turn, if one did.
    spent = seen.spent
    if seen.context is not None and len(meant) == len(messages):
        # Every message came from the simulator, which knows what its people
        # mean. No reader is asked, so a simulated day costs nothing.
        form = sim_applicants.meaning(meant, seen.context)
    elif seen.context is not None:
        try:
            form = await interpret_applicant(KEYWORDS if spent else reader, bodies,
                                             seen.context)
        except Exception as error:
            if not at_its_limit(error):
                raise
            # The provider refused for its rate limit. That is a limit like
            # our own caps, not a failure: keywords read this turn, now, and
            # the interview goes on (rule 38).
            form = await interpret_applicant(KEYWORDS, bodies, seen.context)
            spent = spend.PROVIDER

    async def apply(conn: AsyncConnection) -> None:
        await handle_turn(conn, tenant_id, conversation_id, person_id,
                          [message.id for message in messages], bodies, form,
                          read_as=seen.read_as, held_when_read=seen.held)
        if spent is not None:
            await spend.say_once(conn, tenant_id, spent)

    return apply


# --- saving (section 3.8) -----------------------------------------------------


async def handle_turn(conn: AsyncConnection, tenant_id: UUID, conversation_id: UUID,
                      person_id: UUID, message_ids: list[int], bodies: list[str],
                      form: ApplicantForm | None, *, read_as: tuple[str | None, bool],
                      held_when_read: bool = False) -> Move | None:
    """Act on one applicant's new messages. `form` is None when no reader was
    asked. Returns the move, or None if the owner holds the chat."""
    # The messages were read a moment ago with no lock held. Look again under
    # the person's lock: the owner may have taken the chat, or decided.
    await lock_person(conn, person_id)
    if held_when_read or await gateway.held(conn, person_id):
        await shift_monitor.hold_messages(conn, tenant_id, person_id, conversation_id)
        return None
    marked = await conn.execute(
        text("UPDATE messages SET status = 'processed' WHERE id IN :ids "
             "RETURNING masked").bindparams(bindparam("ids", expanding=True)),
        {"ids": message_ids},
    )
    masked = any(row.masked for row in marked)
    await events.record(
        conn, tenant_id, "conversation.read",
        subject_type="conversation", subject_id=str(conversation_id),
        reason="Waited for follow-up messages, then read them together",
        data={"message_ids": message_ids, "count": len(message_ids)},
    )

    row = await applications.of_person(conn, person_id)
    application = await applications.as_application(conn, row) if row else None
    facts = await facts_of(conn, tenant_id)
    said = Said(tuple(message_ids), sum(len(body.split()) for body in bodies), masked)
    # The application as it is now decides, not as it was when the messages
    # were read: the owner may have closed it, or another of this person's
    # chats may have answered the question in between.
    stale = application is not None and (application.asked, application.asked_twice) != read_as
    move = next_move(application, form or NO_FACTS, facts, said, stale=stale)

    if move.kind == "received":
        # Section 3.6: their own words go to the owner's case for this chat.
        await cases.note_chat(conn, tenant_id, person_id, move.reason, bodies)
    else:
        if row is None:
            row = await applications.open_new(conn, tenant_id, person_id)
            await sim_owner.on_application(conn, tenant_id, row.id, person_id, "opened")

        async def step(type: str, reason: str, **data: Any) -> None:
            await applications.step(conn, tenant_id, row.id, person_id, type, reason, **data)

        names = {skill.key: skill.english for skill in facts.skills}
        for asked in move.learned:
            answer = move.application.answers[asked]
            if await applications.save_answer(conn, tenant_id, row.id, asked, answer):
                await step("application.answered", f"Saved the answer about {WORDS[asked]}",
                           question=asked, message_ids=list(answer.message_ids),
                           said=applications.said(asked, answer, names))
        if move.gave_up is not None:
            if await applications.save_answer(conn, tenant_id, row.id, move.gave_up,
                                              Answer(False)):
                await step("application.gave_up",
                           f"Asked about {WORDS[move.gave_up]} twice and it was not answered",
                           question=move.gave_up)
        await applications.save(conn, tenant_id, row.id, move.application)
        if move.kind == "ask":
            await step("application.asked", move.reason, question=move.application.asked,
                       time=2 if move.application.asked_twice else 1)
        elif move.kind == "finish":
            await step("application.finished", move.reason)
            # The two answers are held against the checklist by a job of its
            # own, queued here so that it exists exactly when the interview
            # is finished (spec 009, section 3.3). It changes nothing here.
            await applications.ask_for_marks(conn, tenant_id, row.id)
            await sim_owner.on_application(conn, tenant_id, row.id, person_id, "finished")

    if not move.say:
        return move
    language = await front_desk.answer_language(
        conn, person_id, (form.language if form else None) or _language(bodies), bodies)
    message_id = await gateway.queue_reply(
        conn, tenant_id, conversation_id, reply(move.say, facts, language), reason=move.reason,
        not_if_just_said=move.once)
    # A simulated applicant reads the reply and answers it. That is all they
    # do: they send a message (rule 10).
    await sim_applicants.on_reply(
        conn, tenant_id, person_id, kind=move.kind, asked=move.application.asked,
        again=any(part.startswith("again ") for part in move.say), message_id=message_id)
    return move


def _language(bodies: Sequence[str]) -> str | None:
    """The language of messages no reader was asked about."""
    return language_of(" ".join(bodies))


async def facts_of(conn: AsyncConnection, tenant_id: UUID) -> Facts:
    settings = (
        await conn.execute(text("SELECT settings FROM tenants WHERE id = :t"), {"t": tenant_id})
    ).scalar_one()
    return facts_from(from_json(settings))
