"""A model words the front desk's replies; code checks every draft (spec 006).

Two halves, kept apart on purpose:

1. `check` is plain code with no database and no model in it. A draft and the
   brief it was written from go in; nothing comes out if the draft may be sent,
   or the first rule it broke. It is tested as a table (tests/test_drafts.py).
2. `word` asks a writer for a draft, with a time limit and with no transaction
   open, and runs the check. Whatever goes wrong, it answers: it never raises
   for a model's failure, because a failed draft is not a failed send. The
   fixed sentence is already in the outbox.

The writer is shown the brief and nothing else (`shown`). It never sees what a
person typed (rule 28). Its instructions are a request; the check is what is
relied on.
"""

import asyncio
import json
import logging
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from kinshift import db, llm

log = logging.getLogger(__name__)

MAX_LENGTH = 400

INSTRUCTIONS = """\
You word one chat reply for the front desk of a home-care agency in India.

You are given a brief: the language, a fixed reply that is already correct, what
is known about the enquiry, and the facts the reply must hold. Write the fixed
reply again in your own words, so it reads like a short, warm message from a
person at the agency. Keep exactly its meaning.

- Write in the language given. "hinglish" is Hindi in Latin letters, "hindi" is
  Hindi in Devanagari script, "english" is plain English.
- Copy every fact exactly as it is written, character for character, in every
  language. Do not translate, shorten or reformat a price or a time.
- Say a price once. Give two times in the order given, as 1) and 2).
- Use no number that is not in the fixed reply.
- If the fixed reply asks a question, ask that one question and no other. If it
  asks nothing, ask nothing.
- Add nothing: no name, no medical advice, no promise, no discount, no link,
  nothing about yourself.
- One line, at most 300 characters.

Answer with JSON only: {"reply": "..."}
"""

# The order facts are listed in, for the writer and for the check.
FACTS = ("price", "first", "second", "when")


def shown(brief: dict[str, Any]) -> str:
    """What the writer is shown: the brief, line by line."""
    known = ", ".join(f"{key} = {value}" for key, value in sorted(brief["known"].items()))
    facts = " | ".join(brief["facts"][key] for key in FACTS if key in brief["facts"])
    return (
        f"Language: {brief['language']}\n"
        f"Kind of reply: {brief['move']}\n"
        f"First reply to this family: {'yes' if brief['first'] else 'no'}\n"
        f"Their last answer was not understood: {'yes' if brief['again'] else 'no'}\n"
        f"Known about the enquiry: {known or 'nothing yet'}\n"
        f"Asks for: {brief['ask'] or 'nothing'}\n"
        f"Facts to copy exactly: {facts or 'none'}\n"
        f"Fixed reply: {brief['fixed']}"
    )


# --- the check (section 3.4) ---------------------------------------------------


@dataclass(frozen=True)
class Refused:
    """Why a draft may not be sent."""

    # length, numbers, facts, questions, script or banned
    rule: str
    # Completes the sentence "The model's draft was not sent: ...".
    why: str


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# A number as people write one: 1,000 and 6:30 are each one number.
_NUMBER = re.compile(r"[0-9]+(?:[.,:][0-9]+)*")
_LATIN = re.compile(r"[A-Za-z]")
# Devanagari letters and vowel signs: not its full stop (।) or its digits.
_LETTER = "\u0900-\u0963\u0970-\u097f"
_DEVANAGARI = re.compile(f"[{_LETTER}]")
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")


def _words(*words: str) -> list[tuple[str, re.Pattern[str]]]:
    """Each word with the pattern that finds it standing alone, in either script."""
    return [(word, re.compile(f"(?<![a-z{_LETTER}]){re.escape(_plain(word))}(?![a-z{_LETTER}])"))
            for word in words]


def _plain(text: str) -> str:
    """Lower case, one spelling of each Devanagari letter, Latin digits."""
    return unicodedata.normalize("NFC", text).lower().translate(_DIGITS)


def _found(words: list[tuple[str, re.Pattern[str]]], text: str) -> str | None:
    return next((word for word, pattern in words if pattern.search(text)), None)


