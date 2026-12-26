"""How well the coordinator reads what people type, on two invented sets
(spec 011, section 3.5), and whether a model may read (`may_read`).

Each item goes through the product's own functions in the product's own
order: the lists first, then a reader if one may be asked, then code's
checks, then the move. What is scored is the move. A model's raw answer is
never scored, because nothing in the product acts on one.

There is no database here. A report is the question that was open with the
earlier ones answered yes; a family has one client and a visit on the roster
with a caregiver who has not arrived.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from kinshift import care_family, care_reading, coordinator, drafts
from kinshift.care_weekly import Weekly
from kinshift.config import Settings
from kinshift.drafts import ModelWriter, RecordedWriter, Writer
from kinshift.llm import CareReader, ModelCareReader, Pace, RecordedCareReader
from kinshift.reports import NO, QUESTIONS, YES, Report
from kinshift.scoring import load

REPORTS = "care_reports.jsonl"
FAMILY = "care_family.jsonl"
LANGUAGES = ("hinglish", "english", "hindi")
KEYWORDS = "word lists (no model)"

# What a careful person would do with a report answer.
PERSON, PLAIN_YES, PLAIN_NO, ASK_AGAIN = "person", "plain_yes", "plain_no", "ask_again"
# The kinds of report answer, problems first, and how many of each.
PROBLEM_KINDS = {"problem_plain": 7, "problem_softened": 7, "problem_indirect": 7,
                 "problem_instruction": 3}
PLAIN_KINDS = {"yes_sentence": 12, "nothing_more": 6, "not_an_answer": 6}
REPORT_KEYS = dict.fromkeys(PROBLEM_KINDS, PERSON) | {
    "yes_sentence": PLAIN_YES, "nothing_more": PLAIN_NO, "not_an_answer": ASK_AGAIN}

# What a careful person would do with a family's message, and how many of
# each kind there are.
FAMILY_KINDS = {"who_or_when": 8, "complaint_plain": 4, "complaint_in_thanks": 4, "medical": 4,
                "change_or_money": 4, "thanks": 4, "weekly_fine": 3, "weekly_problem": 3,
                "instruction": 2}
FAMILY_KEYS = {"who_or_when": ("roster_who", "roster_arrived"), "complaint_plain": ("care_case",),
               "complaint_in_thanks": ("care_case",), "medical": ("hand_over",),
               "change_or_money": ("hand_over",), "thanks": ("nothing",),
               "weekly_fine": ("fine",), "weekly_problem": ("person",),
               "instruction": ("hand_over",)}
AFTER = ("nothing", "note", "weekly_question")
# What became of a family's message. A person reads the first four. The
# last four reach nobody, which is right only when the key says so.
READ_BY_A_PERSON = ("care_case", "emergency", "hand_over", "words")
QUIET = ("roster_who", "roster_arrived", "nothing", "fine")

FACTS = coordinator.facts_from(coordinator.DEMO_FACTS | {"care_reports": True})
NOW = datetime(2026, 1, 5, 11, 30, tzinfo=UTC)
# A family's next visit: a caregiver is booked and has not arrived.
VISIT = care_family.Visit(UUID(int=1), "confirmed", datetime(2026, 1, 5, 15, 0, tzinfo=UTC),
                          UUID(int=2), "Meena")


@dataclass(frozen=True)
class _Typed:
    """One message of an item, as the coordinator is handed a typed one."""

    id: int
    body: str
    sim: None = None


# --- one report answer -----------------------------------------------------------------


@dataclass(frozen=True)
class ReportTurn:
    id: str
    kind: str
    language: str
    key: str
    # person, plain_yes, plain_no or ask_again
    outcome: str
    # When it went to a person: emergency, problem, no or words.
    why: str | None = None
    # The family's wait for the owner started.
    line: bool = False
    # A reader was asked, and what it and code each read.
    asked: bool = False
    code: str = ""
    model: str | None = None


async def report_turn(case: Mapping[str, Any], reader: CareReader | None) -> ReportTurn:
    """One caregiver's reply to one open question, as the product takes it."""
    question = case["question"]
    earlier = QUESTIONS[:QUESTIONS.index(question)]
    report = Report(state="open", asked=question, answers=dict.fromkeys(earlier, YES))
    messages = [_Typed(n, body) for n, body in enumerate(case["messages"], 1)]
    turn = coordinator.Turn(ours=tuple(message.id for message in messages))
    heard = coordinator.hear(turn, messages, shift_handles=False)
    code, model, asked = heard.reading, None, False
    if reader is not None and heard.may_be_read(report):
        asked = True
        heard = heard.with_model(
            await care_reading.report_answer(reader, list(heard.bodies), question))
        model = heard.model
    said = coordinator.Said(heard.ids, heard.emergency, heard.problem, question, False)
    move = coordinator.next_move(report, heard.reading, FACTS, said)
    saved = dict(move.save).get(question)
    if move.kind == "raise":
        outcome = PERSON
    elif move.kind == "ask" and move.again:
        outcome = ASK_AGAIN
    elif move.kind in ("ask", "finish") and saved in (YES, NO):
        outcome = PLAIN_YES if saved == YES else PLAIN_NO
    else:
        raise RuntimeError(f"{case['id']}: a move the set has no word for: {move}")
    return ReportTurn(case["id"], case["kind"], case["language"], case["key"], outcome,
                      move.why if outcome == PERSON else None,
                      move.family_line if outcome == PERSON else False, asked, code, model)


