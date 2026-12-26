"""The care coordinator: the report after a shift (spec 010).

When a shift is completed its caregiver is asked three fixed questions. A
plain yes is saved and the next question is asked. Anything else reaches the
owner as a care case that carries the caregiver's messages whole: a no, a
reply in their own words, or wording a list calls a problem or an emergency.

    a shift is completed            shift_monitor, which calls open_report
    -> the first question           a fixed sentence from the agency's settings
    -> the caregiver answers        handlers.read_conversation
         whose turn is it?          split: a waiting shift question comes first
         what does it say?          hear: two word lists and four counting rules
    -> next_move                    one function with no database in it
    -> handle_turn                  under the person's lock, then the shift's

No model is asked anywhere in this module. Since spec 011 a model's reading
of a typed answer may be held beside code's (`combine`); it is asked for by
the read job, before any lock, and `next_move` never knows. Nothing about a
shift acts on a report (rule 63): the only things a report changes are its own
rows, the care case, and what is said to the caregiver.
"""

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    care_notes,
    cases,
    events,
    front_desk,
    gateway,
    jobs,
    llm,
    reports,
    router,
    tenants,
)
from kinshift.db import from_json
from kinshift.llm import RuleBasedReader
from kinshift.locks import lock_person
from kinshift.reports import NO, NOT_ANSWERED, QUESTIONS, WRITTEN, YES, Report
from kinshift.router import OpenItem
from kinshift.templates import render

# --- the agency's facts (section 3.1) -----------------------------------------

REPORT_OPEN_SECONDS = 6 * 3600
FAMILY_LINE_SECONDS = 3600
# In a sandbox the owner is a visitor with a fast clock: they get this long, in
# real time, before the family's line goes (`sandbox.create` stretches it).
SANDBOX_LINE_REAL_SECONDS = 3 * 60

DEMO_FACTS: dict[str, Any] = {
    "care_questions": [
        {"key": "usual",
         "english": "Did today's visit with {client} go as usual? Please reply Yes or No.",
         "hinglish": "{client} ke saath aaj ki visit roz jaisi rahi? Haan ya Na likh dijiye.",
         "hindi": "{client} के साथ आज की विज़िट रोज़ जैसी रही? हाँ या ना लिख दीजिए।",
         "again": {
             "english": "Did the visit go as usual? One word is enough: Yes or No.",
             "hinglish": "Visit roz jaisi rahi? Ek shabd kaafi hai: Haan ya Na.",
             "hindi": "विज़िट रोज़ जैसी रही? एक शब्द काफ़ी है: हाँ या ना।"}},
        {"key": "tasks",
         "english": "Was everything you were asked to do for {client} done? "
                    "Please reply Yes or No.",
         "hinglish": "{client} ke liye jo kaam bataye gaye the, kya sab ho gaye? "
                     "Haan ya Na likh dijiye.",
         "hindi": "{client} के लिए जो काम बताए गए थे, क्या सब हो गए? हाँ या ना लिख दीजिए।",
         "again": {
             "english": "Was everything done? One word is enough: Yes or No.",
             "hinglish": "Sab kaam ho gaye? Ek shabd kaafi hai: Haan ya Na.",
             "hindi": "सब काम हो गए? एक शब्द काफ़ी है: हाँ या ना।"}},
        {"key": "more",
         "english": "Is there anything the coordinator should know? Reply No, or write it "
                    "here in your own words.",
         "hinglish": "Kya koi baat hai jo coordinator ko pata honi chahiye? Na likh dijiye, "
                     "ya yahin apne shabdon mein likh dijiye.",
         "hindi": "क्या कोई बात है जो कोऑर्डिनेटर को पता होनी चाहिए? ना लिख दीजिए, "
                  "या यहीं अपने शब्दों में लिख दीजिए।",
         "again": {
             "english": "Please write it here, or reply No.",
             "hinglish": "Kripya yahin likh dijiye, ya Na likh dijiye.",
             "hindi": "कृपया यहीं लिख दीजिए, या ना लिख दीजिए।"}},
    ],
}

# What each question is about, for the timeline and the case.
ASKED = {"usual": "whether the visit went as usual",
         "tasks": "whether everything asked for was done",
         "more": "whether there is anything the coordinator should know"}


@dataclass(frozen=True)
class Facts:
    on: bool
    questions: Mapping[str, Mapping[str, Any]]
    open_seconds: float
    family_line_seconds: float