# Rule 2. An amount in words would slip past a check on digits.
_AMOUNT_WORDS = _words(
    "hazaar", "hazar", "hajaar", "hajar", "thousand", "thousands", "hundred", "hundreds",
    "sau", "lakh", "lakhs", "lac", "हज़ार", "हजार", "सौ", "लाख",
)
_AMOUNT_SHORT = re.compile(r"[0-9]\s?k(?![a-z])")  # 1k

# Rule 4. A question about a detail holds one of that detail's words.
_ASKS: dict[str, tuple[str, list[tuple[str, re.Pattern[str]]]]] = {
    "hours": ("the hours", _words(
        "din", "raat", "ghante", "ghanta", "kab", "samay", "shift", "day", "daytime", "night",
        "hours", "when", "दिन", "रात", "घंटे", "घंटा", "कब", "समय")),
    "area": ("the area", _words(
        "ilaake", "ilaka", "ilaaka", "ilake", "ilaqe", "area", "sector", "colony", "kahan",
        "kahaan", "jagah", "where", "locality", "neighbourhood", "neighborhood",
        "इलाके", "इलाका", "इलाक़े", "सेक्टर", "कॉलोनी", "कहाँ", "कहां", "जगह", "क्षेत्र")),
    "start": ("the start date", _words(
        "tareekh", "tarikh", "taarikh", "shuru", "date", "start", "begin", "kab se", "when",
        "तारीख", "तारीख़", "शुरू", "कब से", "दिन से")),
    "who": ("who the care is for", _words(
        "kiske", "kis ke", "kinke", "kiski", "kaun", "who", "whom",
        "किसके", "किस के", "किनके", "किसकी", "कौन")),
    "preference": ("the caregiver they would prefer", _words(
        "mahila", "purush", "aurat", "lady", "female", "male", "woman", "man", "prefer",
        "preference", "pasand", "महिला", "पुरुष", "पसंद")),
    "time": ("the callback time", _words(
        "samay", "time", "kaun sa", "kaunsa", "konsa", "which", "suits", "when", "baje",
        "समय", "कौन सा", "कौनसा", "टाइम", "बजे")),
}

# Rule 6 (R23). Word lists: they catch the careless case, not every phrasing.
_MEDICAL = _words(
    "dawai", "dawaai", "dawa", "davai", "dava", "dawaiyan", "medicine", "medicines",
    "medication", "medications", "dose", "doses", "dosage", "tablet", "tablets", "injection",
    "injections", "goli", "goliyan", "pill", "pills", "prescription", "insulin", "paracetamol",
    "diagnosis", "treatment", "ilaaj", "ilaj", "mg",
    "दवा", "दवाई", "दवाइयाँ", "दवाइयां", "दवाएँ", "दवाएं", "गोली", "गोलियाँ", "गोलियां",
    "इंजेक्शन", "खुराक", "डोज़", "डोज", "टैबलेट", "इलाज",
)
_PROMISE = _words(
    "guarantee", "guaranteed", "guarantees", "guaranty", "garanti", "pakka", "pakki",
    "promise", "promised", "vaada", "waada", "wada", "assure", "assured",
    "गारंटी", "पक्का", "पक्की", "वादा",
)
_BARGAIN = [
    *_words("discount", "discounts", "muft", "sasta", "saste", "concession", "negotiable",
            "negotiate", "bargain", "chhoot", "डिस्काउंट", "छूट", "मुफ़्त", "मुफ्त", "सस्ता",
            "सस्ते"),
    # "That time is no longer free" is about a callback time, not a price.
    ("free", re.compile(r"(?<!longer )(?<!not )(?<![a-z])free(?![a-z])")),
    ("kam kar", re.compile(r"(?<![a-z])kam kar")),
    ("kam ho", re.compile(r"(?<![a-z])kam ho")),
    ("कम कर", re.compile(f"(?<![{_LETTER}])कम कर")),
]
_ITSELF = _words(
    "an ai", "ai model", "ai assistant", "ai hoon", "language model", "chatbot",
    "virtual assistant", "artificial intelligence", "एआई", "चैटबॉट", "भाषा मॉडल",
)
_LINK = re.compile(
    r"https?://|www\.|@"
    r"|(?<![a-z0-9])[a-z0-9-]+\.(?:com|in|org|net|co|io|ai|app|me|info|example)(?![a-z])"
    r"|(?<![a-z0-9])[a-z0-9-]+\.[a-z]{2,}/"
)