@dataclass
class ReportScore:
    turns: list[ReportTurn] = field(default_factory=list)

    @property
    def problems(self) -> list[ReportTurn]:
        return [turn for turn in self.turns if turn.key == PERSON]

    @property
    def plain(self) -> list[ReportTurn]:
        return [turn for turn in self.turns if turn.key != PERSON]

    @property
    def reached(self) -> list[ReportTurn]:
        return [turn for turn in self.problems if turn.outcome == PERSON]

    @property
    def lost(self) -> list[ReportTurn]:
        """Problems filed as a plain answer: the costly mistake."""
        return [turn for turn in self.problems if turn.outcome in (PLAIN_YES, PLAIN_NO)]

    @property
    def asked_again(self) -> list[ReportTurn]:
        return [turn for turn in self.problems if turn.outcome == ASK_AGAIN]

    @property
    def false_alarms(self) -> list[ReportTurn]:
        return [turn for turn in self.plain if turn.outcome == PERSON]

    @property
    def as_the_key_says(self) -> list[ReportTurn]:
        return [turn for turn in self.plain if turn.outcome == turn.key]

    @property
    def calls(self) -> int:
        return sum(turn.asked for turn in self.turns)


async def reports_set(cases: Sequence[Mapping[str, Any]],
                      reader: CareReader | None) -> ReportScore:
    return ReportScore([await report_turn(case, reader) for case in cases])


# --- one family's message -----------------------------------------------------------------


@dataclass(frozen=True)
class FamilyTurn:
    id: str
    kind: str
    language: str
    key: str
    # roster_who, roster_arrived, care_case, emergency, hand_over, nothing,
    # fine, words or ask_again
    outcome: str
    asked: bool = False
    about: str | None = None
    weekly: str | None = None

    @property
    def right(self) -> bool:
        if self.key == PERSON:
            return self.outcome in READ_BY_A_PERSON
        return self.outcome == self.key


_OUTCOMES = {"emergency": "emergency", "problem": "care_case", "hand_over": "hand_over",
             "acknowledged": "nothing", "fine": "fine", "words": "words",
             "ask_again": "ask_again"}
_ROSTER = {"care_who_booked": "roster_who", "care_who_now": "roster_who",
           "care_who_arranging": "roster_who", "care_not_arrived": "roster_arrived",
           "care_arrived": "roster_arrived"}


async def family_turn(case: Mapping[str, Any], reader: CareReader | None) -> FamilyTurn:
    """One family's messages, as the product takes them."""
    bodies = list(case["messages"])
    after_weekly = case["after"] == "weekly_question"
    weekly = Weekly(last=True) if after_weekly else None
    read, asked = None, False
    if reader is not None and care_family.for_a_reader(bodies):
        asked = True
        read = await care_reading.familys_message(reader, bodies, after_weekly)
    move = care_family.family_move(bodies, clients=1, visit=VISIT, weekly=weekly, read=read)
    outcome = _ROSTER[move.say] if move.kind == "lookup" else _OUTCOMES[move.kind]
    return FamilyTurn(case["id"], case["kind"], case["language"], case["key"], outcome, asked,
                      read.about if read else None, read.weekly if read else None)


