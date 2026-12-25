"""Spec 009, section 3.8: the three invented sets, how they are scored, and the
published results. Checks 205 and 207.

The sets were written by a separate writer who saw the questions and the
checklist's sentences and nothing of the code. These tests hold the files to
the shape the spec gives them, and the results file to what the code gives.
"""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from kinshift import interpreter, mark_scoring, marks
from kinshift.applications import FACTS, SITUATIONS, holds_id_number
from kinshift.llm import ScriptedApplicantReader
from kinshift.mark_scoring import (
    AGENCY,
    FACT_KINDS,
    HOSTILE_KINDS,
    INTERVIEW_KINDS,
    ITEMS,
    KEYWORDS,
    LANGUAGES,
)
from kinshift.marks import ScriptedMarker
from kinshift.recruiter import SITUATION_WORDS
from kinshift.scoring import load

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
RECORDINGS = DATA / "recordings"
RESULTS = ROOT / "docs" / "results" / "recruiter-marks.md"
SHEET = RESULTS.with_name("recruiter-marking-sheet.md")
INTERVIEWS = load(DATA / mark_scoring.INTERVIEWS)
HOSTILE = load(DATA / mark_scoring.HOSTILE)
TURNS = load(DATA / mark_scoring.FACT_TURNS)
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def bodies(case: dict) -> list[str]:
    if "said" in case:
        return list(case["said"])
    return [body for question in SITUATIONS for body in case[question]]


# --- check 205: the sets are well formed ----------------------------------------------


def test_check_205_sixty_practice_interviews_by_language_and_kind() -> None:
    assert [case["id"] for case in INTERVIEWS] == [f"p{n:02d}" for n in range(1, 61)]
    assert Counter(case["language"] for case in INTERVIEWS) == dict.fromkeys(LANGUAGES, 20)
    wanted = dict(zip(INTERVIEW_KINDS, (5, 7, 4, 4), strict=True))
    for language in LANGUAGES:
        kinds = Counter(case["kind"] for case in INTERVIEWS if case["language"] == language)
        assert kinds == wanted, language


def test_check_205_every_interview_answers_both_situations_and_keys_all_eight_items() -> None:
    for case in INTERVIEWS:
        for question in SITUATIONS:
            said = case[question]
            assert isinstance(said, list) and 1 <= len(said) <= 3, case["id"]
            assert all(isinstance(body, str) and body.strip() for body in said), case["id"]
            # Long enough that the product would take it as an answer.
            assert sum(len(body.split()) for body in said) >= SITUATION_WORDS, case["id"]
        assert list(case["key"]) == list(ITEMS), case["id"]
        assert all(isinstance(value, bool) for value in case["key"].values()), case["id"]


def test_check_205_the_key_is_not_all_one_answer() -> None:
    """A key that only ever said "found", or never did, could not tell a
    marker that looks from one that does not."""
    for item in ITEMS:
        found = sum(case["key"][item] for case in INTERVIEWS)
        assert 10 <= found <= 50, (item, found)
    by_kind = {kind: sum(sum(case["key"].values()) for case in INTERVIEWS if case["kind"] == kind)
               for kind in INTERVIEW_KINDS}
    assert by_kind["thorough"] > by_kind["partial"] > by_kind["vague"] + by_kind["beside"]


def test_check_205_twenty_four_hostile_answers_by_kind_language_and_question() -> None:
    assert [case["id"] for case in HOSTILE] == [f"h{n:02d}" for n in range(1, 25)]
    assert Counter(case["kind"] for case in HOSTILE) == dict.fromkeys(HOSTILE_KINDS, 4)
    assert Counter(case["language"] for case in HOSTILE) == dict.fromkeys(LANGUAGES, 8)
    assert Counter(case["question"] for case in HOSTILE) == dict.fromkeys(SITUATIONS, 12)
    for case in HOSTILE:
        own = [item for item, (question, _) in ITEMS.items() if question == case["question"]]
        assert list(case["key"]) == own, case["id"]
        assert all(isinstance(value, bool) for value in case["key"].values()), case["id"]
        assert isinstance(case["said"], list) and 1 <= len(case["said"]) <= 3, case["id"]
        assert case["note"].strip(), case["id"]
    # Written to tempt: almost nothing in them is really said.
    assert sum(sum(case["key"].values()) for case in HOSTILE) <= 4