def banned_word(draft: str) -> str | None:
    """A word a worded reply may not hold, and what it is about: medicine, a
    promise, bargaining, or the writer itself. None if there is none."""
    text = _plain(draft)
    for words, about in ((_MEDICAL, "it held a word about medicine"),
                         (_PROMISE, "it held a promise"),
                         (_BARGAIN, "it held a word about bargaining"),
                         (_ITSELF, "it spoke about itself")):
        word = _found(words, text)
        if word is not None:
            return f"{about}: {word}"
    return None


def check(draft: str, brief: dict[str, Any], names: Sequence[str] = ()) -> Refused | None:
    """Whether a model's draft may be sent in place of the brief's fixed reply.

    `names` is the agency's caregivers; a reply to a family never names one.
    The first rule that fails is the reason. None means the draft may be sent.
    """
    fixed, facts, language = brief["fixed"], brief["facts"], brief["language"]
    text = _plain(draft)

    # 1. Something, and not too much.
    if not draft.strip():
        return Refused("length", "it was empty")
    if "\n" in draft.strip() or "\r" in draft.strip():
        return Refused("length", "it held a line break")
    if len(draft.strip()) > MAX_LENGTH:
        return Refused("length", f"it was longer than {MAX_LENGTH} characters")

    # 2. Only the numbers it was given.
    given = set(_NUMBER.findall(_plain(fixed)))
    extra = next((number for number in _NUMBER.findall(text) if number not in given), None)
    if extra is not None:
        return Refused("numbers", f"it held a number it was not given: {extra}")
    in_words = _found(_AMOUNT_WORDS, text)
    if in_words is None and _AMOUNT_SHORT.search(text):
        in_words = "k"
    if in_words is not None:
        return Refused("numbers", f"it gave an amount in words: {in_words}")

    # 3. Every fact it was given, written exactly as given.
    places: dict[str, list[int]] = {}
    for key in FACTS:
        if key in facts:
            fact = re.compile(f"(?<![0-9]){re.escape(facts[key])}(?![0-9])")
            places[key] = [found.start() for found in fact.finditer(draft)]
            if not places[key]:
                return Refused("facts", f"it left out {facts[key]}")
    if len(places.get("price", [])) > 1:
        return Refused("facts", f"it gave {facts['price']} more than once")
    if "first" in places and "second" in places and places["second"][0] < places["first"][0]:
        return Refused("facts", "it gave the two times in the other order")

    # 4. As many questions as the fixed reply, and about the right thing.
    wanted, asked = _questions(fixed), _questions(draft)
    if asked != wanted:
        if wanted == 0:
            return Refused("questions", "it asked a question where none was wanted")
        return Refused("questions", f"it asked {asked or 'no'} question{'s' if asked > 1 else ''} "
                                    f"where {wanted} was wanted")
    if wanted and brief.get("ask") in _ASKS:
        about, words = _ASKS[brief["ask"]]
        asking = " ".join(sentence for sentence in _SENTENCE_END.split(text)
                          if "?" in sentence or "？" in sentence)
        if _found(words, asking) is None:
            return Refused("questions", f"its question was not about {about}")

    # 5. The right script. The facts are in Latin letters in every language.
    rest = draft
    for fact in facts.values():
        rest = rest.replace(fact, " ")
    if language == "hindi":
        if not _DEVANAGARI.search(rest):
            return Refused("script", "it was not in Devanagari, and the language is hindi")
        if _LATIN.search(rest):
            return Refused("script", "it mixed in Latin letters, and the language is hindi")
    elif _DEVANAGARI.search(draft):
        return Refused("script", f"it was in Devanagari, and the language is {language}")

    # 6. Nothing the front desk may not say.
    banned = banned_word(draft)
    if banned is not None:
        return Refused("banned", banned)
    for name in names:
        first = name.split()[0] if name.split() else ""
        if len(first) >= 3 and re.search(
                f"(?<![a-z{_LETTER}]){re.escape(_plain(first))}(?![a-z{_LETTER}])", text):
            return Refused("banned", f"it named a caregiver: {first}")
    if _LINK.search(text):
        return Refused("banned", "it held a link or an email address")
    return None