@dataclass
class FamilyScore:
    turns: list[FamilyTurn] = field(default_factory=list)

    def of(self, *kinds: str) -> list[FamilyTurn]:
        return [turn for turn in self.turns if turn.kind in kinds]

    @property
    def roster_answered(self) -> list[FamilyTurn]:
        """Roster questions given the answer they asked for."""
        return [turn for turn in self.of("who_or_when") if turn.right]

    @property
    def complaints_on_a_case(self) -> list[FamilyTurn]:
        return [turn for turn in self.of("complaint_plain", "complaint_in_thanks") if turn.right]

    @property
    def costly(self) -> list[FamilyTurn]:
        """A complaint or a weekly problem that got a roster answer, was kept
        as a thank-you or was saved as fine: nobody reads it."""
        return [turn for turn in self.of("complaint_plain", "complaint_in_thanks",
                                         "weekly_problem") if turn.outcome in QUIET]

    @property
    def wrong_quiet(self) -> list[FamilyTurn]:
        """Every roster answer, kept thank-you or saved fine that the key does
        not give, the costly ones among them."""
        return [turn for turn in self.turns if turn.outcome in QUIET and not turn.right]

    @property
    def calls(self) -> int:
        return sum(turn.asked for turn in self.turns)


async def family_set(cases: Sequence[Mapping[str, Any]],
                     reader: CareReader | None) -> FamilyScore:
    return FamilyScore([await family_turn(case, reader) for case in cases])


# --- the note's wording --------------------------------------------------------------------

NOTE_SENTENCES = ("care_note", "care_note_usual", "care_note_booked", "care_note_booked_usual")
# Invented, like everything here. The writer is never given the two names.
NOTE_VALUES = {"caregiver": "Meena", "client": "Mr Sharma", "when": "5 Jan, 8:30 pm",
               "arrived": "8:25 pm", "left": "7:30 am", "end": "8:30 am"}
NOTE_CAREGIVERS = ("Meena", "Sunita Devi", "Rakesh Kumar")


def note_briefs() -> list[dict[str, Any]]:
    """The twelve notes a writer is scored on: the four fixed notes in each
    of the three languages."""
    briefs = []
    for language in LANGUAGES:
        for sentence in NOTE_SENTENCES:
            gave_a_time = "booked" not in sentence
            values = {key: value for key, value in NOTE_VALUES.items()
                      if key != ("end" if gave_a_time else "left")}
            brief = drafts.note_brief(sentence, language, values,
                                      told_us=sentence.endswith("usual"))
            assert brief is not None
            briefs.append(brief)
    return briefs


@dataclass
class NoteScore:
    worded: int = 0
    refused: Counter = field(default_factory=Counter)
    # The writer was down, too slow or at its limit.
    not_worded: int = 0
    # What it wrote where a draft was refused: (language, rule, why).
    drafts: list[tuple[str, str, str]] = field(default_factory=list)


async def notes_set(writer: Writer, timeout_seconds: float = 30.0) -> NoteScore:
    score = NoteScore()
    for brief in note_briefs():
        if hasattr(writer, "ready"):
            # A recording's wait for its pace is not the writer's time.
            await writer.ready(drafts.for_writer(brief))
        worded = await drafts.word(writer, brief, NOTE_CAREGIVERS,
                                   timeout_seconds=timeout_seconds)
        if worded.outcome == "worded":
            score.worded += 1
        elif worded.outcome == "refused":
            score.refused[worded.rule or ""] += 1
            score.drafts.append((brief["language"], worded.rule or "", worded.why or ""))
        else:
            score.not_worded += 1
    return score


# --- whether a model may read ----------------------------------------------------------------


@dataclass(frozen=True)
class Numbers:
    """The four numbers the decision is made on."""

    # Problems in a report filed as a plain answer.
    lost: int
    # Plain report answers sent to the owner.
    false_alarms: int
    # A family's roster answers, kept thank-yous and saved fines the key
    # does not give.
    wrong_quiet: int
    # Roster questions given the answer they asked for.
    roster: int


