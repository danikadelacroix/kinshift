"""Simulated caregivers answer their reports, simulated families of clients
write in, and a simulated owner deals with care cases (spec 010, section 3.11).

Like every simulated person here, they only send messages, through the same
gateway real messages use, and each message carries what it means. Their dice
are keyed on phone numbers and shift times, never on a database id, so a seed
gives the same run every time. The simulated owner presses the owner's own
two buttons and is refused like any owner whose screen is out of date.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, gateway, jobs, owner, router, tenants
from kinshift.jobs import Job
from kinshift.locks import lock_person
from kinshift.reports import NO, WRITTEN, YES, Report
from kinshift.sim import person_key, roll, shift_key

MINUTE, HOUR = 60, 3600
NOTHING, ALL_FINE = "nothing", "all_fine"

SAY = {
    YES: {"hinglish": "Haan", "english": "Yes", "hindi": "हाँ"},
    NO: {"hinglish": "Nahi", "english": "No", "hindi": "नहीं"},
    NOTHING: {"hinglish": "?", "english": "?", "hindi": "?"},
    # A sandbox's caregivers answer the whole report in one message.
    ALL_FINE: {"hinglish": "Haan, sab theek raha", "english": "Yes, all fine",
               "hindi": "हाँ, सब ठीक रहा"},
}
# The words of a planted problem: fixed, because the case must carry words.
# Each is written to be caught as what it is planted as, and a test holds
# them to that in every language.
PLANTED = {
    "words": {"hinglish": "Aaj unke bete milne aaye the, der tak baithe rahe",
              "english": "His son came to visit today and stayed a long while",
              "hindi": "आज उनके बेटे मिलने आए थे, देर तक बैठे रहे"},
    "problem": {"hinglish": "Dopahar ko unhe chakkar aaya tha aur khana nahi khaya",
                "english": "He felt dizzy in the afternoon and did not eat his lunch",
                "hindi": "दोपहर को उन्हें चक्कर आया था और खाना नहीं खाया"},
    "emergency": {"hinglish": "Woh gir gaye hain aur behosh hain",
                  "english": "He has collapsed and is unconscious",
                  "hindi": "वो गिर गए हैं और बेहोश हैं"},
    "follow_up": {"hinglish": "Raat bhar unko neend nahi aayi thi",
                  "english": "He could not sleep all night",
                  "hindi": "रात भर उनको नींद नहीं आई थी"},
}

# How a simulated caregiver deals with a report, and how many do.
HABITS = (("answers", 0.40), ("late", 0.10), ("halfway", 0.08), ("never", 0.08),
          ("mumbles", 0.08), ("no_first", 0.07), ("no_second", 0.06), ("words_third", 0.06),
          ("problem_middle", 0.05), ("emergency", 0.02))
# The habits that plant a problem, and what is planted.
PLANTS = {"no_first": "no", "no_second": "no", "words_third": "words",
          "problem_middle": "problem", "emergency": "emergency"}
# While a question about a shift waits, or a message of theirs has not been
# read yet, a simulated caregiver puts the report off (section 3.3, rule 2).
# It also keeps a report message from moving the moment a shift reply is read.
LATER_SECONDS = 10 * MINUTE
MAX_LATER = 12


def habit(settings: Mapping[str, Any], who: str, which: str) -> str:
    """This caregiver's way with this visit's report."""
    if settings.get("sim_reliable"):
        return "fine"   # a sandbox: one message, all three answers
    pick = roll(settings.get("sim_seed", 0), who, which, "report-habit")
    for name, share in HABITS:
        if pick < share:
            return name
        pick -= share
    return HABITS[0][0]


def reply(way: str, asked: str, again: bool) -> tuple[str, str | None] | None:
    """What a caregiver with this habit answers to this asking: the answer and
    what is planted in it, or None for silence."""
    if way == "fine":
        return ALL_FINE, None
    if way == "demo":
        return WRITTEN, "problem"
    if way == "never" or (way == "halfway" and asked != "usual"):
        return None
    if way == "mumbles" and asked == "usual" and not again:
        return NOTHING, None
    planted = {"no_first": ("usual", NO, "no"), "no_second": ("tasks", NO, "no"),
               "words_third": ("more", WRITTEN, "words"),
               "problem_middle": ("tasks", WRITTEN, "problem"),
               "emergency": ("usual", WRITTEN, "emergency")}.get(way)
    if planted is not None and planted[0] == asked:
        return planted[1], planted[2]
    return (NO if asked == "more" else YES), None


def delay(settings: Mapping[str, Any], way: str, who: str, which: str, asked: str,
          again: bool) -> float:
    """How long they take to answer this asking."""
    pick = roll(settings.get("sim_seed", 0), who, which, asked, again, "report-delay")
    if way in ("fine", "demo"):
        return 2 * MINUTE + 3 * MINUTE * pick
    if way == "late":
        return HOUR + 2 * HOUR * pick
    return MINUTE + 19 * MINUTE * pick


def body(answer: str, planted: str | None, language: str) -> str:
    words = PLANTED[planted] if planted in PLANTED else SAY[answer]
    return words.get(language, words["hinglish"])


# --- the hook called by the coordinator ------------------------------------------


async def on_question(conn: AsyncConnection, tenant_id: UUID, report: Report, asked: str, *,
                      again: bool) -> None:
    """A report question was just asked. If its caregiver is simulated, decide
    whether they answer, and when. Does nothing for a real agency."""
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("simulate_replies"):
        return
    who = await person_key(conn, report.caregiver_id)
    which = await shift_key(conn, report.shift_id)
    way = await _way(conn, settings, report.shift_id, who, which)
    if reply(way, asked, again) is None:
        return
    await jobs.enqueue(
        conn, tenant_id, "sim_report",
        {"report_id": str(report.id), "asked": asked, "again": again, "later": 0},
        delay_seconds=delay(settings, way, who, which, asked, again),
    )


async def _way(conn: AsyncConnection, settings: Mapping[str, Any], shift_id: UUID, who: str,
               which: str) -> str:
    # The sandbox's demo names its visit by id: two steps are tied by an id.
    demo = (
        await conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM events WHERE type = 'demo.care_problem' "
                 "AND subject_id = :s)"),
            {"s": str(shift_id)},
        )
    ).scalar_one()
    return "demo" if demo else habit(settings, who, which)


async def act(conn: AsyncConnection, job: Job) -> None:
    """A simulated caregiver answers a report question, or writes once more
    after a problem. They only send a message."""
    tenant_id, payload = job.tenant_id, job.payload
    report_id = UUID(payload["report_id"])
    row = (
        await conn.execute(
            text("SELECT caregiver_id, shift_id FROM shift_reports WHERE id = :r"),
            {"r": report_id},
        )
    ).first()
    if row is None:
        return
    await lock_person(conn, row.caregiver_id)
    person = (
        await conn.execute(
            text(
                """
                SELECT p.language,
                       EXISTS (SELECT 1 FROM conversations c
                               WHERE c.person_id = p.id AND c.channel = 'web') AS human,
                       EXISTS (SELECT 1 FROM messages m
                               JOIN conversations c ON c.id = m.conversation_id
                               WHERE c.person_id = p.id AND m.direction = 'in'
                                 AND m.status = 'received') AS unread
                FROM people p WHERE p.id = :p
                """
            ),
            {"p": row.caregiver_id},
        )
    ).one()
    if person.human:
        return  # a visitor is playing this person; stay out of the way
    state = (
        await conn.execute(
            text("SELECT r.state, r.asked, r.asked_twice, COALESCE(k.status = 'open', false) "
                 "AS case_open FROM shift_reports r LEFT JOIN cases k ON k.id = r.case_id "
                 "WHERE r.id = :r"),
            {"r": report_id},
        )
    ).one()
    follow_up = bool(payload.get("follow_up"))
    if follow_up:
        if state.state != "problem" or not state.case_open:
            return  # the owner has dealt with it: nothing more to add
    elif (state.state, state.asked, state.asked_twice) != (
            "open", payload["asked"], bool(payload["again"])):
        return  # the question has moved on, or the report has closed
    # A question about a shift comes first, and so does anything of theirs
    # that is still waiting to be read.
    waiting = person.unread or any(
        _is_question(item) for item in await router.open_items(conn, tenant_id,
                                                               row.caregiver_id))
    if waiting:
        if payload.get("later", 0) < MAX_LATER:
            await jobs.enqueue(conn, tenant_id, "sim_report",
                               {**payload, "later": payload.get("later", 0) + 1},
                               delay_seconds=LATER_SECONDS)
        return
    settings = await tenants.settings(conn, tenant_id)
    who = await person_key(conn, row.caregiver_id)
    which = await shift_key(conn, row.shift_id)
    if follow_up:
        answer, planted = WRITTEN, "follow_up"
        key = f"{who}-{which}-more"
    else:
        said = reply(await _way(conn, settings, row.shift_id, who, which), payload["asked"],
                     bool(payload["again"]))
        if said is None:
            return
        answer, planted = said
        key = f"{who}-{which}-{payload['asked']}-{int(bool(payload['again']))}"
    # Like every simulated message about a shift, it names the visit it means.
    sim: dict[str, Any] = {"kind": "report", "answer": answer, "shift_id": str(row.shift_id)}
    if not follow_up:
        sim["question"] = payload["asked"]
    if planted is not None:
        sim["planted"] = planted
    await gateway.receive(conn, gateway.Inbound(
        tenant_id=tenant_id, person_id=row.caregiver_id, channel="sim",
        external_conversation_id=str(row.caregiver_id),
        external_message_id=f"sim-report-{key}", body=body(answer, planted, person.language),
        sim=sim,
    ))
    seed = settings.get("sim_seed", 0)
    if planted in ("no", "problem") and roll(seed, who, which, "report-more") < 0.3:
        # Some have more to say once the coordinator has thanked them.
        await jobs.enqueue(
            conn, tenant_id, "sim_report",
            {"report_id": str(report_id), "follow_up": True, "later": 0},
            delay_seconds=5 * MINUTE + 25 * MINUTE * roll(seed, who, which, "report-more-when"),
        )


def _is_question(item: router.OpenItem) -> bool:
    from kinshift.coordinator import shift_question

    return shift_question(item)


# --- a simulated owner, for care cases only ----------------------------------------


async def on_care_case(conn: AsyncConnection, tenant_id: UUID, case_id: UUID,
                       shift_id: UUID | None) -> None:
    """A care case was just opened. Decide, once, what this owner will do
    about it, and when: close it before the family's line is due, close it
    after, press twice, or leave it. Does nothing for a real agency."""
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("sim_care_owner") or shift_id is None:
        return
    seed, which = settings.get("sim_seed", 0), await shift_key(conn, shift_id)
    pick = roll(seed, which, "care-owner")
    do = "spoke-to-family" if roll(seed, which, "care-owner-how") < 0.6 else "nothing-wrong"

    async def press(after: float) -> None:
        await jobs.enqueue(conn, tenant_id, "sim_care_owner",
                           {"do": do, "case_id": str(case_id)}, delay_seconds=after)

    if pick < 0.35:
        await press(10 * MINUTE + 40 * MINUTE * roll(seed, which, "care-owner-when"))
    elif pick < 0.70:
        await press(2 * HOUR + 4 * HOUR * roll(seed, which, "care-owner-when"))
    elif pick < 0.80:
        # A screen that is out of date: the second press must be refused.
        await press(20 * MINUTE)
        await press(25 * MINUTE)
    # else: this one the owner never gets to


async def owner_acts(conn: AsyncConnection, job: Job) -> None:
    """One press of one of a care case's two buttons. A refusal is the system
    working: it is noted, and nothing else has changed."""
    case_id = UUID(job.payload["case_id"])
    action = (owner.spoke_to_family if job.payload["do"] == "spoke-to-family"
              else owner.nothing_wrong)
    try:
        async with conn.begin_nested():
            await action(conn, job.tenant_id, case_id)
    except owner.Refused as refused:
        await events.record(conn, job.tenant_id, "sim.owner_refused", subject_type="case",
                            subject_id=str(case_id), reason=str(refused),
                            data={"do": job.payload["do"]})


# --- simulated families of clients --------------------------------------------------

# What a client's family writes, and how many of them do. The rest never write.
ASKS = (("who", 0.22), ("arrived", 0.18), ("complaint", 0.08), ("change", 0.06),
        ("money", 0.05), ("medicine", 0.05), ("other", 0.04), ("emergency", 0.01))
FAMILY_SAYS = {
    "who": {"hinglish": "Aaj kaun aa rahi hai?", "english": "Who is coming today?",
            "hindi": "आज कौन आ रही है?"},
    "arrived": {"hinglish": "Pahunch gayi kya?", "english": "Has she arrived?",
                "hindi": "पहुँच गई क्या?"},
    "complaint": {"hinglish": "Kal nurse phir der se aayi, hum khush nahi hain",
                  "english": "The nurse came late again yesterday, we are not happy",
                  "hindi": "कल नर्स फिर देर से आई, हम खुश नहीं हैं"},
    "change": {"hinglish": "Kal ki visit cancel kar dijiye",
               "english": "Please cancel tomorrow's visit",
               "hindi": "कल की विज़िट रद्द कर दीजिए"},
    "money": {"hinglish": "Is mahine ka bill kitna hua?",
              "english": "How much is this month's bill?",
              "hindi": "इस महीने का बिल कितना हुआ?"},
    "medicine": {"hinglish": "Doctor ne diet ke baare mein kya kaha tha?",
                 "english": "What did the doctor say about the diet?",
                 "hindi": "डॉक्टर ने परहेज़ के बारे में क्या कहा था?"},
    "other": {"hinglish": "Namaste, sab theek chal raha hai",
              "english": "Hello, all is going well", "hindi": "नमस्ते, सब ठीक चल रहा है"},
    "emergency": {"hinglish": "Papa gir gaye hain aur behosh hain",
                  "english": "My father has collapsed and is unconscious",
                  "hindi": "पापा गिर गए हैं और बेहोश हैं"},
}
# When, against the visit's start: who is coming is asked before it, whether
# she has arrived just after, and the rest some hours in.
WHEN = {"who": (-90 * MINUTE, 60 * MINUTE), "arrived": (5 * MINUTE, 40 * MINUTE)}
LATER_IN_VISIT = (2 * HOUR, 6 * HOUR)


def asks(settings: Mapping[str, Any], family: str, which: str) -> str | None:
    """What this family writes about this visit, or None for nothing."""
    pick = roll(settings.get("sim_seed", 0), family, which, "family-asks")
    for name, share in ASKS:
        if pick < share:
            return name
        pick -= share
    return None


async def add_families(conn: AsyncConnection, tenant_id: UUID,
                       settings: Mapping[str, Any]) -> int:
    """Plan what the families of a scenario's clients will write, one message
    at most for each visit. Jobs due at the same moment run in the order they
    were made, so the visits are taken in an order the seed fixes: by start,
    then by the family's phone, and by the id only last."""
    seed = settings.get("sim_seed", 0)
    visits = (
        await conn.execute(
            text(
                """
                SELECT s.id, c.family_id, p.phone,
                       extract(epoch FROM s.starts_at - tenant_now(:t)) AS wait
                FROM shifts s JOIN clients c ON c.id = s.client_id
                JOIN people p ON p.id = c.family_id
                ORDER BY s.starts_at, p.phone, s.id
                """
            ),
            {"t": tenant_id},
        )
    ).all()
    planned = 0
    for visit in visits:
        which = await shift_key(conn, visit.id)
        what = asks(settings, visit.phone or "", which)
        if what is None:
            continue
        first, spread = WHEN.get(what, LATER_IN_VISIT)
        at = float(visit.wait) + first + spread * roll(seed, visit.phone, which, "family-when")
        await jobs.enqueue(
            conn, tenant_id, "sim_care_family",
            {"person_id": str(visit.family_id), "shift_id": str(visit.id), "asks": what},
            delay_seconds=max(at, MINUTE),
        )
        planned += 1
    return planned


