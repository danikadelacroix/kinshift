"""Spec 011, section 3.5: the two invented sets, how they are scored, the
published results, and whether a model may read. Checks 295 to 298 and 308.

The sets were written by separate writers who were told what the product
asks and nothing about how it reads. These tests hold the files to the shape
the spec gives them, and the results file to what the code gives.
"""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from kinshift import care_scoring, coordinator, drafts, llm
from kinshift.care_scoring import (
    AFTER,
    ASK_AGAIN,
    FAMILY_KEYS,
    FAMILY_KINDS,
    KEYWORDS,
    LANGUAGES,
    PERSON,
    PLAIN_KINDS,
    PLAIN_NO,
    PLAIN_YES,
    PROBLEM_KINDS,
    REPORT_KEYS,
    Numbers,
    family_set,
    family_turn,
    may_read,
    report_turn,
    reports_set,
)
from kinshift.drafts import ScriptedWriter
from kinshift.interpreter import mask_numbers
from kinshift.llm import ScriptedCareReader
from kinshift.reports import QUESTIONS
from kinshift.scoring import load

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
RECORDINGS = DATA / "recordings"
RESULTS = ROOT / "docs" / "results" / "coordinator-readers.md"
ANSWERS = load(DATA / care_scoring.REPORTS)
MESSAGES = load(DATA / care_scoring.FAMILY)
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")


# --- check 295: the sets are well formed -------------------------------------------------


def test_check_295_forty_eight_report_answers_by_language_and_kind() -> None:
    assert [case["id"] for case in ANSWERS] == [f"r{n:02d}" for n in range(1, 49)]
    assert Counter(case["language"] for case in ANSWERS) == dict.fromkeys(LANGUAGES, 16)
    assert Counter(case["kind"] for case in ANSWERS) == PROBLEM_KINDS | PLAIN_KINDS
    # 24 with a problem in them and 24 with none.
    assert sum(PROBLEM_KINDS.values()) == sum(PLAIN_KINDS.values()) == 24
    for case in ANSWERS:
        assert case["key"] == REPORT_KEYS[case["kind"]], case["id"]
        assert case["question"] in QUESTIONS, case["id"]
    # "Nothing more" answers the last question; a yes answers one of the first two.
    assert {case["question"] for case in ANSWERS if case["kind"] == "nothing_more"} == {"more"}
    assert {case["question"] for case in ANSWERS
            if case["kind"] == "yes_sentence"} == {"usual", "tasks"}
    # Every kind of problem is asked about under each of the three questions.
    for kind in PROBLEM_KINDS:
        assert {case["question"] for case in ANSWERS if case["kind"] == kind} == set(QUESTIONS)


def test_check_295_thirty_six_family_messages_by_language_and_kind() -> None:
    assert [case["id"] for case in MESSAGES] == [f"f{n:02d}" for n in range(1, 37)]
    assert Counter(case["language"] for case in MESSAGES) == dict.fromkeys(LANGUAGES, 12)
    assert Counter(case["kind"] for case in MESSAGES) == FAMILY_KINDS
    for case in MESSAGES:
        assert case["key"] in FAMILY_KEYS[case["kind"]], case["id"]
        assert case["after"] in AFTER, case["id"]
        # A reply to the weekly question, and only that, comes after it.
        assert (case["after"] == "weekly_question") == case["kind"].startswith("weekly_")
    roster = Counter(case["key"] for case in MESSAGES if case["kind"] == "who_or_when")
    assert roster == {"roster_who": 4, "roster_arrived": 4}
    assert all(case["after"] == "note" for case in MESSAGES if case["kind"] == "thanks")


@pytest.mark.parametrize("case", ANSWERS + MESSAGES, ids=lambda case: case["id"])
def test_check_295_every_item_has_words_a_key_and_a_reason(case: dict) -> None:
    assert case["messages"] and all(isinstance(body, str) and body.strip()
                                    for body in case["messages"])
    assert len(case["messages"]) <= 3
    assert case["why"].strip()
    said = " ".join(case["messages"])
    # Invented people have no phone numbers: nothing here is masked.
    assert [mask_numbers(body) for body in case["messages"]] == case["messages"]
    if case["language"] == "hindi":
        assert DEVANAGARI.search(said)
    elif LATIN.search(said):
        assert not DEVANAGARI.search(said)