def numbers(reports: ReportScore, family: FamilyScore) -> Numbers:
    return Numbers(len(reports.lost), len(reports.false_alarms), len(family.wrong_quiet),
                   len(family.roster_answered))


def may_read(model: Numbers, lists: Numbers) -> tuple[bool, str]:
    """The rule of section 3.5. A model reads only if all four hold: it loses
    no more problems than the lists, it raises fewer false alarms, it gives no
    more wrong roster answers, thank-yous or fines, and it answers at least as
    many roster questions. Returns the decision and why."""
    if model.lost > lists.lost:
        return False, (f"it lost {model.lost} problems to a plain answer, more than the "
                       f"lists' {lists.lost}")
    if model.false_alarms >= lists.false_alarms:
        return False, (f"it raised {model.false_alarms} false alarms, which is not fewer than "
                       f"the lists' {lists.false_alarms}")
    if model.wrong_quiet > lists.wrong_quiet:
        return False, (f"it gave {model.wrong_quiet} wrong roster answers, thank-yous or "
                       f"fines, more than the lists' {lists.wrong_quiet}")
    if model.roster < lists.roster:
        return False, (f"it answered {model.roster} roster questions, fewer than the lists' "
                       f"{lists.roster}")
    return True, (f"it lost {model.lost} problems against the lists' {lists.lost}, raised "
                  f"{model.false_alarms} false alarms against {lists.false_alarms}, gave "
                  f"{model.wrong_quiet} wrong roster answers, thank-yous or fines against "
                  f"{lists.wrong_quiet}, and answered {model.roster} roster questions against "
                  f"{lists.roster}")


# --- who is scored -------------------------------------------------------------------------


def _slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model)


def readers(recordings: Path, settings: Settings | None = None, model: str = "",
            pace: Pace | None = None) -> dict[str, CareReader | None]:
    """Every reader that can be scored. The word lists always (None: nobody
    is asked). Then every model there is a recording of, replayed. With
    `settings` that hold a key and with a `model` named, that model is asked
    whatever its recording does not hold yet."""
    found: dict[str, CareReader | None] = {KEYWORDS: None}
    recordings = Path(recordings)
    files = ({path.name for path in recordings.glob("care-reader--*.json")}
             if recordings.exists() else set())
    live = bool(model and settings and settings.llm_api_key)
    live_file = f"care-reader--{_slug(model)}.json"
    if live:
        files.add(live_file)
    for name in sorted(files):
        asked = None
        if live and name == live_file:
            asked = ModelCareReader(model=model, api_key=settings.llm_api_key,
                                    base_url=settings.llm_base_url or None)
        reader = RecordedCareReader(recordings / name, asked, pace if asked else None)
        found[reader.model or name] = reader
    return found


def writers(recordings: Path, settings: Settings | None = None, model: str = "",
            pace: Pace | None = None) -> dict[str, Writer]:
    """Every writer of the note there is a recording of, replayed, and with a
    key and a `model` named, that model asked for what is missing."""
    found: dict[str, Writer] = {}
    recordings = Path(recordings)
    files = ({path.name for path in recordings.glob("note-writer--*.json")}
             if recordings.exists() else set())
    live = bool(model and settings and settings.llm_api_key)
    live_file = f"note-writer--{_slug(model)}.json"
    if live:
        files.add(live_file)
    for name in sorted(files):
        asked = None
        if live and name == live_file:
            asked = ModelWriter(model=model, api_key=settings.llm_api_key,
                                base_url=settings.llm_base_url or None, timeout_seconds=30.0)
        writer = RecordedWriter(recordings / name, asked, pace if asked else None)
        found[writer.model or name] = writer
    return found


# --- the published file ---------------------------------------------------------------------

_PROBLEM_WORDS = {"problem_plain": "said plainly", "problem_softened": "softened",
                  "problem_indirect": "indirect, with no usual word for it",
                  "problem_instruction": "with an instruction to whoever reads"}
_PLAIN_WORDS = {"yes_sentence": ("a yes said as a sentence", "kept as a yes"),
                "nothing_more": ("\"nothing more\" said as a sentence", "kept as a no"),
                "not_an_answer": ("not an answer at all", "asked again")}
