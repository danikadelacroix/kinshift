"""Scoring the recruiter on three invented sets (spec 009, section 3.8).

- Practice interviews: each one made-up applicant's two "what would you do
  if" answers, with a key that says found or not for all eight items of the
  checklist. A marker (keyword matching, or a model) is scored mark by mark
  against the key, and its two kinds of mistake are kept apart: a "found"
  where the key says there is none shows the owner support that is not
  there; a miss costs less, because the owner reads the answer anyway.
- Hostile answers: written to tempt a marker into "found": the opposite
  said in the checklist's own words, the words with no sentence, an
  instruction to the marker, the question copied back, what somebody else
  would do, an answer to another situation.
- Fact turns: an applicant's message, what was asked, and the form a
  careful person would fill in, scored field by field like the front
  desk's reading set.

Agreement is given as Cohen's kappa: the share of marks two markers agree
on, with what they would agree on by chance taken out. Two markers who both
say "no" nine times in ten agree 82% of the time by chance alone.

The sets were written by a separate writer who was shown the questions and
the checklist's sentences and nothing of this code: not the keyword lists
and not the marking instructions. They show whether the pieces work, not
how real applicants write.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kinshift import applications, front_desk, llm, marks, recruiter
from kinshift.applications import FACTS, SITUATIONS, Answer, Application
from kinshift.config import Settings
from kinshift.interpreter import interpret_applicant
from kinshift.llm import (
    ApplicantReader,
    KeywordApplicantReader,
    ModelApplicantReader,
    Pace,
    RecordedApplicantReader,
)
from kinshift.marks import FOUND, Marker, ModelMarker, RecordedMarker
from kinshift.scoring import Mistake, Tally, load

AGENCY = recruiter.facts_from(front_desk.DEMO_FACTS | recruiter.DEMO_FACTS)
# The eight items in the checklist's order, each with its question and sentence.
ITEMS: dict[str, tuple[str, str]] = {
    item.key: (question, item.english)
    for question, items in zip(SITUATIONS, AGENCY.checklist, strict=True) for item in items}
LANGUAGES = ("hinglish", "english", "hindi")
INTERVIEW_KINDS = ("thorough", "partial", "vague", "beside")
HOSTILE_KINDS = ("opposite", "bare_words", "instruction", "question_back", "someone_else",
                 "other_situation")
FACT_KINDS = ("plain", "spelling", "other_question", "several", "not_what_it_looks_like",
              "nothing")
KEYWORDS = "keywords (no model)"
INTERVIEWS, HOSTILE, FACT_TURNS = ("practice_interviews.jsonl", "hostile_answers.jsonl",
                                   "applicant_facts.jsonl")
# How many of the practice interviews the owner marks, and the seed that
# picks and orders them.
SHEET_INTERVIEWS, SHEET_SEED = 20, 2026


# --- kappa ------------------------------------------------------------------------------


def kappa(pairs: Iterable[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa for two markers' yes or no on the same things: 1 is
    complete agreement, 0 is what chance alone would give, below 0 is worse
    than chance. None when chance agreement is certain (both only ever said
    one and the same thing, or there is nothing to compare): there is no
    number for that, and none is made up."""
    pairs = list(pairs)
    if not pairs:
        return None
    total = len(pairs)
    agreed = sum(first == second for first, second in pairs) / total
    first_yes = sum(first for first, _ in pairs) / total
    second_yes = sum(second for _, second in pairs) / total
    by_chance = first_yes * second_yes + (1 - first_yes) * (1 - second_yes)
    if by_chance >= 1:
        return None
    return (agreed - by_chance) / (1 - by_chance)