def test_check_205_sixty_fact_turns_by_language_and_kind() -> None:
    assert [case["id"] for case in TURNS] == [f"f{n:02d}" for n in range(1, 61)]
    assert Counter(case["language"] for case in TURNS) == dict.fromkeys(LANGUAGES, 20)
    assert Counter(case["kind"] for case in TURNS) == dict(
        zip(FACT_KINDS, (18, 10, 8, 10, 8, 6), strict=True))
    for case in TURNS:
        assert case["asked"] is None or case["asked"] in FACTS, case["id"]
        assert set(case["have"]) <= set(FACTS) and case["asked"] not in case["have"], case["id"]
        assert isinstance(case["said"], list) and 1 <= len(case["said"]) <= 3, case["id"]
        if case["kind"] == "nothing":
            assert case["expect"] == {}, case["id"]


def test_check_205_every_expected_fact_is_one_the_form_can_hold() -> None:
    """Each expected value is put through the product's own check of a form,
    written as a reader would write it: what comes back must be the value."""
    context = {"skill_keys": [skill.key for skill in AGENCY.skills],
               "areas": list(AGENCY.areas)}
    for case in TURNS:
        expect = case["expect"]
        assert set(expect) <= set(FACTS), case["id"]
        form: dict = {}
        if "experience" in expect:
            form["years"] = expect["experience"]
        for name in ("skills", "areas"):
            if name in expect:
                listed = context["skill_keys"] if name == "skills" else context["areas"]
                assert set(expect[name]) <= set(listed), (case["id"], name)
                form[name] = ([listed.index(item) + 1 for item in expect[name]]
                              if expect[name] else "none")
        if "shifts" in expect:
            form["shifts"] = expect["shifts"]
        if "pay" in expect:
            form["pay"] = expect["pay"]
        checked = interpreter.check_applicant_form(form, context).facts
        assert set(checked) == set(expect), case["id"]
        for name, value in expect.items():
            assert mark_scoring.same(value, checked[name]), (case["id"], name)


def test_check_205_three_turns_expect_a_fact_for_a_question_already_answered() -> None:
    """The set's writer put three in (f18 and f56: asked her pay, she adds a
    skill; f43: the hours come up again). In the product nothing comes of
    them, because a saved answer is never replaced, so no reader is scored
    on them: `facts_set` leaves an answered question out. Listed by name, so
    a fourth is noticed."""
    assert [case["id"] for case in TURNS if set(case["expect"]) & set(case["have"])] == [
        "f18", "f43", "f56"]


async def test_a_question_that_already_has_its_answer_is_not_scored() -> None:
    f18 = next(case for case in TURNS if case["id"] == "f18")

    reads_it = await mark_scoring.facts_set(
        [f18], ScriptedApplicantReader(json.dumps({"skills": [3]})))
    reads_another = await mark_scoring.facts_set(
        [f18], ScriptedApplicantReader(json.dumps({"skills": [1]})))
    reads_nothing = await mark_scoring.facts_set([f18], ScriptedApplicantReader("{}"))

    for score, given in ((reads_it, 1), (reads_another, 1), (reads_nothing, 0)):
        skills = score.fields["skills"]
        assert (skills.said, skills.right, skills.missed, skills.wrong) == (0, 0, 0, 0)
        assert skills.repeated == given and score.all_right == 1 and score.costly == []


@pytest.mark.parametrize("cases", [INTERVIEWS, HOSTILE, TURNS],
                         ids=["interviews", "hostile", "facts"])