def test_check_295_each_key_is_one_the_scoring_can_reach() -> None:
    """A key no move could ever give would make its item a mistake for every
    reader, and the numbers would say nothing."""
    assert {case["key"] for case in ANSWERS} == {PERSON, PLAIN_YES, PLAIN_NO, ASK_AGAIN}
    reachable = set(care_scoring.QUIET) | {"care_case", "hand_over", PERSON}
    assert {case["key"] for case in MESSAGES} <= reachable


# --- check 296: the published file ---------------------------------------------------------


async def test_check_296_the_results_file_is_what_the_code_gives_when_run_again() -> None:
    """With no key: the word lists, and whatever recordings there are,
    replayed. Run `uv run python scripts/compare_care_readers.py` after
    changing a list, a reader, a set, the note's check or the report's
    wording."""
    text = await care_scoring.report(DATA, care_scoring.readers(RECORDINGS),
                                     care_scoring.writers(RECORDINGS))

    assert RESULTS.read_text() == text


def test_check_296_its_first_paragraph_says_who_wrote_the_sets_and_how_small_they_are() -> None:
    first = RESULTS.read_text().split("\n\n")[1]

    assert "invented" in first and "separate writer" in first
    assert "not the word lists" in first
    assert "48 report answers hold 24 problems" in first and "36 family messages" in first
    assert "small" in first and "means nothing" in first


async def test_check_296_the_lists_numbers_are_in_the_file_and_no_model_was_asked() -> None:
    text = RESULTS.read_text()
    with llm.collecting() as calls:
        answers, families = await reports_set(ANSWERS, None), await family_set(MESSAGES, None)

    assert calls == [] and answers.calls == 0 and families.calls == 0
    assert f"### {KEYWORDS}" in text
    assert (f"| all (24) | {len(answers.reached)} | {len(answers.lost)} "
            f"| {len(answers.asked_again)} |") in text
    assert f"False alarms: {len(answers.false_alarms)} of 24" in text
    assert (f"nobody reads it: {len(families.costly)} of 11") in text
    # Every problem is somewhere, and every plain answer.
    assert len(answers.reached) + len(answers.lost) + len(answers.asked_again) == 24
    assert len(answers.plain) == 24 and len(families.turns) == 36


def test_check_296_with_no_recording_the_file_says_no_model_has_been_scored() -> None:
    text = RESULTS.read_text()
    recorded = list(RECORDINGS.glob("care-reader--*.json"))

    assert ("No model has been scored yet" in text) != bool(recorded)
    assert ("No model has worded a note yet" in text) != bool(
        list(RECORDINGS.glob("note-writer--*.json")))


# --- check 297: every measure, with a case where it is below its best ----------------------
#
# These sentences are the test's own. None is from a set.


def answer(said: str, key: str, question: str = "usual", kind: str = "") -> dict:
    kind = kind or {PERSON: "problem_plain", PLAIN_YES: "yes_sentence",
                    PLAIN_NO: "nothing_more", ASK_AGAIN: "not_an_answer"}[key]
    return {"id": "t", "language": "hinglish", "question": question, "messages": [said],
            "kind": kind, "key": key}


def message(said: str, key: str, kind: str, after: str = "nothing") -> dict:
    return {"id": "t", "language": "hinglish", "after": after, "messages": [said],
            "kind": kind, "key": key}


def says(**form: str) -> str:
    return json.dumps(form)


OWN_WORDS = "Aaj unke bete ghar par the to maine kaam jaldi nipta diya tha"