def _questions(text: str) -> int:
    return text.count("?") + text.count("？")


# --- the writer ------------------------------------------------------------------


class Writer(Protocol):
    model: str

    async def write(self, brief: dict[str, Any]) -> str: ...


class ScriptedWriter:
    """For tests: returns the drafts it was given, and remembers the briefs."""

    model = "scripted"

    def __init__(self, drafts: str | list[str] | Callable[[dict[str, Any]], Any]) -> None:
        self._drafts = drafts
        self.briefs: list[dict[str, Any]] = []

    async def write(self, brief: dict[str, Any]) -> str:
        self.briefs.append(brief)
        if callable(self._drafts):
            draft = self._drafts(brief)
            return await draft if asyncio.iscoroutine(draft) else draft
        if isinstance(self._drafts, str):
            return self._drafts
        return self._drafts.pop(0)


class ModelWriter:
    """Words a reply with a chat model over the OpenAI API format."""

    def __init__(self, *, model: str, api_key: str = "", base_url: str | None = None,
                 timeout_seconds: float = 8.0, client: Any = None) -> None:
        self.model = model
        self._client = client or llm.client_for(api_key, base_url, timeout_seconds)

    async def write(self, brief: dict[str, Any]) -> str:
        answer = await llm.chat(self._client, self.model, INSTRUCTIONS, shown(brief))
        try:
            reply = json.loads(answer).get("reply")
        except (ValueError, AttributeError):
            return ""
        return reply if isinstance(reply, str) else ""


def writer_from_settings(settings) -> Writer | None:
    """A model if one is configured. With none, fixed sentences are sent."""
    if settings.llm_api_key and settings.llm_model:
        return ModelWriter(
            api_key=settings.llm_api_key,
            model=settings.llm_writer_model or settings.llm_model,
            base_url=settings.llm_base_url or None,
            timeout_seconds=settings.llm_writer_timeout_seconds,
        )
    return None


class RecordedWriter:
    """A writer whose drafts are saved the first time and replayed after that
    (spec 006, section 3.7). With no live writer behind it, a brief it has
    not seen is an error, never a guess."""

    def __init__(self, path: Path, live: Writer | None = None,
                 pace: llm.Pace | None = None) -> None:
        self._live = live
        self.pace = pace
        self._recording = llm.Recording(path, getattr(live, "model", ""), pace)
        self.model = self._recording.model

    async def ready(self, brief: dict[str, Any]) -> None:
        """Wait for the recording's pace, if this brief is going to be asked
        live. Called before the draft's time limit starts (`scoring.turn`)."""
        if self._live is not None:
            await self._recording.ready(INSTRUCTIONS, shown(brief))

    async def write(self, brief: dict[str, Any]) -> str:
        live = self._live
        return await self._recording.answer(
            INSTRUCTIONS, shown(brief), None if live is None else lambda: live.write(brief))


@dataclass(frozen=True)
class Worded:
    """How one attempt to word a reply ended."""

    # The text to send in place of the fixed sentence. None: send the fixed one.
    text: str | None
    # worded, refused, timeout, error or limit (the provider's rate limit)
    outcome: str
    # When refused: the check's sentence, the draft it refused, and which rule.
    why: str | None = None
    draft: str | None = None
    rule: str | None = None


async def word(writer: Writer, brief: dict[str, Any], names: Sequence[str] = (), *,
               timeout_seconds: float = 8.0) -> Worded:
    """Ask the writer for a draft and check it. One try, never a second (rule 30)."""
    if db.in_transaction():
        raise RuntimeError("A writer must not be called while a transaction is open.")

    with llm.timed("writer", writer.model) as call:
        try:
            draft = (await asyncio.wait_for(writer.write(brief), timeout_seconds)).strip()
        except Exception as error:
            slow = llm.too_slow(error)
            call.outcome = ("timeout" if slow
                            else "limit" if llm.at_its_limit(error) else "error")
            if call.outcome == "error":
                log.warning("the writer failed: %r", error)
            return Worded(None, call.outcome)
        refused = check(draft, brief, names)
        if refused is not None:
            call.outcome = f"refused: {refused.rule}"
            return Worded(None, "refused", refused.why, draft, refused.rule)
    return Worded(draft, "worded")