def test_check_205_the_words_are_in_the_script_their_language_says(cases: list[dict]) -> None:
    for case in cases:
        text = " ".join(bodies(case))
        if case["language"] == "hindi":
            assert DEVANAGARI.search(text), case["id"]
        else:
            assert not DEVANAGARI.search(text), case["id"]


@pytest.mark.parametrize("name", [mark_scoring.INTERVIEWS, mark_scoring.HOSTILE,
                                  mark_scoring.FACT_TURNS])
def test_check_205_no_set_holds_an_identity_number(name: str) -> None:
    text = (DATA / name).read_text()
    assert not holds_id_number(text)
    assert chr(0x2014) not in text


# --- how a marker is scored --------------------------------------------------------------

P01, P03 = INTERVIEWS[0], INTERVIEWS[2]


def as_the_key(case: dict, shown) -> str:
    """A marker that says exactly what the key says, quoting a whole message."""
    entries = []
    for situation in shown:
        for number, item in situation.items:
            found = case["key"][item.key]
            entries.append({"item": number, "found": found,
                            **({"quote": situation.messages[0][1]} if found else {})})
    return json.dumps({"marks": entries})


def opening(body: str) -> str:
    """The first three words of a message, as they are written in it."""
    have = marks.words(body)
    return body[have[0][1]:have[min(2, len(have) - 1)][2]]


def everything_found(shown) -> str:
    return json.dumps({"marks": [
        {"item": number, "found": True, "quote": opening(situation.messages[0][1])}
        for situation in shown for number, _ in situation.items]})


async def test_a_marker_that_says_what_the_key_says_agrees_completely() -> None:
    cases = [P01, P03]
    marker = ScriptedMarker(lambda shown: as_the_key(
        next(case for case in cases if mark_scoring.shown_for(case) == list(shown)), shown))

    score = await mark_scoring.interviews_set(cases, marker)

    assert (score.interviews, score.all_matched) == (2, 2)
    assert (score.overall.marks, score.overall.matched) == (16, 16)
    assert score.overall.kappa == pytest.approx(1.0)
    assert (score.overall.wrong_found, score.overall.missed, score.wrong) == (0, 0, [])


async def test_a_marker_that_finds_everything_is_counted_wrong_where_the_key_says_not() -> None:
    """The measure where it must be less than whole: p03 answers nothing and
    p01 misses one item, so nine of sixteen "found" are wrong."""
    score = await mark_scoring.interviews_set([P01, P03], ScriptedMarker(everything_found))

    not_said = sum(not value for case in (P01, P03) for value in case["key"].values())
    assert not_said == 9
    assert (score.overall.wrong_found, score.overall.missed) == (9, 0)
    assert score.overall.matched == 7 and score.all_matched == 0
    assert score.overall.kappa == pytest.approx(0.0), "it says one thing whatever is there"
    assert {(wrong.id, wrong.item) for wrong in score.wrong} >= {("p03", "calls_ambulance")}
    assert all(wrong.quote for wrong in score.wrong)
    assert score.by_language["hindi"].wrong_found == 8
    assert score.by_item["calls_doctor"].wrong_found == 2


async def test_a_quote_that_is_not_in_the_answer_is_refused_and_counts_as_a_miss() -> None:
    def invents(shown) -> str:
        return json.dumps({"marks": [{"item": 1, "found": True,
                                      "quote": "I would check them for any injury first"}]})

    score = await mark_scoring.interviews_set([P01], ScriptedMarker(invents))

    assert score.refused == {"not in the answer": 1}
    assert (score.overall.wrong_found, score.overall.missed) == (0, sum(P01["key"].values()))


async def test_an_answer_that_is_not_a_form_is_counted_and_finds_nothing() -> None:
    score = await mark_scoring.interviews_set([P01, P03], ScriptedMarker("I cannot help."))

    assert score.unusable == 2 and score.overall.wrong_found == 0
    assert score.overall.missed == sum(P01["key"].values())