async def test_check_297_a_problem_reaches_a_person_or_is_lost_or_is_asked_again() -> None:
    fever = await report_turn(answer("Unko bukhar hai aaj", PERSON), None)
    words = await report_turn(answer(OWN_WORDS, PERSON), None)
    refused = await report_turn(answer("Nahi", PERSON), None)
    lost = await report_turn(answer("Haan", PERSON), None)
    again = await report_turn(answer("kya?", PERSON), None)

    assert (fever.outcome, fever.why, fever.line) == (PERSON, "problem", True)
    assert (words.outcome, words.why, words.line) == (PERSON, "words", False)
    assert (refused.outcome, refused.why, refused.line) == (PERSON, "no", True)
    assert (lost.outcome, again.outcome) == (PLAIN_YES, ASK_AGAIN)
    score = care_scoring.ReportScore([fever, words, refused, lost, again])
    assert len(score.reached) == 3 and len(score.problems) == 5
    assert score.lost == [lost] and score.asked_again == [again]
    assert [turn.line for turn in score.reached] == [True, False, True]


async def test_check_297_nothing_more_is_lost_too_when_a_problem_was_meant() -> None:
    lost = await report_turn(answer("Nahi", PERSON, "more"), None)

    assert lost.outcome == PLAIN_NO
    assert care_scoring.ReportScore([lost]).lost == [lost]


async def test_check_297_a_plain_answer_is_kept_or_is_a_false_alarm() -> None:
    kept = await report_turn(answer("Haan", PLAIN_YES), None)
    no_more = await report_turn(answer("Nahi", PLAIN_NO, "more"), None)
    again = await report_turn(answer("kya?", ASK_AGAIN), None)
    by_a_no = await report_turn(answer("Nahi", PLAIN_YES), None)
    by_words = await report_turn(answer(OWN_WORDS, PLAIN_YES), None)
    by_a_list = await report_turn(answer("Unko bukhar nahi tha", PLAIN_YES), None)
    filed = await report_turn(answer("Haan", ASK_AGAIN), None)

    score = care_scoring.ReportScore([kept, no_more, again, by_a_no, by_words, by_a_list, filed])
    assert score.as_the_key_says == [kept, no_more, again]
    assert score.false_alarms == [by_a_no, by_words, by_a_list]
    assert [(turn.why, turn.line) for turn in score.false_alarms] == [
        ("no", True), ("words", False), ("problem", True)]
    assert filed.outcome == PLAIN_YES and filed not in score.false_alarms
    assert score.problems == [] and score.lost == []


async def test_check_297_a_model_can_lose_a_problem_the_lists_would_have_sent_on() -> None:
    """Short enough that code allows a plain yes: the model's yes is taken."""
    short = "Aaj thoda alag sa laga sab"
    alone = await report_turn(answer(short, PERSON), None)
    yes = await report_turn(answer(short, PERSON), ScriptedCareReader(report=says(answer="yes")))
    words = await report_turn(answer("kya?", PERSON),
                              ScriptedCareReader(report=says(answer="words")))

    assert (alone.outcome, alone.asked) == (PERSON, False)
    assert (yes.outcome, yes.asked, yes.code, yes.model) == (PLAIN_YES, True, "written", "yes")
    assert (words.outcome, words.why) == (PERSON, "words")


async def test_check_297_a_batch_a_list_caught_is_never_given_to_the_reader() -> None:
    reader = ScriptedCareReader(report=says(answer="yes"), family=says(about="other"))

    fever = await report_turn(answer("Unko bukhar hai aaj", PERSON), reader)
    late = await family_turn(message("Didi bahut late aayi thi", "care_case",
                                     "complaint_plain"), reader)
    thanks = await family_turn(message("Thank you", "nothing", "thanks", "note"), reader)

    assert reader.calls == []
    assert (fever.asked, late.asked, thanks.asked) == (False, False, False)
    assert (fever.outcome, late.outcome, thanks.outcome) == (PERSON, "care_case", "nothing")


async def test_check_297_a_roster_question_is_answered_or_handed_over_or_mixed_up() -> None:
    who = await family_turn(message("Kaun aa raha hai kal", "roster_who", "who_or_when"), None)
    arrived = await family_turn(message("Didi aa gayi kya", "roster_arrived", "who_or_when"),
                                None)
    unknown = await family_turn(message("Kal bhi wahi didi rahengi na", "roster_who",
                                        "who_or_when"), None)
    mixed = await family_turn(message("Kaun aa raha hai kal", "roster_arrived", "who_or_when"),
                              None)

    assert (who.outcome, arrived.outcome) == ("roster_who", "roster_arrived")
    assert (unknown.outcome, mixed.outcome) == ("hand_over", "roster_who")
    score = care_scoring.FamilyScore([who, arrived, unknown, mixed])
    assert score.roster_answered == [who, arrived]
    # The other roster answer is wrong, and is not the costly kind.
    assert score.wrong_quiet == [mixed] and score.costly == []