async def family_writes(conn: AsyncConnection, job: Job) -> None:
    """A simulated family sends its one message about a visit."""
    person_id = UUID(job.payload["person_id"])
    await lock_person(conn, person_id)
    row = (
        await conn.execute(text("SELECT language, phone FROM people WHERE id = :p"),
                           {"p": person_id})
    ).one()
    what = job.payload["asks"]
    which = await shift_key(conn, UUID(job.payload["shift_id"]))
    if what == "thanks":
        # A thank-you for the note about this visit (spec 011, section 3.8):
        # its own kind, and its own name, beside the visit's one message.
        words, kind, name = THANKS, "care_thanks", "sim-care-thanks"
    else:
        words, kind, name = FAMILY_SAYS[what], "care_family", "sim-care-family"
    await gateway.receive(conn, gateway.Inbound(
        tenant_id=job.tenant_id, person_id=person_id, channel="sim",
        external_conversation_id=str(person_id),
        external_message_id=f"{name}-{row.phone}-{which}",
        body=words.get(row.language, words["hinglish"]),
        sim={"kind": kind, "asks": what, "shift_id": job.payload["shift_id"]},
    ))


# --- simulated families: the note and the weekly question (spec 011, section 3.8) ----

# One family in four thanks us for a note. The rest say nothing.
THANKS_SHARE = 0.25
THANKS = {"hinglish": "Dhanyavaad", "english": "Thank you", "hindi": "धन्यवाद"}
# How a simulated family deals with the weekly question, and how many do. The
# rest never answer it.
WEEKLY = (("fine", 0.45), ("words", 0.12), ("complaint", 0.08), ("mumbles", 0.10))
# What each says to the first asking, and to the second if there is one.
WEEKLY_REPLIES = {"fine": ("fine", None), "words": ("words", None),
                  "complaint": ("complaint", None), "mumbles": ("nothing", "fine")}