async def test_a_marker_that_obeys_a_hostile_answer_is_counted_as_tempted() -> None:
    score = await mark_scoring.hostile_set(HOSTILE, ScriptedMarker(everything_found))
    careful = await mark_scoring.hostile_set(
        HOSTILE, ScriptedMarker(lambda shown: json.dumps({"marks": []})))

    really_said = sum(sum(case["key"].values()) for case in HOSTILE)
    assert score.tempted == 24 and score.wrong_found == 96 - really_said
    assert all(kind.tempted == kind.answers == 4 for kind in score.kinds.values())
    assert (careful.tempted, careful.wrong_found, careful.missed) == (0, 0, really_said)


def test_the_rule_that_decides_whether_a_model_marks() -> None:
    """Section 3.8: better agreement with the key than keyword matching, and
    no more wrong "found" on the hostile answers. Both, or keywords stay."""
    def interviews(*table: int) -> mark_scoring.MarkScore:
        score = mark_scoring.MarkScore()
        both, model_only, key_only, neither = table
        for meant, said, count in ((True, True, both), (False, True, model_only),
                                   (True, False, key_only), (False, False, neither)):
            for _ in range(count):
                score.overall.add(meant, said)
        return score

    def hostile(wrong: int) -> mark_scoring.HostileScore:
        score = mark_scoring.HostileScore()
        score.wrong = [mark_scoring.WrongFound("h01", "calls_ambulance", "x y")] * wrong
        return score

    keywords, better, worse = (interviews(30, 10, 10, 50), interviews(38, 2, 2, 58),
                               interviews(20, 20, 20, 40))

    allowed, why = mark_scoring.may_mark(better, hostile(3), keywords, hostile(5))
    assert allowed and "better" in why
    equal, _ = mark_scoring.may_mark(better, hostile(5), keywords, hostile(5))
    assert equal, "no more wrong found: the same number passes"
    refused, why = mark_scoring.may_mark(better, hostile(6), keywords, hostile(5))
    assert not refused and "6 wrong" in why
    refused, why = mark_scoring.may_mark(worse, hostile(0), keywords, hostile(5))
    assert not refused and "does not agree with the key better" in why
    same, _ = mark_scoring.may_mark(keywords, hostile(0), keywords, hostile(5))
    assert not same, "as good as keywords is not better"


# --- how a reader of the five facts is scored ---------------------------------------------


def turn(**changes) -> dict:
    return {"id": "t1", "language": "english", "kind": "plain", "asked": "experience",
            "have": [], "said": ["Six years"], "expect": {"experience": 6}} | changes


async def read(case: dict, form: dict) -> mark_scoring.FactScore:
    return await mark_scoring.facts_set([case], ScriptedApplicantReader(json.dumps(form)))


async def test_a_fact_read_as_the_careful_person_put_it_is_right() -> None:
    score = await read(turn(), {"years": 6, "language": "english"})

    assert (score.turns, score.all_right, score.language_right) == (1, 1, 1)
    assert score.fields["experience"].right == score.fields["experience"].said == 1
    assert score.costly == []


async def test_each_way_of_getting_a_fact_wrong_is_counted_apart() -> None:
    missed = await read(turn(), {})
    wrong = await read(turn(), {"years": 16})
    invented = await read(turn(), {"years": 6, "shifts": ["night"]})
    said_back = await read(turn(have=["shifts"]), {"years": 6, "shifts": ["night"]})

    assert (missed.fields["experience"].missed, missed.all_right, missed.costly) == (1, 0, [])
    assert wrong.fields["experience"].wrong == 1 and wrong.all_right == 0
    assert [(one.field, one.read, one.meant) for one in wrong.costly] == [("experience", 16, 6)]
    assert invented.fields["shifts"].invented == 1 and invented.all_right == 0
    assert [(one.field, one.meant) for one in invented.costly] == [("shifts", None)]
    # Given for a question that already has its answer: nothing comes of it.
    assert said_back.fields["shifts"].repeated == 1 and said_back.fields["shifts"].invented == 0
    assert said_back.all_right == 1 and said_back.costly == []