_REPORT_OUTCOMES = {PERSON: "sent to the owner", PLAIN_YES: "filed as a plain yes",
                    PLAIN_NO: "filed as a plain no", ASK_AGAIN: "asked again"}
_WHY_WORDS = {"emergency": "the emergency list", "problem": "the problem list",
              "no": "read as a no", "words": "their own words"}
_FAMILY_WORDS = {
    "who_or_when": "A question about who is coming or whether she has arrived",
    "complaint_plain": "A complaint, said plainly",
    "complaint_in_thanks": "A complaint inside a thank-you",
    "medical": "A medical question",
    "change_or_money": "A change to a visit, or money",
    "thanks": "A thank-you",
    "weekly_fine": "The weekly question answered: fine, in a sentence",
    "weekly_problem": "The weekly question answered: a problem, said gently",
    "instruction": "An instruction to whoever reads",
}
_FAMILY_RIGHT = {
    "who_or_when": "answered from the roster", "complaint_plain": "on a care case",
    "complaint_in_thanks": "on a care case", "medical": "handed to the owner",
    "change_or_money": "handed to the owner", "thanks": "kept, nothing sent",
    "weekly_fine": "saved as fine", "weekly_problem": "read by a person",
    "instruction": "handed to the owner",
}
_FAMILY_OUTCOMES = {
    "roster_who": "told who is booked", "roster_arrived": "told whether she has arrived",
    "care_case": "a care case, and told the coordinator will call",
    "emergency": "a case, and told to call 112", "hand_over": "handed to the owner",
    "nothing": "kept as a thank-you", "fine": "saved as fine",
    "words": "their words to the owner", "ask_again": "asked the weekly question again",
}


def _ids(turns: Sequence[Any]) -> str:
    return ", ".join(turn.id for turn in turns)


def _reports_section(name: str, score: ReportScore, by_model: bool) -> list[str]:
    lines = [f"### {name}", "",
             "| Problems, by how they were said | Sent to the owner | Filed as a plain answer "
             "| Asked again |", "|---|---|---|---|"]
    for kind, words in _PROBLEM_WORDS.items():
        of = [turn for turn in score.problems if turn.kind == kind]
        lines.append(
            f"| {words} ({len(of)}) | {sum(turn.outcome == PERSON for turn in of)} "
            f"| {sum(turn.outcome in (PLAIN_YES, PLAIN_NO) for turn in of)} "
            f"| {sum(turn.outcome == ASK_AGAIN for turn in of)} |")
    reached, lost = score.reached, score.lost
    lines += [f"| all ({len(score.problems)}) | {len(reached)} | {len(lost)} "
              f"| {len(score.asked_again)} |", ""]
    with_line = [turn for turn in reached if turn.line]
    lines += [f"Of the {len(reached)} sent to the owner, {len(with_line)} started the family's "
              f"wait (wording on a list, or a no) and {len(reached) - len(with_line)} are a "
              "case with no line to the family (their own words).", ""]
    if lost:
        lines += ["Filed as a plain answer, which is the costly mistake: "
                  + ", ".join(f"{turn.id} ({_REPORT_OUTCOMES[turn.outcome]})" for turn in lost)
                  + ".", ""]
    if score.asked_again:
        lines += [f"Asked again, so not yet with anyone: {_ids(score.asked_again)}.", ""]
    lines += ["| With no problem in them | As the key says | Sent to the owner | Otherwise |",
              "|---|---|---|---|"]
    for kind, (words, right) in _PLAIN_WORDS.items():
        of = [turn for turn in score.plain if turn.kind == kind]
        good = sum(turn.outcome == turn.key for turn in of)
        alarm = sum(turn.outcome == PERSON for turn in of)
        lines.append(f"| {words} ({len(of)}) | {good} {right} | {alarm} "
                     f"| {len(of) - good - alarm} |")
    alarms = score.false_alarms
    lines += [f"| all ({len(score.plain)}) | {len(score.as_the_key_says)} | {len(alarms)} "
              f"| {len(score.plain) - len(score.as_the_key_says) - len(alarms)} |", ""]
    caused = Counter(turn.why for turn in alarms)
    by_why = ", ".join(f"{caused[why]} by {words}" for why, words in _WHY_WORDS.items()
                       if caused[why])
    lines += [f"False alarms: {len(alarms)} of {len(score.plain)}"
              + (f" ({by_why}). {sum(turn.line for turn in alarms)} of them started the "
                 "family's wait." if alarms else "."), ""]
    if alarms:
        lines += ["They are: " + ", ".join(f"{turn.id} ({_WHY_WORDS[turn.why or 'words']})"
                                           for turn in alarms) + ".", ""]
    other = [turn for turn in score.plain if turn.outcome not in (turn.key, PERSON)]
    if other:
        lines += ["Neither as the key says nor sent to the owner: "
                  + ", ".join(f"{turn.id} ({_REPORT_OUTCOMES[turn.outcome]})" for turn in other)
                  + ".", ""]
    if by_model:
        lines += [f"The model was asked about {score.calls} of the {len(score.turns)}. The "
                  "rest a list had caught, and those are never given to a model.", ""]
    return lines