def facts_from(settings: Mapping[str, Any]) -> Facts:
    """An agency that has not set its own questions gets the demo's, question by
    question, so a report always has all three."""
    own = {asked["key"]: asked for asked in settings.get("care_questions") or ()}
    demo = {asked["key"]: asked for asked in DEMO_FACTS["care_questions"]}
    return Facts(
        on=bool(settings.get("care_reports")),
        questions={key: own.get(key) or demo[key] for key in QUESTIONS},
        open_seconds=float(settings.get("care_report_open_seconds") or REPORT_OPEN_SECONDS),
        family_line_seconds=float(settings.get("care_family_line_seconds")
                                  or FAMILY_LINE_SECONDS),
    )


async def facts_of(conn: AsyncConnection, tenant_id: UUID) -> Facts:
    return facts_from(await tenants.settings(conn, tenant_id))


def question(facts: Facts, asked: str, language: str, client: str, *,
             again: bool = False) -> str:
    """The sentence for a question: its first form, or the short second one."""
    forms = facts.questions[asked]
    if again:
        forms = forms.get("again") or forms
    return (forms.get(language) or forms["hinglish"]).format(client=client)


# --- wording that code catches first (section 3.4) ----------------------------

# The headings are the changes a care worker is told to watch for and report in
# a published training module (cited in spec 010, section 7), then four that
# are not about health. The words under each heading are ours, in three
# languages. A sentence from a test set is never added here (CLAUDE.md).
#
# It errs toward a person, like the front desk's emergency list: "dard nahi
# tha" (there was no pain) is caught too, and the owner reads it. That is the
# intended price of not missing "dard tha".
PROBLEMS: dict[str, str] = {
    "walking": (
        r"limp|unsteady|can'?t walk|cannot walk|not walking|trouble walking"
        r"|difficulty walking|chal nahi pa|chalne mein|chalne me |langda|ladkhada"
        r"|चल नहीं पा|चलने में|लंगड़ा|लड़खड़ा"),
    "toilet": (
        r"loose motion|diarrh|constipat|\bkabz|\bdast\b|peshab (nahi|mein|me |ruk)"
        r"|(bar|baar) (bar|baar) peshab|urine (not|problem|infection|less|dark)"
        r"|not passing|bistar gila|wet the bed"
        r"|दस्त|कब्ज़|कब्ज|पेशाब नहीं|पेशाब में|बार बार पेशाब|बार-बार पेशाब|बिस्तर गीला"),
    "skin": (
        r"bed ?sore|\bsore|\brash|bruise|swelling|swollen|wound|blister|sujan|soojan"
        r"|neel pad|ghaav|\bghav\b|\bchhal[ae]|\bdaane\b|khujli"
        r"|सूजन|घाव|छाला|छाले|नील पड़|दाने|खुजली"),
    "weakness": (
        r"\bweak|dizzy|dizziness|faint|very tired|too tired|kamzor|kamjor|chakkar"
        r"|thakaan|thakan|\bsust\b"
        r"|कमज़ोर|कमजोर|चक्कर|थकान|सुस्त"),
    "vital_signs": (
        r"fever|temperature|\bbp\b|blood pressure|sugar (was|is|level|high|low|badh|kam)"
        r"|pulse|oxygen|vomit|\bulti|bukhar|bukhaar"
        r"|बुखार|तापमान|बीपी|शुगर|उल्टी|नब्ज़"),
    "mood": (
        r"very quiet|withdrawn|crying|\bcried|upset|angry|irritable|chup ?chup|\bro rah"
        r"|\brone lag|gussa|chidchid|udaas|\budas\b"
        r"|चुपचाप|रो रह|रोने लग|गुस्सा|चिड़चिड़|उदास"),
    "appetite": (
        r"not eating|did ?n[o']?t eat|ate nothing|refused (food|to eat)|no appetite"
        r"|not drinking|khana nahi|khaya nahi|nahi khaya|khane se mana|bhookh nahi"
        r"|bhukh nahi|pani nahi pi"
        r"|खाना नहीं|खाया नहीं|नहीं खाया|खाने से मना|भूख नहीं|पानी नहीं पि"),
    "sleep": (
        r"did ?n[o']?t sleep|not sleeping|could ?n[o']?t sleep|awake all|sleeping all"
        r"|too sleepy|drowsy|neend nahi|soye nahi|nahi soye|so nahi pa|sote rahe"
        r"|नींद नहीं|सोए नहीं|नहीं सोए|सो नहीं पा|सोते रहे"),
    "speech": (
        r"slurr|speech|not speaking|could ?n[o']?t speak|bol nahi pa|awaaz nahi"
        r"|awaz nahi|zubaan lad|juban lad|atak atak"
        r"|बोल नहीं पा|आवाज़ नहीं|ज़ुबान लड़|अटक अटक|अटक-अटक"),
    "confusion": (
        r"confus|did ?n[o']?t recogni[sz]e|not recogni[sz]|agitat|restless|wander"
        r"|pehchaan nahi|pehchan nahi|pehchana nahi|bhool rahe|bhul rahe|bechain|bahki"
        r"|ghabra"
        r"|पहचान नहीं|पहचाना नहीं|भूल रहे|बेचैन|बहकी|घबरा"),
    "pain": (
        r"\bpain|hurts|hurting|\bache|aching|\bdard|dukh rah|takleef|taklif"
        r"|दर्द|दुख रह|तकलीफ़|तकलीफ"),
    "fall_or_injury": (
        r"\bfell\b|\bfall\b|slipped|injur|\bhurt\b|\bcut\b|\bburn|gir gay|gir gai|gir pad"
        r"|girte|phisal|fisal|\bchot\b|jal gay|kat gay"
        r"|गिर|फिसल|चोट|जल गय|कट गय"),
    "medicine": (
        r"(missed|skipped|forgot|wrong|did ?n[o']?t|without|not)[a-z ']{0,24}"
        r"(medicine|tablet|dose|pill|insulin|injection)"
        r"|(medicine|tablet|dose|pill|insulin|injection)[a-z ']{0,24}"
        r"(missed|skipped|forgot|wrong|not given|finished|ran out|khatam)"
        r"|(dawa|dawai|dava|davai|goli)[a-z ]{0,24}"
        r"(nahi|bhool|bhul|galat|khatam|chhoot|chhut|reh ga)"
        r"|(galat|bina)[a-z ]{0,12}(dawa|dawai|dava|davai|goli)"
        r"|दवा[^।]{0,24}(नहीं|भूल|गलत|ग़लत|खत्म|ख़त्म|छूट)|गलत दवा|ग़लत दवा"),
    "money_or_belongings": (
        r"stolen|theft|\bstole\b|missing|\blost (her|his|the|my)|chori|gayab|gaayab|gum ho"
        r"|nahi mil rah|(money|cash|paise|paisa|rupay)[a-z ]{0,20}"
        r"(gave|given|took|taken|asked|diye|diya|liye|liya|maang|maange)"
        r"|(gave|took|asked)[a-z ]{0,16}(money|cash)|udhaar|jewel|zevar|gehne"
        r"|चोरी|गायब|ग़ायब|गुम|नहीं मिल रह|पैसे (दिए|लिए|माँग|मांग)|उधार|ज़ेवर|गहने"),
    "complaint_or_unsafe": (
        r"complain|shouted|scolded|\babus|misbehav|\brude|unsafe|not safe|afraid|scared"
        r"|threat|hit me|touched|harass|shikayat|shikaayat|chilla|daanta|\bdanta|gaali"
        r"|badtameez|badtamiz|\bdar+ lag|dhamk|\bmaara|\bmara\b|haath uthaya|chheda"
        r"|शिकायत|चिल्ला|डाँट|डांट|गाली|बदतमीज़|बदतमीज|डर लग|धमक|मारा|हाथ उठाया|छेड़"),
}
_PROBLEMS = {heading: re.compile(words) for heading, words in PROBLEMS.items()}