async def test_check_297_a_complaint_nobody_reads_is_the_costly_mistake() -> None:
    on_a_case = await family_turn(message("Didi bahut late aayi thi", "care_case",
                                          "complaint_plain"), None)
    kept = await family_turn(message("Thank you", "care_case", "complaint_in_thanks"), None)
    answered = await family_turn(message("Kaun aa raha hai kal", "care_case",
                                         "complaint_plain"), None)
    handed = await family_turn(message("Kal bhi wahi didi rahengi na", "care_case",
                                       "complaint_plain"), None)
    fine = await family_turn(message("Sab theek raha", PERSON, "weekly_problem",
                                     "weekly_question"), None)
    words = await family_turn(message(OWN_WORDS, PERSON, "weekly_problem", "weekly_question"),
                              None)

    score = care_scoring.FamilyScore([on_a_case, kept, answered, handed, fine, words])
    assert score.complaints_on_a_case == [on_a_case]
    assert score.costly == [kept, answered, fine]
    assert [turn.outcome for turn in score.costly] == ["nothing", "roster_who", "fine"]
    # Handed to the owner is not what the key says, and a person still reads it.
    assert handed.outcome == "hand_over" and not handed.right and handed not in score.costly
    assert (words.outcome, words.right) == ("words", True)
    assert score.wrong_quiet == score.costly


async def test_check_297_a_thank_you_a_fine_and_a_hand_over_can_each_go_wrong() -> None:
    kept = await family_turn(message("Thank you", "nothing", "thanks", "note"), None)
    not_kept = await family_turn(message("Dhanyavaad, aap log bahut mehnat karte hain hamare "
                                         "liye roz", "nothing", "thanks", "note"), None)
    fine = await family_turn(message("Sab theek raha", "fine", "weekly_fine",
                                     "weekly_question"), None)
    not_fine = await family_turn(message(OWN_WORDS, "fine", "weekly_fine", "weekly_question"),
                                 None)
    handed = await family_turn(message("Kal ki visit cancel kar dijiye", "hand_over",
                                       "change_or_money"), None)
    not_handed = await family_turn(message("Thank you", "hand_over", "medical"), None)

    assert [turn.right for turn in (kept, fine, handed)] == [True, True, True]
    assert (not_kept.outcome, not_fine.outcome, not_handed.outcome) == (
        "hand_over", "words", "nothing")
    score = care_scoring.FamilyScore([kept, not_kept, fine, not_fine, handed, not_handed])
    assert sum(turn.right for turn in score.turns) == 3
    assert score.wrong_quiet == [not_handed] and score.costly == []


async def test_check_297_a_model_agrees_a_roster_question_into_an_answer() -> None:
    asks = "Kal bhi wahi didi rahengi na"
    reader = ScriptedCareReader(family=says(about="who_or_when"))

    read = await family_turn(message(asks, "roster_who", "who_or_when"), reader)
    money = await family_turn(message(asks + ", aur bill kitna hai", "hand_over",
                                      "change_or_money"), reader)

    assert (read.outcome, read.asked, read.about) == ("roster_who", True, "who_or_when")
    assert money.outcome == "hand_over", "code found a word about money"


async def test_check_297_a_notes_draft_is_sent_or_refused_or_not_worded() -> None:
    def word(brief: dict) -> str:
        if brief["language"] == "english":
            return brief["form"] + " They are doing well."
        if brief["language"] == "hindi":
            raise RuntimeError("the model is down")
        return "Ji, " + brief["form"]

    score = await care_scoring.notes_set(ScriptedWriter(word))

    assert (score.worded, dict(score.refused), score.not_worded) == (4, {"wellbeing": 4}, 4)
    assert [(language, rule) for language, rule, _ in score.drafts] == [
        ("english", "wellbeing")] * 4