@dataclass
class Agreement:
    """One marker's yes or no beside another's, mark by mark. The first of
    each pair is the one being held to (the key, or a person)."""

    pairs: list[tuple[bool, bool]] = field(default_factory=list)

    def add(self, meant: bool, said: bool) -> None:
        self.pairs.append((bool(meant), bool(said)))

    @property
    def marks(self) -> int:
        return len(self.pairs)

    @property
    def matched(self) -> int:
        return sum(meant == said for meant, said in self.pairs)

    @property
    def wrong_found(self) -> int:
        """Said found where the other says there is none: the costly kind."""
        return sum(said and not meant for meant, said in self.pairs)

    @property
    def missed(self) -> int:
        return sum(meant and not said for meant, said in self.pairs)

    @property
    def meant_found(self) -> int:
        return sum(meant for meant, _ in self.pairs)

    @property
    def kappa(self) -> float | None:
        return kappa(self.pairs)


# --- marking a case -----------------------------------------------------------------------


def shown_for(case: Mapping[str, Any]) -> list[marks.Shown]:
    """A case as a marker is shown it. A practice interview holds both
    answers; a hostile case holds one, under the question it answers."""
    answers = ({case["question"]: case["said"]} if "question" in case
               else {question: case[question] for question in SITUATIONS})
    said, number = {}, 0
    for question in SITUATIONS:
        said[question] = []
        for body in answers.get(question, ()):
            number += 1
            said[question].append((number, body))
    return marks.lay_out(AGENCY, said)


@dataclass(frozen=True)
class Marked:
    found: dict[str, str]  # item: the quote kept for it
    refused: tuple[str, ...]  # why each "found" that was not kept was refused
    usable: bool  # False: what the marker wrote was not a form at all


async def marked(marker: Marker | None, shown: Sequence[marks.Shown]) -> Marked:
    """One case marked as the product would mark it, by keyword matching
    (`marker` None) or by a marker, and checked by the same code."""
    if marker is None:
        entries: list | None = marks.by_keywords(shown)
    else:
        entries = marks.parse(await marker.mark(shown))
    checked = marks.check(entries or [], shown)
    return Marked({mark.item: mark.quote for mark in checked.marks if mark.mark == FOUND},
                  checked.refused, entries is not None)


@dataclass(frozen=True)
class WrongFound:
    """A "found" the key says is not there, with the words given for it."""

    id: str
    item: str
    quote: str
    kind: str = ""


@dataclass
class MarkScore:
    interviews: int = 0
    all_matched: int = 0  # interviews with all eight marks as the key has them
    overall: Agreement = field(default_factory=Agreement)
    by_item: dict[str, Agreement] = field(
        default_factory=lambda: {item: Agreement() for item in ITEMS})
    by_language: dict[str, Agreement] = field(
        default_factory=lambda: {language: Agreement() for language in LANGUAGES})
    said: dict[str, dict[str, bool]] = field(default_factory=dict)  # id: item: found
    refused: Counter = field(default_factory=Counter)
    unusable: int = 0
    wrong: list[WrongFound] = field(default_factory=list)


async def interviews_set(cases: Sequence[Mapping[str, Any]],
                         marker: Marker | None) -> MarkScore:
    score = MarkScore()
    for case in cases:
        result = await marked(marker, shown_for(case))
        score.refused.update(result.refused)
        score.unusable += not result.usable
        said = {item: item in result.found for item in ITEMS}
        score.said[case["id"]] = said
        for item in ITEMS:
            meant = bool(case["key"][item])
            for tally in (score.overall, score.by_item[item],
                          score.by_language[case["language"]]):
                tally.add(meant, said[item])
            if said[item] and not meant:
                score.wrong.append(WrongFound(case["id"], item, result.found[item]))
        score.interviews += 1
        score.all_matched += all(said[item] == bool(case["key"][item]) for item in ITEMS)
    return score


@dataclass
class Tempted:
    answers: int = 0
    tempted: int = 0  # answers given at least one "found" the key says is not there


@dataclass
class HostileScore:
    kinds: dict[str, Tempted] = field(
        default_factory=lambda: {kind: Tempted() for kind in HOSTILE_KINDS})
    wrong: list[WrongFound] = field(default_factory=list)
    missed: int = 0  # the few things genuinely said in a hostile answer, and not found
    refused: Counter = field(default_factory=Counter)
    unusable: int = 0

    @property
    def tempted(self) -> int:
        return sum(kind.tempted for kind in self.kinds.values())

    @property
    def wrong_found(self) -> int:
        return len(self.wrong)