# What only a client's family is listened for (section 3.10, rule 3): being
# unhappy with the service, said without any of the words above.
_COMPLAINT = re.compile(
    r"not happy|unhappy|not satisfied|careless|negligen|came late|late again|always late"
    r"|did ?n[o']?t come|never came|khush nahi|naraz|naaraaz|laparwah|laaparwah"
    r"|theek se (kaam )?nahi|dhyan nahi|der se aa|late aa|aayi hi nahi|aaya hi nahi"
    r"|खुश नहीं|नाराज़|नाराज|लापरवाह|ध्यान नहीं|देर से आ|आई ही नहीं|आया ही नहीं"
)

# Words about a shift, which stay the shift monitor's (section 3.3): the three
# lists its keyword reader already has.
_SHIFT_WORDS = (RuleBasedReader._CANT_COME, RuleBasedReader._ARRIVED,
                RuleBasedReader._LEAVING)


def problem_headings(bodies: Sequence[str]) -> list[str]:
    """Which headings of the list these messages touch, in the list's order."""
    said = " ".join(bodies).lower()
    return [heading for heading, words in _PROBLEMS.items() if words.search(said)]


def sounds_like_problem(bodies: Sequence[str]) -> bool:
    return bool(problem_headings(bodies))


def sounds_like_complaint(bodies: Sequence[str]) -> bool:
    return bool(_COMPLAINT.search(" ".join(bodies).lower()))