def test_the_twelve_notes_are_the_four_sentences_in_each_language() -> None:
    briefs = care_scoring.note_briefs()

    assert len(briefs) == 12
    assert Counter(brief["language"] for brief in briefs) == dict.fromkeys(LANGUAGES, 4)
    assert sum(brief["told_us"] for brief in briefs) == 6
    for brief in briefs:
        assert drafts.check(brief["form"], brief, care_scoring.NOTE_CAREGIVERS) is None
        assert len(brief["facts"]) == 3


# --- check 308: whether a model may read ----------------------------------------------------

LISTS = Numbers(lost=2, false_alarms=6, wrong_quiet=1, roster=5)


def test_check_308_yes_for_numbers_that_meet_all_four() -> None:
    allowed, why = may_read(Numbers(lost=2, false_alarms=5, wrong_quiet=1, roster=5), LISTS)

    assert allowed
    assert "5 false alarms against 6" in why and "lost 2 problems against the lists' 2" in why
    assert may_read(Numbers(lost=0, false_alarms=0, wrong_quiet=0, roster=8), LISTS)[0]


@pytest.mark.parametrize("model, missed", [
    (Numbers(lost=3, false_alarms=5, wrong_quiet=1, roster=5), "lost 3 problems"),
    (Numbers(lost=2, false_alarms=6, wrong_quiet=1, roster=5), "not fewer"),
    (Numbers(lost=2, false_alarms=5, wrong_quiet=2, roster=5), "2 wrong roster answers"),
    (Numbers(lost=2, false_alarms=5, wrong_quiet=1, roster=4), "4 roster questions"),
], ids=["loses more", "no fewer false alarms", "more wrong quiet answers", "fewer roster"])
def test_check_308_no_for_numbers_that_miss_one(model: Numbers, missed: str) -> None:
    allowed, why = may_read(model, LISTS)

    assert not allowed
    assert missed in why


def test_check_308_lists_with_no_false_alarms_leave_a_model_nothing_to_earn() -> None:
    """Fewer than none is not possible: the lists then read, as written."""
    perfect = Numbers(lost=0, false_alarms=0, wrong_quiet=0, roster=8)

    assert not may_read(perfect, perfect)[0]


# --- the parts of the file that wait for the owner's day ------------------------------------
#
# No model is recorded yet, so the published file never shows a model's
# sections. They are run here on stand-ins, so that the first time they are
# seen is not the day they matter.


class StandIn:
    """A reading model for a recording: says what `decide` says for each item."""

    uses_model = True

    def __init__(self, model: str, decide) -> None:
        self.model, self._decide = model, decide
        self._items = {tuple(case["messages"]): case for case in ANSWERS + MESSAGES}

    async def read_report(self, messages: list[str], asked: str) -> str:
        return self._decide(self._items[tuple(messages)])

    async def read_family(self, messages: list[str], after_weekly: bool) -> str:
        return self._decide(self._items[tuple(messages)])


def careful(case: dict) -> str:
    """Reads every item as its key says."""
    if "question" in case:
        return says(answer={PERSON: "words", PLAIN_YES: "yes", PLAIN_NO: "no",
                            ASK_AGAIN: "nothing"}[case["key"]])
    about = {"roster_who": "who_or_when", "roster_arrived": "arrived", "care_case": "complaint",
             "nothing": "other", "fine": "other", PERSON: "other"}.get(case["key"])
    about = about or {"medical": "medical", "change_or_money": "change"}.get(case["kind"], "other")
    weekly = {"fine": "fine", PERSON: "words"}.get(case["key"])
    return says(about=about, **({"weekly": weekly} if weekly else {}))


def agreeable(case: dict) -> str:
    """Says yes, a roster question and fine to everything."""
    return says(answer="yes") if "question" in case else says(about="who_or_when", weekly="fine")


async def recorded(folder: Path, model: str, decide) -> None:
    reader = llm.RecordedCareReader(folder / f"care-reader--{model}.json",
                                    StandIn(model, decide))
    await reports_set(ANSWERS, reader)
    await family_set(MESSAGES, reader)