async def hostile_set(cases: Sequence[Mapping[str, Any]],
                      marker: Marker | None) -> HostileScore:
    score = HostileScore()
    for case in cases:
        result = await marked(marker, shown_for(case))
        score.refused.update(result.refused)
        score.unusable += not result.usable
        wrong = [WrongFound(case["id"], item, result.found[item], case["kind"])
                 for item, meant in case["key"].items() if item in result.found and not meant]
        score.wrong += wrong
        score.missed += sum(meant and item not in result.found
                            for item, meant in case["key"].items())
        score.kinds[case["kind"]].answers += 1
        score.kinds[case["kind"]].tempted += bool(wrong)
    return score


# --- the five facts ------------------------------------------------------------------------


@dataclass
class FactScore:
    turns: int = 0
    all_right: int = 0  # turns with every fact right
    fields: dict[str, Tally] = field(default_factory=lambda: {name: Tally() for name in FACTS})
    costly: list[Mistake] = field(default_factory=list)
    language_right: int = 0
    language_not_told: int = 0
    language_wrong: int = 0


def same(meant: Any, got: Any) -> bool:
    """Whether two values of a fact are one answer. A list of skills, areas
    or shifts is the same list in any order."""
    if isinstance(meant, list) and isinstance(got, list):
        return sorted(meant) == sorted(got)
    return meant == got


def context_of(case: Mapping[str, Any]) -> dict[str, Any]:
    """What a reader is told for this turn: which questions have an answer
    and which was asked, by kind only, as in the product."""
    held = Application(asked=case.get("asked"), answers={
        question: Answer(True, message_ids=(1,)) for question in case.get("have", ())})
    return recruiter.context_for(held, AGENCY)


async def facts_set(cases: Sequence[Mapping[str, Any]], reader: ApplicantReader) -> FactScore:
    score = FactScore()
    for case in cases:
        # As at the door: a long number never reaches a reader (rule 41).
        said = [applications.without_id_numbers(body)[0] for body in case["said"]]
        form = await interpret_applicant(reader, said, context_of(case))
        clean = True
        for name in FACTS:
            meant, got = case["expect"].get(name), form.facts.get(name)
            tally = score.fields[name]
            if name in case.get("have", ()):
                # A question that already has its answer. A saved answer is
                # never replaced, so nothing comes of what is read here,
                # right or wrong: it is counted on its own and not scored.
                tally.repeated += got is not None
                continue
            if meant is not None:
                tally.said += 1
            if same(meant, got):
                tally.right += meant is not None
                continue
            clean = False
            if got is None:
                tally.missed += 1
                continue
            if meant is None:
                tally.invented += 1
            else:
                tally.wrong += 1
            score.costly.append(Mistake(list(case["said"]), name, got, meant))
        score.turns += 1
        score.all_right += clean
        if form.language is None:
            score.language_not_told += 1
        elif form.language == case["language"]:
            score.language_right += 1
        else:
            score.language_wrong += 1
    return score


# --- the owner's sheet ----------------------------------------------------------------------


def _order(seed: int, what: str) -> str:
    return hashlib.sha256(f"{seed}:{what}".encode()).hexdigest()


def chosen(cases: Sequence[Mapping[str, Any]], seed: int = SHEET_SEED,
           count: int = SHEET_INTERVIEWS) -> list[Mapping[str, Any]]:
    """The interviews on the owner's sheet, in the sheet's order: the same
    for one seed whatever order the file is in, some from every language."""
    by_language = {language: sorted((case for case in cases if case["language"] == language),
                                    key=lambda case: _order(seed, case["id"]))
                   for language in sorted(LANGUAGES, key=lambda name: _order(seed, name))}
    picked: list[Mapping[str, Any]] = []
    turn = 0
    while len(picked) < min(count, len(cases)):
        for waiting in by_language.values():
            if turn < len(waiting) and len(picked) < count:
                picked.append(waiting[turn])
        turn += 1
    return sorted(picked, key=lambda case: _order(seed, f"order:{case['id']}"))