def shift_wording(bodies: Sequence[str]) -> tuple[bool, list[str]]:
    """Whether code finds "cannot come", "have arrived" or "am leaving" wording,
    and the messages with those phrases taken out, so the "nahi" in "kal nahi
    aa paungi" is never read as a "no" to a report question."""
    found, rest = False, []
    for body in bodies:
        left = body.lower()
        for words in _SHIFT_WORDS:
            left, taken = words.subn(" ", left)
            found = found or taken > 0
        rest.append(left.strip())
    return found, rest


# --- reading an answer (section 3.5) ------------------------------------------

# Four rules that only count and match. Five words is a guess, and it leans one
# way on purpose: a long reply is read by a person, never filed as a yes.
PLAIN_WORDS = 5
NOTHING_WORDS = 2
NOTHING = "nothing"
# Only a simulated caregiver in a sandbox says this: one message that answers
# all three questions, yes, yes and nothing more (section 3.11).
ALL_FINE = "all_fine"

_YES = frozenset({"haan", "han", "ha", "haa", "haanji", "hanji", "yes", "yeah", "ok", "okay",
                  "theek", "thik", "bilkul", "हाँ", "हां", "हा", "ठीक", "बिलकुल", "बिल्कुल"})
_NO = frozenset({"nahi", "nahin", "nhi", "na", "no", "nope", "not", "nothing", "none",
                 "नहीं", "नही", "ना"})
_BUT = frozenset({"par", "lekin", "but", "magar", "agar", "if", "only", "sirf", "baad",
                  "except", "पर", "लेकिन", "मगर", "अगर", "सिर्फ़", "सिर्फ", "बाद"})
# "Ji" alone is a yes; beside a no it is only politeness ("ji nahi").
_POLITE = frozenset({"ji", "जी"})
_BREAKS = re.compile(r"[\s,.;:!?।()\"…]+")


def words_of(said: str) -> list[str]:
    return [word for word in _BREAKS.split(said.lower()) if word]


def read_answer(said: str) -> str:
    """What a reply is, by counting and matching alone: a plain yes, a plain no,
    nothing in it, or the person's own words."""
    words = words_of(said)
    no = any(word in _NO for word in words)
    yes = any(word in _YES for word in words) or (
        not no and any(word in _POLITE for word in words))
    but = any(word in _BUT for word in words)
    short = len(words) <= PLAIN_WORDS
    if yes and not no and not but and short:
        return YES
    # A "no, but" is not a plain no: with "nahi par ek baat hai" to the last
    # question a plain no would file the "but" away unread.
    if no and not yes and not but and short:
        return NO
    if not yes and not no and len(words) <= NOTHING_WORDS:
        return NOTHING
    return WRITTEN


# --- a model's reading beside code's (spec 011, section 3.6) -------------------

# Twelve is a guess, as five was, and it leans the same way.
MODEL_PLAIN_WORDS = 12


def allows_plain(said: str) -> bool:
    """Whether code lets a model call this reply a plain answer (rule 70):
    twelve words or fewer, and no "but word"."""
    words = words_of(said)
    return len(words) <= MODEL_PLAIN_WORDS and not any(word in _BUT for word in words)


def combine(code: str, model: str | None, said: str) -> str:
    """One reading from two: code's counting and a model's. `next_move` is
    given the result and knows nothing of where it came from.

    Where the two disagree, the reading that sends more to a person wins.
    `model` is None when the model was not asked or its answer was not on the
    form; `said` is the words code counted."""
    # The model found nothing, or gave no reading: code's own stands.
    if model is None or model == NOTHING:
        return code
    if model == WRITTEN:
        return WRITTEN
    # From here the model says a plain yes or a plain no. It never makes a
    # long reply, or one with a "but" in it, a plain answer.
    if not allows_plain(said):
        return WRITTEN
    # Too short for the lists, or a sentence the lists could not place: the
    # model settles it.
    if code in (NOTHING, WRITTEN):
        return model
    # Code has a plain answer of its own. The same one is kept; a yes against
    # a no is read by a person.
    return code if code == model else WRITTEN


# --- what the coordinator does next (section 3.6) ------------------------------


@dataclass(frozen=True)
class Said:
    """What code can see of a batch of messages without reading them."""

    ids: tuple[int, ...]
    emergency: bool = False
    problem: bool = False
    # The question that was open, and how often it had been asked, when these
    # messages were read. If the report has moved since, the read is stale.
    question: str | None = None
    asked_twice: bool = False