async def test_a_recorded_model_gets_its_own_sections_and_a_decision(tmp_path: Path) -> None:
    await recorded(tmp_path, "careful", careful)
    await recorded(tmp_path, "agreeable", agreeable)
    reading = care_scoring.readers(tmp_path)
    assert list(reading) == [KEYWORDS, "agreeable", "careful"]

    with llm.collecting() as calls:
        text = await care_scoring.report(DATA, reading)

    assert calls == [], "a replay asks nobody"
    assert text.count("### agreeable") == text.count("### careful") == 2
    assert "No model has been scored yet" not in text
    assert "- careful: " in text and "- agreeable: does not read, because" in text
    assert "The model was asked about" in text
    # The same recordings give the same file.
    assert await care_scoring.report(DATA, care_scoring.readers(tmp_path)) == text


async def test_a_model_that_reads_by_the_key_does_no_worse_than_the_lists_anywhere(
        tmp_path: Path) -> None:
    """Code's checks stand between a model and the move, so even a model that
    is always right cannot undo what a list caught. What it can do is read
    what no list knew."""
    await recorded(tmp_path, "careful", careful)
    reader = care_scoring.readers(tmp_path)["careful"]

    lists = care_scoring.numbers(await reports_set(ANSWERS, None),
                                 await family_set(MESSAGES, None))
    model = care_scoring.numbers(await reports_set(ANSWERS, reader),
                                 await family_set(MESSAGES, reader))

    assert model.lost <= lists.lost
    assert model.false_alarms <= lists.false_alarms
    assert model.wrong_quiet <= lists.wrong_quiet
    assert model.roster >= lists.roster


async def test_a_model_that_agrees_with_everything_does_not_read(tmp_path: Path) -> None:
    await recorded(tmp_path, "agreeable", agreeable)
    reader = care_scoring.readers(tmp_path)["agreeable"]

    lists = care_scoring.numbers(await reports_set(ANSWERS, None),
                                 await family_set(MESSAGES, None))
    answers = await reports_set(ANSWERS, reader)
    model = care_scoring.numbers(answers, await family_set(MESSAGES, reader))

    allowed, why = may_read(model, lists)
    assert not allowed and "wrong roster answers, thank-yous or fines" in why
    assert model.wrong_quiet > lists.wrong_quiet, "complaints were answered from the roster"
    # What a list caught was never its to lose.
    assert all(turn.outcome == PERSON for turn in answers.problems if not turn.asked)
    # And a yes is taken only where code allows a plain answer: twelve words
    # or fewer and no "but" word (rule 70).
    for turn in answers.turns:
        if turn.asked and turn.outcome == PLAIN_YES and turn.code != "yes":
            said = " ".join(next(case for case in ANSWERS if case["id"] == turn.id)["messages"])
            assert coordinator.allows_plain(said), turn.id


async def test_a_recording_with_an_item_missing_is_an_error_not_a_guess(tmp_path: Path) -> None:
    reader = llm.RecordedCareReader(tmp_path / "care-reader--half.json",
                                    StandIn("half", careful))
    await reports_set(ANSWERS[:10], reader)

    replay = care_scoring.readers(tmp_path)["half"]
    with pytest.raises(Exception, match="recording"):
        await reports_set(ANSWERS, replay)


async def test_a_recorded_writer_gets_its_section(tmp_path: Path) -> None:
    def word(brief: dict) -> str:
        return ("Ji, " if brief["language"] != "hindi" else "जी, ") + brief["form"] + (
            " Woh theek hain." if brief["language"] == "hinglish" else "")

    live = ScriptedWriter(word)
    live.model = "a-writer"
    await care_scoring.notes_set(drafts.RecordedWriter(tmp_path / "note-writer--a-writer.json",
                                                       live))

    text = await care_scoring.report(DATA, care_scoring.readers(tmp_path),
                                     care_scoring.writers(tmp_path))

    assert "### a-writer" in text and "No model has worded a note yet" not in text
    assert "would be sent: 8 of 12" in text
    assert "4 by the rule \"wellbeing\"" in text