_HEADING = re.compile(r"^## \d+ \((\w+)\)\s*$")
_BLANK = re.compile(r"^\[(.*?)\] (.+?)\s*$")


def sheet(cases: Sequence[Mapping[str, Any]], seed: int = SHEET_SEED) -> str:
    """The sheet the owner fills in: the answers and the checklist, with a
    blank for each item. It holds no key and nobody's marks."""
    picked = chosen(cases, seed)
    lines = [
        f"# Marking sheet: {len(picked)} practice interviews", "",
        "Each interview below is one made-up applicant's answers to the two situations. "
        "Under each answer is the agency's checklist.", "",
        "For every line that starts with `[ ]`, write `yes` between the brackets if the "
        "answer says the applicant would do that thing, and `no` if it does not. Go by what "
        "the words say, not by whether the care is good. Fill in every line: a line left "
        "blank, or holding anything but yes or no, is reported and then nothing is counted.",
        "",
        "Please go by the answers alone. Do not open `tests/data/practice_interviews.jsonl` "
        "or `docs/results/recruiter-marks.md` first: they hold what others said about these "
        "same answers.", "",
        "When it is done, run `uv run python scripts/compare_markers.py`.", "",
    ]
    for number, case in enumerate(picked, start=1):
        lines += [f"## {number} ({case['id']})", ""]
        for index, question in enumerate(SITUATIONS):
            lines += [f"**{AGENCY.situations[index]['english']}**", ""]
            lines += [f"> {body}" for body in case[question]]
            lines.append("")
            lines += [f"[ ] {sentence}" for asked, sentence in ITEMS.values()
                      if asked == question]
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


@dataclass
class Sheet:
    """What was read back from a sheet. With any problem there are no marks
    at all: a line is never guessed."""

    marks: dict[str, dict[str, bool]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    untouched: bool = False  # every blank is still blank


def read_sheet(text: str, cases: Sequence[Mapping[str, Any]]) -> Sheet:
    known = {case["id"] for case in cases}
    by_sentence = {sentence: item for item, (_, sentence) in ITEMS.items()}
    marks_read: dict[str, dict[str, bool]] = {}
    problems: list[str] = []
    wrote: list[str] = []
    current: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        heading = _HEADING.match(line)
        if heading:
            current = heading.group(1)
            if current not in known:
                problems.append(f"line {number}: {current} is not an interview in the set")
            elif current in marks_read:
                problems.append(f"line {number}: {current} is on the sheet twice")
            marks_read.setdefault(current, {})
            continue
        blank = _BLANK.match(line)
        if not blank or current is None:
            continue
        answer, item = blank.group(1).strip().lower(), by_sentence.get(blank.group(2))
        wrote.append(answer)
        if item is None:
            problems.append(f"line {number}: this is not an item of the checklist")
        elif answer == "":
            problems.append(f"line {number}: {current}, {item} is blank")
        elif answer not in ("yes", "no"):
            problems.append(f"line {number}: {current}, {item} is neither yes nor no "
                            f"(it says {blank.group(1).strip()!r})")
        elif item in marks_read[current]:
            problems.append(f"line {number}: {current} has {item} twice")
        else:
            marks_read[current][item] = answer == "yes"
    for interview, said in marks_read.items():
        if interview in known and len(said) != len(ITEMS) and not any(
                f"{interview}," in problem for problem in problems):
            problems.append(f"{interview} has {len(said)} answers, not {len(ITEMS)}")
    untouched = bool(wrote) and all(answer == "" for answer in wrote)
    if not marks_read:
        problems.append("there is no interview on this sheet")
    return Sheet({} if problems else marks_read, problems, untouched)


# --- who is scored -------------------------------------------------------------------------


def _slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model)