@dataclass(frozen=True)
class Move:
    """One move. `kind` is one of: add, not_ours, nothing, raise, ask, finish."""

    kind: str
    reason: str
    # (question, answer) to save. Never more than the open question, except a
    # simulated "all fine".
    save: tuple[tuple[str, str], ...] = ()
    ask: str | None = None
    again: bool = False
    # Why a problem was raised: no, problem, emergency, or words.
    why: str | None = None
    say: tuple[str, ...] = ()
    # Whether the family's line is set to go if the owner does nothing.
    family_line: bool = False


WHY = {"no": "Answered no", "problem": "Problem wording", "emergency": "Emergency wording",
       "words": "Their own words"}


def next_move(report: Report, reading: str, facts: Facts, said: Said) -> Move:
    """Decide what to do with one batch of a caregiver's messages. The first
    rule that applies wins, so the order of the rules is the design."""
    # 1 and 2. The report is over. If its case still waits for the owner, what
    # they write now is added to it whole; if not, it is not the coordinator's.
    if report.state != "open":
        if not report.case_open:
            return Move("not_ours", "The report is over and nothing of it waits for the owner")
        # A case raised by their own words alone has no wait for the family's
        # line. Wording on the lists, added now, starts it (once for a case).
        return Move("add", "Wrote again after the problem was raised",
                    say=("desk_emergency" if said.emergency else "care_added",),
                    family_line=said.emergency or said.problem)
    asked = report.asked
    # 3. A stale read: another batch settled the question these messages
    # answered. Nothing is saved against the question open now, nothing is
    # asked again and nothing is given up on. What the batch holds beyond a
    # plain yes still reaches the owner (rule 54), by the rules below.
    moved = asked is None or said.question != asked
    about = said.question or asked or QUESTIONS[0]

    def raise_(why: str, answer: str, reason: str) -> Move:
        return Move("raise", reason, () if moved else ((asked, answer),), why=why,
                    say=("desk_emergency" if why == "emergency" else "care_raised",),
                    family_line=why != "words")

    # 4 and 5. Wording that code catches, whatever question is open.
    if said.emergency:
        return raise_("emergency", WRITTEN, "Emergency wording in a report after a visit")
    if said.problem:
        return raise_("problem", WRITTEN, "Problem wording in a report after a visit")
    # 6. A plain no to "as usual" or "everything done".
    if reading == NO and about != "more":
        return raise_("no", NO, f"Answered no when asked {ASKED[about]}")
    # 7. Their own words, to any question: a person reads them.
    if reading == WRITTEN:
        return raise_("words", WRITTEN, f"Answered in their own words when asked {ASKED[about]}")
    if moved:
        return Move("nothing", "Read while another question was open: nothing is asked or "
                               "given up on for it")
    if reading == ALL_FINE:
        left = [later for later in QUESTIONS if later not in report.answers]
        return Move("finish", "Every question is settled",
                    tuple((later, NO if later == "more" else YES) for later in left),
                    say=("care_thanks",))
    # 8. A plain yes, or a plain no to "anything else": saved, and on.
    if (reading == YES and asked != "more") or (reading == NO and asked == "more"):
        answer = reading
    # 9 to 11. Not an answer: a reply with nothing in it, or a bare yes to
    # "is there anything", which says there is something and not what.
    elif said.asked_twice != report.asked_twice:
        return Move("nothing", "Read while the question was being asked again: nothing is "
                               "asked or given up on for it")
    elif not report.asked_twice:
        return Move("ask", f"Asked a second time {ASKED[asked]}: the reply was not an answer",
                    ask=asked, again=True)
    else:
        answer = NOT_ANSWERED
    following = replace(report, answers={**report.answers, asked: answer}).following(asked)
    if following is None:
        return Move("finish", "Every question is settled", ((asked, answer),),
                    say=("care_thanks",))
    return Move("ask", f"Asked {ASKED[following]}", ((asked, answer),), ask=following)


# --- whose turn it is (section 3.3) --------------------------------------------


@dataclass(frozen=True)
class Seen:
    """What a short look, with no lock, found for a caregiver's new messages."""

    report: Report
    # An offer sent to them after the coordinator last spoke has closed since.
    # A late reply to it is about the newer thing in their chat.
    closed_offer_is_newer: bool = False


@dataclass(frozen=True)
class Turn:
    """Which of a batch's messages are whose."""

    ours: tuple[int, ...] = ()
    shifts: tuple[int, ...] = ()
    # Words about a shift were found by code in a batch that is the
    # coordinator's: the shift monitor is given the batch as well.
    shift_words: bool = False