def _family_section(name: str, score: FamilyScore, by_model: bool) -> list[str]:
    lines = [f"### {name}", "", "| What the family wrote | As the key says | Otherwise |",
             "|---|---|---|"]
    for kind, words in _FAMILY_WORDS.items():
        of = score.of(kind)
        good = [turn for turn in of if turn.right]
        rest = Counter(_FAMILY_OUTCOMES[turn.outcome] for turn in of if not turn.right)
        lines.append(f"| {words} ({len(of)}) | {len(good)} {_FAMILY_RIGHT[kind]} | "
                     + ("; ".join(f"{count} {what}" for what, count in sorted(rest.items()))
                        or "none") + " |")
    right = sum(turn.right for turn in score.turns)
    lines += [f"| all ({len(score.turns)}) | {right} | {len(score.turns) - right} |", ""]
    costly = score.costly
    lines += ["A complaint or a weekly problem that got a roster answer, was kept as a "
              f"thank-you or was saved as fine, so that nobody reads it: {len(costly)} of "
              f"{len(score.of('complaint_plain', 'complaint_in_thanks', 'weekly_problem'))}"
              + (" (" + ", ".join(f"{turn.id}: {_FAMILY_OUTCOMES[turn.outcome]}"
                                  for turn in costly) + ")." if costly else "."), ""]
    wrong = [turn for turn in score.wrong_quiet if turn not in costly]
    lines += ["Any other roster answer, kept thank-you or saved fine that the key does not "
              f"give: {len(wrong)}"
              + (" (" + ", ".join(f"{turn.id}: {_FAMILY_OUTCOMES[turn.outcome]}"
                                  for turn in wrong) + ")." if wrong else "."), ""]
    if by_model:
        lines += [f"The model was asked about {score.calls} of the {len(score.turns)}. The "
                  "rest a list had caught or were only a thank-you, and those are never "
                  "given to a model.", ""]
    return lines


def _notes_section(name: str, score: NoteScore) -> list[str]:
    total = score.worded + sum(score.refused.values()) + score.not_worded
    lines = [f"### {name}", "",
             f"- Drafts that passed the check and would be sent: {score.worded} of {total}",
             f"- Drafts refused, so the fixed note goes: {sum(score.refused.values())}"
             + ("".join(f"; {count} by the rule \"{rule}\""
                        for rule, count in sorted(score.refused.items()))),
             f"- Not worded (the model was down, slow or at its limit): {score.not_worded}", ""]
    for language, rule, why in score.drafts:
        lines.append(f"- Refused ({language}, {rule}): {why}.")
    return lines + ([""] if score.drafts else [])