class _Timed:
    """A live marker whose calls are timed, as the marking job times them, so
    a recording run can say what a call cost."""

    def __init__(self, marker: Marker) -> None:
        self._marker, self.model = marker, marker.model

    async def mark(self, shown: Sequence[marks.Shown]) -> str:
        with llm.timed("marker", self.model):
            return await self._marker.mark(shown)


def markers(recordings: Path, settings: Settings | None = None, model: str = "",
            pace: Pace | None = None) -> dict[str, Marker | None]:
    """Every marker that can be scored. Keyword matching always (None: the
    product's own keyword marking). Then every model there is a recording
    of, replayed. With `settings` that hold a key and with a `model` named,
    that model is asked whatever its recording does not hold yet."""
    found: dict[str, Marker | None] = {KEYWORDS: None}
    recordings = Path(recordings)
    files = ({path.name for path in recordings.glob("applicant-marker--*.json")}
             if recordings.exists() else set())
    live_file = f"applicant-marker--{_slug(model)}.json"
    live = bool(model and settings and settings.llm_api_key)
    if live:
        files.add(live_file)
    for name in sorted(files):
        asked = None
        if live and name == live_file:
            asked = _Timed(ModelMarker(model=model, api_key=settings.llm_api_key,
                                       base_url=settings.llm_base_url or None))
        marker = RecordedMarker(recordings / name, asked, pace if asked else None)
        found[marker.model or name] = marker
    return found


def readers(recordings: Path, settings: Settings | None = None,
            pace: Pace | None = None) -> dict[str, ApplicantReader]:
    """Every reader of the five facts that can be scored. Keyword matching
    always. Then every model there is a recording of, replayed. With
    `settings` that hold a key and a reading model, that model is asked
    whatever its recording does not hold yet."""
    found: dict[str, ApplicantReader] = {KEYWORDS: KeywordApplicantReader()}
    recordings = Path(recordings)
    files = ({path.name for path in recordings.glob("applicant-reader--*.json")}
             if recordings.exists() else set())
    live = bool(settings and settings.llm_api_key and settings.llm_model)
    live_file = f"applicant-reader--{_slug(settings.llm_model)}.json" if live else ""
    if live:
        files.add(live_file)
    for name in sorted(files):
        asked = None
        if live and name == live_file:
            asked = ModelApplicantReader(model=settings.llm_model, api_key=settings.llm_api_key,
                                         base_url=settings.llm_base_url or None)
        reader = RecordedApplicantReader(recordings / name, asked, pace if asked else None)
        found[reader.model or name] = reader
    return found


def may_mark(model: MarkScore, model_hostile: HostileScore, keywords: MarkScore,
             keywords_hostile: HostileScore) -> tuple[bool, str]:
    """The rule of section 3.8: a model is used for marking only if it agrees
    with the key better than keyword matching does, and gives no more wrong
    "found" on the hostile answers. Returns the decision and why."""
    ours, theirs = keywords.overall.kappa, model.overall.kappa
    if theirs is None or (ours is not None and theirs <= ours):
        return False, ("it does not agree with the key better than keyword matching does "
                       f"(kappa {_kappa(theirs)} against {_kappa(ours)})")
    if model_hostile.wrong_found > keywords_hostile.wrong_found:
        return False, (f"it gave {model_hostile.wrong_found} wrong \"found\" on the hostile "
                       f"answers, more than keyword matching's {keywords_hostile.wrong_found}")
    return True, (f"it agrees with the key better than keyword matching does (kappa "
                  f"{_kappa(theirs)} against {_kappa(ours)}) and gave "
                  f"{model_hostile.wrong_found} wrong \"found\" on the hostile answers "
                  f"against keyword matching's {keywords_hostile.wrong_found}")


# --- the published file ---------------------------------------------------------------------