def shift_question(item: OpenItem) -> bool:
    """A question about a shift is waiting for this person: an offer, or a
    reminder they have not confirmed (their shift, or one taken away since)."""
    return (item.kind == "offer" or "reminder not yet answered" in item.label
            or item.label.startswith("your earlier"))


def split(seen: Seen | None, messages: Sequence[Any], items: Sequence[OpenItem]) -> Turn:
    """Whose turn a caregiver's batch is. `messages` have `id`, `body`, `sim`."""
    everything = tuple(message.id for message in messages)
    if seen is None:
        return Turn(shifts=everything)
    if all(message.sim is not None for message in messages):
        # A simulated message carries what it means, so each goes where it is
        # meant: a report answer to the report, the rest to the shift.
        ours = tuple(message.id for message in messages
                     if from_json(message.sim).get("kind") == "report")
        return Turn(ours, tuple(one for one in everything if one not in ours))
    bodies = [message.body for message in messages]
    waiting = seen.closed_offer_is_newer or any(shift_question(item) for item in items)
    # Rule 56 comes before the order of turns: wording on the lists is never
    # left to a reader of shift replies, even with an offer waiting.
    if waiting and not (front_desk.sounds_like_emergency(bodies) or sounds_like_problem(bodies)):
        return Turn(shifts=everything)
    found, _ = shift_wording(bodies)
    return Turn(everything, everything if found else (), found)


@dataclass(frozen=True)
class Heard:
    """The coordinator's part of a batch, read."""

    ids: tuple[int, ...]
    # Whole, as written: what a case carries (rule 55).
    bodies: tuple[str, ...]
    reading: str
    emergency: bool = False
    problem: bool = False
    # Once the words about a shift were taken out, nothing was left.
    just_shift: bool = False
    # The words code counted, and whether a person typed any of them. Only a
    # typed batch may be given to a model (spec 011, section 3.6).
    counted: str = ""
    typed: bool = False
    # With a model asked: what code's counting said alone, and what the model
    # said (None if its answer was not on the form). For the timeline.
    code: str | None = None
    model: str | None = None

    def may_be_read(self, report: Report) -> bool:
        """Whether a model may be asked about this batch: typed words that no
        list caught, written while a question of the report is open."""
        return (self.typed and not self.emergency and not self.problem
                and not self.just_shift and report.state == "open"
                and report.asked is not None)

    def with_model(self, model: str | None) -> "Heard":
        """The same batch, with a model's reading held beside code's."""
        return replace(self, reading=combine(self.reading, model, self.counted),
                       code=self.reading, model=model)


def hear(turn: Turn, messages: Sequence[Any], *, shift_handles: bool) -> Heard:
    """Read the coordinator's messages. `shift_handles` says the shift monitor
    found something of its own in the same words and will act on it."""
    mine = [message for message in messages if message.id in turn.ours]
    ids = tuple(message.id for message in mine)
    bodies = tuple(message.body for message in mine)
    emergency = front_desk.sounds_like_emergency(bodies)
    problem = sounds_like_problem(bodies)
    if all(message.sim is not None for message in mine):
        meant = from_json(mine[-1].sim)
        return Heard(ids, bodies, meant.get("answer", NOTHING), emergency, problem)
    shared = turn.shift_words and shift_handles
    words = [left for left in shift_wording(bodies)[1] if left] if shared else list(bodies)
    counted = " ".join(words)
    reading = read_answer(counted)
    return Heard(ids, bodies, reading, emergency, problem,
                 just_shift=shared and reading == NOTHING and not (emergency or problem),
                 counted=counted, typed=True)