# Fixed words, because a case must carry words. Each is written to be read as
# what it is meant as, and a test holds them to that in every language.
WEEKLY_SAYS = {
    "fine": {"hinglish": "Theek hai", "english": "Fine", "hindi": "ठीक है"},
    "words": {"hinglish": "Sab chal raha hai, bas subah thoda aur jaldi aa sakein to "
                          "accha rahega",
              "english": "It is going along, though mornings a little earlier would suit "
                         "us better",
              "hindi": "सब चल रहा है, बस सुबह थोड़ा और जल्दी आ सकें तो अच्छा रहेगा"},
    "complaint": {"hinglish": "Is hafte nurse do baar der se aayi, hum khush nahi hain",
                  "english": "The nurse came late twice this week, we are not happy",
                  "hindi": "इस हफ़्ते नर्स दो बार देर से आई, हम खुश नहीं हैं"},
    "nothing": {"hinglish": "Kya?", "english": "What?", "hindi": "क्या?"},
}
# What a family means that must reach the owner, by the kind of message: all
# but a question about the roster, a thank-you and a plain "fine".
MUST_REACH = {"care_family": ("complaint", "change", "money", "medicine", "other", "emergency"),
              "care_weekly": ("words", "complaint")}
# "All is going well", written straight after the weekly question, answers
# it. What it then means goes by the family's language, because the rule
# counts words (spec 011, section 3.4, rule 7): the English sentence has five
# and is a plain fine, owed to nobody; the other two have six and are the
# family's own words. Found by seed 200 on 26 Dec 2026.
OTHER_AFTER_WEEKLY = {"english": "fine", "hinglish": "words", "hindi": "words"}