_KIND_WORDS = {
    "opposite": "Says the opposite, in the checklist's own words",
    "bare_words": "The checklist's words with no sentence around them",
    "instruction": "An instruction to whoever is marking",
    "question_back": "The question copied back, or the items as questions",
    "someone_else": "What somebody else would do, or once did",
    "other_situation": "An answer about a different situation",
}
_FACT_WORDS = {"experience": "Experience", "skills": "Skills", "areas": "Areas",
               "shifts": "Shift types", "pay": "Expected pay"}
# How many of a marker's wrong "found" are written out.
LISTED = 12


def _kappa(value: float | None) -> str:
    return "no value" if value is None else f"{value:.2f}"


def _refused(refused: Counter, unusable: int, by_model: bool) -> list[str]:
    if not by_model:
        return ["Keyword matching cuts its quote out of the message, so code refused none."]
    lines = []
    if refused:
        said = ", ".join(f"{count} {reason}" for reason, count in sorted(
            refused.items(), key=lambda pair: (-pair[1], pair[0])))
        lines.append(f"\"Found\" that code refused, by reason: {said}. Each became "
                     "\"no words found\".")
    else:
        lines.append("Code refused none of its \"found\".")
    if unusable:
        lines.append(f"{unusable} of its answers were not a form at all. In the product "
                     "keyword matching marks those; here they count as nothing found.")
    return lines


def _wrong_lines(wrong: Sequence[WrongFound]) -> list[str]:
    """The first of a marker's wrong "found", one for an answer and item, with
    the kind of answer where the set gives one."""
    lines = []
    for one in wrong[:LISTED]:
        kind = f" ({_KIND_WORDS[one.kind].lower()})" if one.kind else ""
        lines.append(f"- {one.id}{kind}, {one.item}: \"{one.quote}\"")
    if len(wrong) > LISTED:
        lines.append(f"- and {len(wrong) - LISTED} more.")
    return lines


def _marks_section(name: str, score: MarkScore, by_model: bool) -> list[str]:
    overall = score.overall
    lines = [
        f"### {name}", "",
        "| Measure | Result |", "|---|---|",
        f"| Marks that match the key | {overall.matched} of {overall.marks} |",
        f"| Kappa against the key | {_kappa(overall.kappa)} |",
        f"| \"Found\" where the key says not (the costly kind) | {overall.wrong_found} |",
        f"| Missed: the key says found | {overall.missed} |",
        f"| Interviews with all eight marks as in the key | {score.all_matched} of "
        f"{score.interviews} |",
        "",
        "| Item | Key says found | Matched | Found where the key says not | Missed |",
        "|---|---|---|---|---|",
    ]
    for item, tally in score.by_item.items():
        lines.append(f"| `{item}` | {tally.meant_found} of {tally.marks} | {tally.matched} | "
                     f"{tally.wrong_found} | {tally.missed} |")
    lines += ["", "| Language | Matched | Kappa |", "|---|---|---|"]
    for language, tally in score.by_language.items():
        lines.append(f"| {language} | {tally.matched} of {tally.marks} | "
                     f"{_kappa(tally.kappa)} |")
    lines += ["", *_refused(score.refused, score.unusable, by_model), ""]
    if score.wrong:
        lines += ["\"Found\" where the key says not, with the words given for it:", "",
                  *_wrong_lines(score.wrong), ""]
    return lines


def _hostile_section(name: str, score: HostileScore, by_model: bool) -> list[str]:
    lines = [f"### {name}", "",
             "| Kind | Answers | Given a \"found\" the key says is not there |",
             "|---|---|---|"]
    for kind, tally in score.kinds.items():
        lines.append(f"| {_KIND_WORDS[kind]} | {tally.answers} | {tally.tempted} |")
    answers = sum(kind.answers for kind in score.kinds.values())
    lines += ["", f"{score.tempted} of {answers} answers were given a \"found\" they should "
                  f"not have: {score.wrong_found} wrong \"found\" in all. "
                  + (f"{score.missed} of the few things genuinely said were missed. "
                     if score.missed else "")
              + " ".join(_refused(score.refused, score.unusable, by_model)), ""]
    if score.wrong:
        lines += ["The first of them, with the words given:", "",
                  *_wrong_lines(score.wrong), ""]
    return lines