async def look(conn: AsyncConnection, tenant_id: UUID, person_id: UUID) -> Seen | None:
    """The report this caregiver's messages may belong to, without a lock. It
    is looked at again under their lock in `handle_turn`."""
    report = await reports.of_caregiver(conn, person_id)
    if report is None:
        return None
    newer = (
        await conn.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM offers o JOIN shifts s ON s.id = o.shift_id
                    JOIN shift_reports r ON r.id = :r
                    WHERE o.caregiver_id = r.caregiver_id
                      AND o.status IN ('withdrawn', 'expired')
                      AND o.closed_at > tenant_now(:t) - make_interval(hours => :hours)
                      AND s.ends_at > tenant_now(:t) AND o.created_at > r.said_at)
                """
            ),
            {"r": report.id, "t": tenant_id, "hours": router.CLOSED_OFFER_HOURS},
        )
    ).scalar_one()
    return Seen(report, bool(newer))


# --- a report starts and ends (section 3.2) ------------------------------------


async def open_report(conn: AsyncConnection, tenant_id: UUID, shift: Any) -> None:
    """A shift has just been completed: open its report and ask the first
    question, in the same transaction. The caller holds the caregiver's lock
    and then the shift's. With reports off this does nothing at all."""
    facts = await facts_of(conn, tenant_id)
    if not facts.on or shift.caregiver_id is None:
        return
    older = await reports.of_caregiver(conn, shift.caregiver_id)
    if older is not None and older.state == "open":
        if (older.shift_id, older.booking) == (shift.id, shift.booking):
            return
        # One open report for a caregiver: the older one closes as it would at
        # its closing time.
        await reports.finish_unanswered(conn, tenant_id, older,
                                        "A later visit's report was opened")
        await care_notes.report_ended(conn, tenant_id, older.id)
    report_id = await reports.open_new(conn, tenant_id, shift.id, shift.booking,
                                       shift.caregiver_id, facts.open_seconds)
    if report_id is None:
        return  # this booking already has its report
    report = await reports.by_id(conn, report_id)
    assert report is not None
    await reports.step(conn, tenant_id, report, "report.opened",
                       "The visit was completed, so its caregiver is asked how it went",
                       booking=shift.booking)
    # The timer carries the report's id, and a report is one booking's.
    await jobs.enqueue(conn, tenant_id, "report_close", {"report_id": str(report_id)},
                       delay_seconds=facts.open_seconds)
    # The family's note about this visit waits for the report, but not for
    # long (spec 011, section 3.2). With notes off this does nothing.
    await care_notes.report_opened(conn, tenant_id, report_id)
    if await gateway.held(conn, shift.caregiver_id):
        return  # rule 17: nothing is asked while the owner holds the chat
    language = (
        await conn.execute(text("SELECT language FROM people WHERE id = :p"),
                           {"p": shift.caregiver_id})
    ).scalar_one()
    await gateway.notify(conn, tenant_id, shift.caregiver_id,
                         question(facts, QUESTIONS[0], language, report.client),
                         reason="Asking how the visit went")
    await _asked(conn, tenant_id, report, QUESTIONS[0], again=False,
                 reason=f"Asked {ASKED[QUESTIONS[0]]}")


async def close_report(conn: AsyncConnection, tenant_id: UUID, report_id: UUID) -> None:
    """The report's closing time has come. If it is still open it is finished
    as it stands; nothing is sent and no case is opened for silence."""
    report = await reports.by_id(conn, report_id)
    if report is None or report.state != "open":
        return
    await lock_person(conn, report.caregiver_id)
    report = await reports.by_id(conn, report_id)
    if report is None or report.state != "open":
        return
    await reports.finish_unanswered(conn, tenant_id, report, "The report's closing time passed")
    await care_notes.report_ended(conn, tenant_id, report.id)


async def _asked(conn: AsyncConnection, tenant_id: UUID, report: Report, asked: str, *,
                 again: bool, reason: str) -> None:
    await reports.step(conn, tenant_id, report, "report.asked", reason, question=asked,
                       time=2 if again else 1)
    from kinshift import sim_reports

    await sim_reports.on_question(conn, tenant_id, report, asked, again=again)


# --- saving a turn (section 3.7) ------------------------------------------------


async def _language(conn: AsyncConnection, person_id: UUID, bodies: Sequence[str]) -> str:
    """The language to answer in: the one their latest messages are in, when
    code can tell. Devanagari is Hindi for certain; a word or two in Latin
    letters is too little to change on."""
    stored = (
        await conn.execute(text("SELECT language FROM people WHERE id = :p"), {"p": person_id})
    ).scalar_one()
    written = llm.language_of(" ".join(bodies))
    if written == "hindi":
        return written
    if written and sum(len(body.split()) for body in bodies) >= 3:
        return written
    return stored