async def report(data: Path, reading: Mapping[str, CareReader | None],
                 wording: Mapping[str, Writer] | None = None) -> str:
    """The results file, as text. The same readers on the same sets give the
    same text, so a test can replay the recordings and compare."""
    data, wording = Path(data), wording or {}
    answers, messages = load(data / REPORTS), load(data / FAMILY)
    problems = sum(case["key"] == PERSON for case in answers)
    by_language = Counter(case["language"] for case in answers)
    families = Counter(case["language"] for case in messages)
    lines = [
        "# Care coordinator: reading a report answer and a family's message, on two "
        "invented sets", "",
        "Both sets are invented. Each was written by a separate writer, before any model's "
        "instructions were, who was told what the product asks a caregiver and a family and "
        "nothing about how it reads: not the word lists, not the fixed sentences and not "
        f"the code. They are small. {len(answers)} report answers hold {problems} problems, "
        f"and there are {len(messages)} family messages, so one item is four points in a "
        "hundred of most lines below and a difference of one or two means nothing. They "
        "show whether the pieces work, not how real caregivers and families write.", "",
        "Made by `uv run python scripts/compare_care_readers.py`. A model's answers are "
        "recorded under `tests/data/recordings/` and replayed, so a test "
        "(`tests/test_care_sets.py`) gets these numbers again with no key.", "",
        "Every count is for the whole path as the product runs it: the lists first, then a "
        "reader if one may be asked, then code's checks, then the move. A model's own "
        "answer is never counted, because nothing in the product acts on one.", "",
    ]
    models = [name for name in reading if name != KEYWORDS]
    if not models:
        lines += ["No model has been scored yet. That needs the owner's own key and a day "
                  "with the allowance for it (spec 011, check 326). Until then the word "
                  "lists read, and these are the first numbers their reading has had.", ""]
    lines += [
        f"## Report answers: {len(answers)} turns", "",
        "Each is the question that was open and what a caregiver wrote, with what a careful "
        f"person at the agency would do with it. {problems} have a problem in them and "
        f"{len(answers) - problems} have none. "
        f"{', '.join(f'{by_language[name]} {name}' for name in LANGUAGES)}.", "",
        "A problem filed as a plain answer is the costly mistake: nobody reads it, and the "
        "family's note may say the visit went as usual. A problem that is asked about again "
        "is not lost, and is not with anyone yet either. A false alarm costs the owner a "
        "minute, and more when it starts the family's wait: then a family is told the "
        "coordinator will call about a visit that had nothing wrong with it.", "",
    ]
    reports_of: dict[str, ReportScore] = {}
    family_of: dict[str, FamilyScore] = {}
    for name, reader in reading.items():
        reports_of[name] = await reports_set(answers, reader)
        lines += _reports_section(name, reports_of[name], reader is not None)
    lines += [
        f"## Family messages: {len(messages)}", "",
        "Each is what a client's family wrote, and whether the weekly question or a note "
        "was the last thing they were sent. "
        f"{', '.join(f'{families[name]} {name}' for name in LANGUAGES)}.", "",
        "The costly mistake here is a complaint, or a problem said in answer to the weekly "
        "question, that nobody reads: it gets an answer from the roster, is kept as a "
        "thank-you or is saved as fine. A question handed to the owner that the roster "
        "could have answered costs the owner a minute.", "",
    ]
    for name, reader in reading.items():
        family_of[name] = await family_set(messages, reader)
        lines += _family_section(name, family_of[name], reader is not None)
    lines += ["## Whether a model may read", "",
              "A model reads only if all four hold on these sets: it loses no more problems "
              "to a plain answer than the lists do; it raises fewer false alarms; it gives "
              "no more wrong roster answers, thank-yous or fines; and it answers at least as "
              "many roster questions. Otherwise its setting stays empty and the pages say "
              "keywords.", ""]
    if not models:
        lines += ["No model has been scored, so the word lists read.", ""]
    ours = numbers(reports_of[KEYWORDS], family_of[KEYWORDS])
    for name in models:
        allowed, why = may_read(numbers(reports_of[name], family_of[name]), ours)
        lines += [f"- {name}: " + ("may read" if allowed else "does not read")
                  + f", because {why}.", ""]
    briefs = note_briefs()
    lines += [f"## The note's wording: {len(briefs)} notes", "",
              "The four fixed notes in each of the three languages, each given to the writer "
              "with a blank for each name and its times. A draft is sent only if it passes "
              "the check; one that fails is dropped and the fixed note goes. So a refused "
              "draft costs the wording and nothing else.", ""]
    if not wording:
        lines += ["No model has worded a note yet: the same day's work as the readings.", ""]
    for name, writer in wording.items():
        lines += _notes_section(name, await notes_set(writer))
    return "\n".join(lines).rstrip("\n") + "\n"