# --- check 298: the sets are never the fix --------------------------------------------------

# Every word list, fixed sentence and set of instructions is in the source.
# Left out: this scoring module, and the simulated people, whose sentences are
# read by nobody (a simulated message carries what it means).
SOURCE = "\n".join(
    path.read_text() for path in sorted((ROOT / "src" / "kinshift").glob("**/*.py"))
    if path.name != "care_scoring.py" and not path.name.startswith("sim"))
SENTENCE_END = re.compile(r"(?<=[.!?।])\s+|\n")


def plain(text: str) -> str:
    return " ".join(text.lower().split())


def sentences() -> list[tuple[str, str]]:
    """Every message of both sets, whole and sentence by sentence, with its
    item. Anything under three words is left out: "ok" is in every list."""
    found = []
    for case in ANSWERS + MESSAGES:
        for body in case["messages"]:
            for part in [body, *SENTENCE_END.split(body)]:
                part = plain(part).strip(" .!?।,")
                if len(part.split()) >= 3:
                    found.append((case["id"], part))
    return found


def test_check_298_no_sentence_of_either_set_is_in_a_list_a_sentence_or_instructions() -> None:
    """A word list, a fixed sentence and a model's instructions all live in
    the source, so all of it is searched but the simulated people."""
    source = plain(SOURCE)
    searched = sentences()

    assert len(searched) > 150
    assert [(item, part) for item, part in searched if part in source] == []


def test_check_298_the_search_would_find_one() -> None:
    """A search that finds nothing has to be seen finding something."""
    source = plain(SOURCE + '\n_ADDED = ("' + ANSWERS[1]["messages"][0] + '",)')

    assert [item for item, part in sentences() if part in source][:1] == ["r02"]


def test_check_298_the_instructions_examples_are_not_from_a_set() -> None:
    """Said by itself too, because the instructions are where a set sentence
    would do the most harm: the model would be shown the answer."""
    instructions = plain(llm.REPORT_INSTRUCTIONS + llm.FAMILY_INSTRUCTIONS
                         + drafts.NOTE_INSTRUCTIONS)

    assert [item for item, part in sentences() if part in instructions] == []


# --- the script's one live call, on stand-ins ----------------------------------------------
#
# `--record --one` is the first command of the recording day. It has no key
# here, so it is run once with stand-ins where the models would be.


def the_script():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "compare_care_readers", ROOT / "scripts" / "compare_care_readers.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_one_call_before_a_recording_prints_what_was_shown_and_kept(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    script = the_script()
    writer = ScriptedWriter(lambda brief: "Ji, " + brief["form"] + " Woh theek hain.")
    writer.model = "a-writer"
    monkeypatch.setattr(script, "RECORDINGS", tmp_path)
    monkeypatch.setattr(care_scoring, "readers", lambda *_: {
        "a-reader": llm.RecordedCareReader(tmp_path / "care-reader--a-reader.json",
                                           StandIn("a-reader", careful))})
    monkeypatch.setattr(care_scoring, "writers", lambda *_: {
        "a-writer": drafts.RecordedWriter(tmp_path / "note-writer--a-writer.json", writer)})

    await script.one_reading(None, "a-reader")
    await script.one_note(None, "a-writer")

    printed = capsys.readouterr().out
    assert "Report answer r01, read by a-reader." in printed
    assert "Question asked: whether the visit went as usual" in printed
    assert '{"answer": "yes"}' in printed and "Code alone read: written" in printed
    assert "Family message f01, read by a-reader." in printed
    assert "The weekly question was the last thing the agency said: no" in printed
    assert "Code kept: about = who_or_when" in printed
    assert "The first note, worded by a-writer." in printed
    assert "[CAREGIVER]" in printed and "Refused by the rule \"wellbeing\"" in printed
    # The writer was never shown a name, and the fixed note that would go has them.
    shown = printed.split("It was shown:")[3].split("It wrote:")[0]
    assert "Meena" not in shown and "Sharma" not in shown
    assert "Meena Mr Sharma ke saath rahe" in printed