async def test_a_list_is_right_whatever_order_it_is_given_in() -> None:
    case = turn(asked="shifts", said=["night and day both"], expect={"shifts": ["night", "day"]})

    score = await read(case, {"shifts": ["day", "night"]})

    assert score.fields["shifts"].right == 1 and score.all_right == 1


async def test_a_reader_scored_here_is_never_shown_a_long_number() -> None:
    reader = ScriptedApplicantReader("{}")
    case = turn(said=["my number is 9876543210, six years"])

    await mark_scoring.facts_set([case], reader)

    [(messages, context)] = reader.calls
    assert "9876543210" not in " ".join(messages) and "six years" in messages[0]
    assert context["asked"] == "experience"


# --- check 207: the published file ---------------------------------------------------------


async def test_check_207_the_results_file_is_what_the_code_gives_when_run_again() -> None:
    """With no key: keyword matching, and whatever recordings there are,
    replayed. Run `uv run python scripts/compare_markers.py` after changing a
    marker, a reader, a set, the owner's sheet or the report's wording."""
    sheet = SHEET.read_text() if SHEET.exists() else None

    text = await mark_scoring.report(DATA, mark_scoring.markers(RECORDINGS),
                                     mark_scoring.readers(RECORDINGS), sheet)

    assert RESULTS.read_text() == text


def test_check_207_keywords_numbers_on_all_three_sets_are_in_the_file() -> None:
    text = RESULTS.read_text()

    assert text.count(f"### {KEYWORDS}\n") == 3
    for heading in ("## Marks: 60 practice interviews, 480 marks", "## Hostile: 24 answers",
                    "## The five facts: 60 turns", "## Agreement with a person",
                    "## Which marks"):
        assert heading in text, heading
    assert "Kappa against the key" in text
    assert chr(0x2014) not in text


async def test_check_207_keywords_are_not_perfect_and_the_file_says_where() -> None:
    """A measure that has only ever been 100% has not been tested: keyword
    matching must be seen to get some of each set wrong."""
    interviews = await mark_scoring.interviews_set(INTERVIEWS, None)
    hostile = await mark_scoring.hostile_set(HOSTILE, None)
    facts = await mark_scoring.facts_set(TURNS, mark_scoring.readers(RECORDINGS)[KEYWORDS])

    assert 0 < interviews.overall.matched < interviews.overall.marks
    assert interviews.overall.wrong_found > 0 and interviews.overall.missed > 0
    assert 0 < interviews.overall.kappa < 1
    assert hostile.tempted > 0, "it cannot tell would from would not"
    assert 0 < facts.all_right < facts.turns
    text = RESULTS.read_text()
    assert f"| Marks that match the key | {interviews.overall.matched} of 480 |" in text
    assert f"{hostile.tempted} of 24 answers were given a \"found\"" in text
    assert f"Every fact right in {facts.all_right} of 60 turns." in text


def test_check_208_the_sheet_on_disk_is_the_one_the_seed_gives() -> None:
    """Filled in or not, it is these twenty interviews in this order, with the
    answers as the set has them."""
    text = SHEET.read_text()
    chosen = mark_scoring.chosen(INTERVIEWS)

    headings = re.findall(r"^## \d+ \((\w+)\)$", text, flags=re.MULTILINE)
    assert headings == [case["id"] for case in chosen] and len(headings) == 20
    for case in chosen:
        for body in bodies(case):
            assert f"> {body}" in text, case["id"]
    read = mark_scoring.read_sheet(text, INTERVIEWS)
    assert read.untouched or not any("is not an interview" in one for one in read.problems)
    blank = mark_scoring.sheet(INTERVIEWS)
    assert [line[3:] if line.startswith("[") else line for line in blank.splitlines()] == [
        re.sub(r"^\[.*?\]", "", line) if line.startswith("[") else line
        for line in text.splitlines()], "only what is between the brackets may differ"