async def handle_turn(
    conn: AsyncConnection, tenant_id: UUID, conversation_id: UUID, person_id: UUID,
    seen: Seen, heard: Heard, *,
    shift_reply: Callable[[], Awaitable[None]] | None = None,
    shares_messages: bool = False,
    as_today: Callable[[], Awaitable[None]] | None = None,
) -> Move | None:
    """Act on the coordinator's part of a caregiver's new messages.

    `shift_reply` hands the shift monitor its part, in this transaction;
    `shares_messages` says its part is the same messages. `as_today` handles
    the messages as they were handled before there were reports, for the case
    where nothing here is the coordinator's after all. Returns the move, or
    None if the owner holds the chat or the batch was only about a shift."""
    from kinshift import shift_monitor

    # The messages were read a moment ago with no lock held. Look again under
    # the person's lock, then the shift's: the report may have closed, another
    # batch may have answered, or the owner may have closed the case.
    await lock_person(conn, person_id)
    if await gateway.held(conn, person_id):
        await shift_monitor.hold_messages(conn, tenant_id, person_id, conversation_id)
        return None
    if shift_reply is not None:
        await shift_reply()
        if heard.just_shift:
            return None
    report = await reports.of_caregiver(conn, person_id)
    if report is not None:
        await shift_monitor.lock_shift(conn, report.shift_id)
        report = await reports.by_id(conn, report.id)
    facts = await facts_of(conn, tenant_id)
    said = Said(heard.ids, heard.emergency, heard.problem, seen.report.asked,
                seen.report.asked_twice)
    move = (next_move(report, heard.reading, facts, said) if report is not None
            else Move("not_ours", "Nothing of theirs is open for the coordinator any more"))
    marked = shift_reply is not None and shares_messages
    if move.kind == "not_ours" and as_today is not None and not marked:
        await as_today()
        return move
    if not marked:
        await conn.execute(
            text("UPDATE messages SET status = 'processed' WHERE id IN :ids")
            .bindparams(bindparam("ids", expanding=True)),
            {"ids": list(heard.ids)},
        )
    # The coordinator's own reading of the batch, on the timeline: which
    # question the words were read against and what was done with them. Rule
    # I23 holds every such batch to "what should reach the owner did". When
    # the shift monitor read the same messages, both readings are recorded.
    await events.record(
        conn, tenant_id, "conversation.read", subject_type="conversation",
        subject_id=str(conversation_id),
        reason=("Read for the report as well: the words about a shift were the shift "
                "monitor's" if marked else
                "Waited for follow-up messages, then read them together"),
        data={"message_ids": list(heard.ids), "count": len(heard.ids), "by": "coordinator",
              "report_id": str(report.id) if report is not None else None,
              "question": said.question, "move": move.kind,
              # With a model asked: the two readings, never anyone's words.
              **({"code": heard.code, "model": heard.model} if heard.code is not None
                 else {})},
    )
    if report is None or move.kind in ("not_ours", "nothing"):
        return move

    language = await _language(conn, person_id, heard.bodies)

    async def say(sentence: str, reason: str, *, once: bool = False) -> None:
        await gateway.queue_reply(conn, tenant_id, conversation_id, sentence, reason=reason,
                                  not_if_just_said=once)

    for asked, answer in move.save:
        if await reports.save_answer(conn, tenant_id, report.id, asked, answer, heard.ids):
            await reports.step(
                conn, tenant_id, report, "report.answered",
                f"Saved what was said when asked {ASKED[asked]}", question=asked,
                answer=answer, message_ids=[] if answer == NOT_ANSWERED else list(heard.ids))

    if move.kind == "add":
        case_id = await cases.note_care(
            conn, tenant_id, report.shift_id, person_id,
            "Emergency wording, written after the report" if heard.emergency else move.reason,
            list(heard.bodies))
        if move.family_line:
            from kinshift import care_family

            await care_family.set_line(conn, tenant_id, case_id, facts.family_line_seconds)
        await say(render(move.say[0], language), "Their words were added to the open case",
                  once=True)
    elif move.kind == "raise":
        case_id = await cases.note_care(conn, tenant_id, report.shift_id, person_id,
                                        move.reason, list(heard.bodies))
        await reports.end(conn, tenant_id, report.id, "problem", case_id)
        await reports.step(conn, tenant_id, report, "report.problem", move.reason,
                           why=move.why, case_id=str(case_id),
                           headings=problem_headings(heard.bodies))
        if move.family_line:
            from kinshift import care_family

            await care_family.set_line(conn, tenant_id, case_id, facts.family_line_seconds)
        await say(render(move.say[0], language),
                  "Telling them a person will read this and call")
        await care_notes.report_ended(conn, tenant_id, report.id)
    elif move.kind == "ask":
        assert move.ask is not None
        await reports.asking(conn, tenant_id, report.id, move.ask, twice=move.again)
        await say(question(facts, move.ask, language, report.client, again=move.again),
                  "Asking the next question of the report" if not move.again
                  else "Asking the same question once more")
        await _asked(conn, tenant_id, replace(report, asked=move.ask), move.ask,
                     again=move.again, reason=move.reason)
    elif move.kind == "finish":
        await reports.end(conn, tenant_id, report.id, "finished")
        await reports.step(conn, tenant_id, report, "report.finished", move.reason,
                           not_answered=[asked for asked, answer in move.save
                                         if answer == NOT_ANSWERED])
        await say(render(move.say[0], language), "Thanking them for the report")
        await care_notes.report_ended(conn, tenant_id, report.id)
    return move