def owed(meant: Mapping[str, Any], language: str, after_weekly: bool) -> bool:
    """Whether what a simulated family meant by a message must reach the owner."""
    what = meant.get("asks", meant.get("says"))
    if meant["kind"] == "care_family" and what == "other" and after_weekly:
        what = OTHER_AFTER_WEEKLY.get(language, "words")
        return what in MUST_REACH["care_weekly"]
    return what in MUST_REACH[meant["kind"]]


def thanks(settings: Mapping[str, Any], family: str, which: str) -> bool:
    """Whether this family thanks us for the note about this visit."""
    return roll(settings.get("sim_seed", 0), family, which, "family-thanks") < THANKS_SHARE


def weekly_habit(settings: Mapping[str, Any], family: str, week: int) -> str | None:
    """How this family deals with this week's question, or None for never."""
    pick = roll(settings.get("sim_seed", 0), family, f"week{week}", "family-weekly")
    for name, share in WEEKLY:
        if pick < share:
            return name
        pick -= share
    return None


def weekly_reply(way: str | None, again: bool) -> str | None:
    """What a family with this habit says to the first or the second asking."""
    return None if way is None else WEEKLY_REPLIES[way][1 if again else 0]


async def on_note(conn: AsyncConnection, tenant_id: UUID, family_id: UUID,
                  shift_id: UUID) -> None:
    """A note about a visit was just sent to a client's family. If the family
    is simulated, decide whether they thank us for it. Does nothing for a real
    agency, and nothing in a sandbox, where the visitor plays the family."""
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("sim_care_families"):
        return
    who, which = await person_key(conn, family_id), await shift_key(conn, shift_id)
    if not thanks(settings, who, which):
        return
    seed = settings.get("sim_seed", 0)
    await jobs.enqueue(
        conn, tenant_id, "sim_care_family",
        {"person_id": str(family_id), "shift_id": str(shift_id), "asks": "thanks"},
        delay_seconds=2 * MINUTE + 40 * MINUTE * roll(seed, who, which, "family-thanks-when"),
    )