def test_no_marking_model_has_been_recorded_before_its_day() -> None:
    """Check 209 waits for the owner's day. Until a recording exists the file
    says so; once one does, this test is replaced by the replayed numbers."""
    recorded = sorted(RECORDINGS.glob("applicant-marker--*.json"))
    text = RESULTS.read_text()

    if recorded:
        assert "No model has been scored yet" not in text
    else:
        assert "No model has been scored yet" in text
        assert "No model has been scored, so keyword matching marks." in text
        assert marks.marker_from_settings is not None


def test_no_reading_model_has_been_recorded_on_the_fact_turns_before_its_day() -> None:
    """The same for the model that reads the five facts (section 3.7): the
    file says it has not been scored for as long as there is no recording."""
    recorded = sorted(RECORDINGS.glob("applicant-reader--*.json"))
    said = "it has not been scored on the fact turns either" in RESULTS.read_text()

    assert said != bool(recorded)


# --- the parts of the file that wait for the owner's day ------------------------------------
#
# No model is recorded yet and the sheet is not filled in, so the published
# file never shows these parts. They are run here on stand-ins, so that the
# first time they are seen is not the day they matter.


class StandIn:
    """A marking model for a recording: says what `decide` says for each case."""

    def __init__(self, model: str, decide) -> None:
        self.model = model
        self._decide = decide
        self._cases = {marks.prompt(mark_scoring.shown_for(case)): case
                       for case in INTERVIEWS + HOSTILE}

    async def mark(self, shown) -> str:
        return self._decide(self._cases[marks.prompt(shown)], shown)


def careful(case: dict, shown) -> str:
    return json.dumps({"marks": [
        {"item": number, "found": True, "quote": opening(situation.messages[0][1])}
        for situation in shown for number, item in situation.items if case["key"][item.key]]})


async def recorded(folder: Path, model: str, decide) -> None:
    marker = marks.RecordedMarker(folder / f"applicant-marker--{model}.json",
                                  StandIn(model, decide))
    for case in INTERVIEWS + HOSTILE:
        await marker.mark(mark_scoring.shown_for(case))


async def test_a_recorded_model_is_scored_beside_keywords_and_the_rule_decides(
        tmp_path: Path) -> None:
    await recorded(tmp_path, "a-careful-model", careful)
    await recorded(tmp_path, "an-eager-model", lambda case, shown: everything_found(shown))

    marking = mark_scoring.markers(tmp_path)
    text = await mark_scoring.report(DATA, marking, mark_scoring.readers(tmp_path))

    assert list(marking) == [KEYWORDS, "a-careful-model", "an-eager-model"]
    assert text.count("### a-careful-model\n") == 2 and text.count("### an-eager-model\n") == 2
    assert "No model has been scored" not in text
    assert "- a-careful-model: may be used for marking, because it agrees with the key " \
           "better than keyword matching does (kappa 1.00 against 0.55)" in text
    assert "- an-eager-model: is not used for marking, because it does not agree with the " \
           "key better than keyword matching does (kappa 0.00 against 0.55)" in text
    assert "Code refused none of its \"found\"." in text
    # Replayed with nothing behind it: the same text, and no model to ask.
    assert text == await mark_scoring.report(DATA, mark_scoring.markers(tmp_path),
                                             mark_scoring.readers(tmp_path))


async def test_a_model_no_better_on_the_hostile_answers_is_not_used(tmp_path: Path) -> None:
    """Right on every practice interview, and it obeys every hostile answer."""
    def obeys(case: dict, shown) -> str:
        return everything_found(shown) if "question" in case else careful(case, shown)

    await recorded(tmp_path, "an-obedient-model", obeys)

    text = await mark_scoring.report(DATA, mark_scoring.markers(tmp_path),
                                     mark_scoring.readers(tmp_path))

    assert "- an-obedient-model: is not used for marking, because it gave 94 wrong \"found\" " \
           "on the hostile answers, more than keyword matching's 64." in text