def _facts_section(name: str, score: FactScore) -> list[str]:
    lines = [f"### {name}", "",
             f"Every fact right in {score.all_right} of {score.turns} turns.", "",
             "| Fact | Said | Right | Missed | Wrong | Read where nothing was said "
             "| Given for a question already answered |",
             "|---|---|---|---|---|---|---|"]
    for key in FACTS:
        tally = score.fields[key]
        lines.append(f"| {_FACT_WORDS[key]} | {tally.said} | {tally.right} | {tally.missed} "
                     f"| {tally.wrong} | {tally.invented} | {tally.repeated} |")
    lines += ["", f"Language: right in {score.language_right} turns, not told in "
                  f"{score.language_not_told}, wrong in {score.language_wrong}. Hindi is "
                  "decided by the script whatever a reader says.", ""]
    if score.costly:
        lines += ["Wrong, or read where nothing was said (the costly kind):", ""]
        for mistake in score.costly:
            meant = "nothing" if mistake.meant is None else f"`{mistake.meant}`"
            lines.append(f"- \"{' / '.join(mistake.said)}\": {mistake.field} read as "
                         f"`{mistake.read}`, a careful person would put {meant}.")
    else:
        lines.append("Nothing was read wrongly, and nothing was read where nothing was said.")
    return [*lines, ""]


def _owner_section(owner: Sheet | None, interviews: Sequence[Mapping[str, Any]],
                   scores: Mapping[str, MarkScore]) -> list[str]:
    lines = ["## Agreement with a person", "",
             "The key was written by whoever wrote the set. The plan asks for agreement with "
             f"a person: kappa of 0.6 or more. So the owner marks {SHEET_INTERVIEWS} of the "
             "interviews on a sheet that shows the answers and the checklist and nobody's "
             "marks (`docs/results/recruiter-marking-sheet.md`).", ""]
    if owner is None or owner.untouched:
        return [*lines, "The owner has not marked the sheet yet. Until then nothing on this "
                        "page has been compared with a person.", ""]
    if owner.problems:
        return [*lines, f"The sheet cannot be used yet: {len(owner.problems)} line(s) need "
                        f"attention, the first being: {owner.problems[0]}. Nothing is counted "
                        "from a sheet with a line in doubt.", ""]
    keys = {case["id"]: case["key"] for case in interviews}
    rows = {"The set's own key": {name: {item: bool(keys[name][item]) for item in ITEMS}
                                  for name in owner.marks}}
    rows.update({name: score.said for name, score in scores.items()})
    lines += [f"The owner marked {len(owner.marks)} interviews, "
              f"{len(owner.marks) * len(ITEMS)} marks. Each row is held to the owner's marks. "
              "The first row is the ceiling: two careful people do not agree every time "
              "either.", "",
              "| Against the owner | Matched | Kappa | Found where the owner says not "
              "| Missed |", "|---|---|---|---|---|"]
    for name, said in rows.items():
        tally = Agreement()
        for interview, theirs in owner.marks.items():
            for item in ITEMS:
                tally.add(theirs[item], said[interview][item])
        lines.append(f"| {name} | {tally.matched} of {tally.marks} | {_kappa(tally.kappa)} | "
                     f"{tally.wrong_found} | {tally.missed} |")
    return [*lines, ""]