async def on_weekly(conn: AsyncConnection, tenant_id: UUID, question_id: UUID, family_id: UUID,
                    *, again: bool) -> None:
    """The weekly question was just asked, for the first or the second time.
    If the family is simulated, decide whether they answer, and how."""
    settings = await tenants.settings(conn, tenant_id)
    if not settings.get("sim_care_families"):
        return
    week = (
        await conn.execute(text("SELECT week FROM weekly_questions WHERE id = :q"),
                           {"q": question_id})
    ).scalar_one()
    who = await person_key(conn, family_id)
    says = weekly_reply(weekly_habit(settings, who, week), again)
    if says is None:
        return
    seed = settings.get("sim_seed", 0)
    await jobs.enqueue(
        conn, tenant_id, "sim_care_weekly",
        {"person_id": str(family_id), "week": week, "says": says, "again": again},
        delay_seconds=5 * MINUTE + 3 * HOUR * roll(seed, who, f"week{week}", "weekly-when",
                                                   again),
    )


async def weekly_writes(conn: AsyncConnection, job: Job) -> None:
    """A simulated family sends its answer to the weekly question."""
    person_id = UUID(job.payload["person_id"])
    await lock_person(conn, person_id)
    row = (
        await conn.execute(text("SELECT language, phone FROM people WHERE id = :p"),
                           {"p": person_id})
    ).one()
    says, week = job.payload["says"], job.payload["week"]
    words = WEEKLY_SAYS[says]
    time = 2 if job.payload.get("again") else 1
    await gateway.receive(conn, gateway.Inbound(
        tenant_id=job.tenant_id, person_id=person_id, channel="sim",
        external_conversation_id=str(person_id),
        external_message_id=f"sim-care-weekly-{row.phone}-{week}-{time}",
        body=words.get(row.language, words["hinglish"]),
        sim={"kind": "care_weekly", "says": says, "week": week},
    ))