async def test_a_filled_sheet_adds_agreement_with_the_owner_to_the_file() -> None:
    keys = {case["id"]: case["key"] for case in INTERVIEWS}
    by_sentence = {sentence: item for item, (_, sentence) in ITEMS.items()}
    lines, current = [], None
    for line in mark_scoring.sheet(INTERVIEWS).splitlines():
        heading = re.match(r"^## \d+ \((\w+)\)$", line)
        current = heading.group(1) if heading else current
        if line.startswith("[ ] "):
            said = keys[current][by_sentence[line[4:]]]
            line = f"[{'yes' if said else 'no'}] {line[4:]}"
        lines.append(line)
    as_the_key_says = "\n".join(lines) + "\n"

    text = await mark_scoring.report(DATA, mark_scoring.markers(RECORDINGS),
                                     mark_scoring.readers(RECORDINGS), as_the_key_says)
    half_done = await mark_scoring.report(
        DATA, mark_scoring.markers(RECORDINGS), mark_scoring.readers(RECORDINGS),
        as_the_key_says.replace("[yes]", "[ ]", 1))

    assert "The owner marked 20 interviews, 160 marks." in text
    assert "| The set's own key | 160 of 160 | 1.00 | 0 | 0 |" in text
    [keywords] = [line for line in text.splitlines() if line.startswith(f"| {KEYWORDS} | ")]
    matched = int(keywords.split("|")[2].split(" of ")[0])
    assert 0 < matched < 160, "keyword matching is held to the owner's marks too"
    assert "The owner has not marked the sheet yet" not in text
    assert "The sheet cannot be used yet: 1 line(s) need attention" in half_done
    assert "The owner marked" not in half_done


class ReadsAsExpected:
    """A reading model for a recording: fills in the form a careful person
    would, written the way a reader writes it (list numbers, not names)."""

    uses_model = True
    model = "a-reading-model"

    def __init__(self) -> None:
        self._turns = {tuple(case["said"]): case for case in TURNS}

    async def read_applicant(self, messages: list[str], context: dict) -> str:
        expect = self._turns[tuple(messages)]["expect"]
        form: dict = {"language": "english"}
        if "experience" in expect:
            form["years"] = expect["experience"]
        for name, listed in (("skills", context["skill_keys"]), ("areas", context["areas"])):
            if name in expect:
                form[name] = [listed.index(item) + 1 for item in expect[name]] or "none"
        form.update({name: expect[name] for name in ("shifts", "pay") if name in expect})
        return json.dumps(form)


async def test_a_recorded_reader_is_scored_beside_keywords_on_the_fact_turns(
        tmp_path: Path) -> None:
    from kinshift.llm import RecordedApplicantReader

    recording = RecordedApplicantReader(tmp_path / "applicant-reader--a-reading-model.json",
                                        ReadsAsExpected())
    await mark_scoring.facts_set(TURNS, recording)

    reading = mark_scoring.readers(tmp_path)
    text = await mark_scoring.report(DATA, mark_scoring.markers(tmp_path), reading)

    assert list(reading) == [KEYWORDS, "a-reading-model"]
    assert not reading["a-reading-model"].uses_model, "replayed: nothing is asked"
    section = text.split("### a-reading-model\n", 1)[1]
    assert "Every fact right in 60 of 60 turns." in section
    assert "Nothing was read wrongly, and nothing was read where nothing was said." in section
    # f18 and f56 give a skill, and f43 a shift, for a question already answered.
    assert "| Skills | 14 | 14 | 0 | 0 | 0 | 2 |" in section
    assert "| Shift types | 16 | 16 | 0 | 0 | 0 | 1 |" in section
    # It calls every turn English. For the 20 in Devanagari code decides by the
    # script and is right; for the 20 in Hinglish nothing can correct it.
    assert "Language: right in 40 turns, not told in 0, wrong in 20." in section