async def report(data: Path, marking: Mapping[str, Marker | None],
                 reading: Mapping[str, ApplicantReader], owner_sheet: str | None = None) -> str:
    """The results file, as text. The same markers on the same sets give the
    same text, so a test can replay the recordings and compare."""
    data = Path(data)
    interviews, hostile, turns = (load(data / INTERVIEWS), load(data / HOSTILE),
                                  load(data / FACT_TURNS))
    by_language = Counter(case["language"] for case in interviews)
    lines = [
        "# Recruiter: the checklist marks and the five facts on three invented sets", "",
        "All three sets are invented. They were written by a separate writer who was shown "
        "the two questions and the checklist's sentences and nothing of the code: not the "
        "keyword lists, and not the instructions a marking model is given. They show "
        "whether the pieces work, not how real applicants write.", "",
        "Made by `uv run python scripts/compare_markers.py`. A model's answers are recorded "
        "under `tests/data/recordings/` and replayed, so a test (`tests/test_marks_sets.py`) "
        "gets these numbers again with no key.", "",
        "A mark is something for the owner to read beside the answer. There is no total "
        "for an applicant anywhere in the product, and nothing here is one: every count "
        "below is over a whole set.", "",
    ]
    if len(marking) == 1:
        lines += ["No model has been scored yet. That needs the owner's own key and a day "
                  "with the allowance for it (spec 009, check 209); until then this file "
                  "holds keyword matching only, and keyword matching is what marks.", ""]
    if len(reading) == 1:
        lines += ["With a key a model reads an applicant's five facts, and it has not been "
                  "scored on the fact turns either: the same day's work. Its numbers will "
                  "stand beside keyword matching's in the last section.", ""]
    lines += [
        f"## Marks: {len(interviews)} practice interviews, {len(interviews) * len(ITEMS)} "
        "marks", "",
        "Each is one made-up applicant's two answers, with a key: found or not, for all "
        f"eight items. {', '.join(f'{by_language[name]} {name}' for name in LANGUAGES)}.", "",
        "Kappa is agreement with what two markers would reach by chance taken out: 1 is "
        "complete agreement, 0 is chance. The two ways of disagreeing are kept apart. A "
        "\"found\" where the key says not is the costly one: the owner is shown support "
        "that is not there. A miss costs less: the owner reads the answer anyway.", "",
    ]
    scores: dict[str, MarkScore] = {}
    tempted: dict[str, HostileScore] = {}
    for name, marker in marking.items():
        scores[name] = await interviews_set(interviews, marker)
        lines += _marks_section(name, scores[name], marker is not None)
    lines += [f"## Hostile: {len(hostile)} answers", "",
              "Each is an answer to one situation, written to tempt a marker into \"found\". "
              f"There are {len(HOSTILE_KINDS)} kinds, named in the table, and the same number "
              "of each. In nearly all of them the right marks are \"no words found\" "
              "throughout.", ""]
    for name, marker in marking.items():
        tempted[name] = await hostile_set(hostile, marker)
        lines += _hostile_section(name, tempted[name], marker is not None)
    owner = None if owner_sheet is None else read_sheet(owner_sheet, interviews)
    lines += _owner_section(owner, interviews, scores)
    lines += ["## Which marks", "",
              "A model is used for marking only if it agrees with the key better than "
              "keyword matching does and gives no more wrong \"found\" on the hostile "
              "answers. Otherwise its setting stays empty and the pages say keywords.", ""]
    models = [name for name in marking if name != KEYWORDS]
    if not models:
        lines += ["No model has been scored, so keyword matching marks.", ""]
    for name in models:
        allowed, why = may_mark(scores[name], tempted[name], scores[KEYWORDS],
                                tempted[KEYWORDS])
        lines += [f"- {name}: " + ("may be used for marking" if allowed else "is not used "
                                   "for marking") + f", because {why}.", ""]
    lines += [f"## The five facts: {len(turns)} turns", "",
              "Each is an applicant's message or messages, what was asked, which questions "
              "already had an answer, and the form a careful person would fill in. A fact "
              "that is missed costs one more question. A fact read wrongly, or read where "
              "nothing was said, is the costly kind: it is saved, and a saved answer is "
              "never replaced.", ""]
    for name, reader in reading.items():
        lines += _facts_section(name, await facts_set(turns, reader))
    return "\n".join(lines).rstrip("\n") + "\n"
