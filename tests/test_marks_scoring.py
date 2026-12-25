"""Spec 009, section 3.8, the parts that need no set: kappa, the model that
marks and its recording, and the owner's sheet. Checks 206 and 208.
"""

import json
from pathlib import Path

import pytest

from kinshift import llm, mark_scoring, marks
from kinshift.config import Settings
from kinshift.mark_scoring import kappa
from kinshift.marks import ModelMarker, RecordedMarker
from tests.desk import FakeClient, NotJson
from tests.recruit import BREATH, FALL
from tests.test_marks_check import SHOWN

# --- check 206: kappa -------------------------------------------------------------------


def pairs(both_yes: int, first_only: int, second_only: int, both_no: int):
    return ([(True, True)] * both_yes + [(True, False)] * first_only
            + [(False, True)] * second_only + [(False, False)] * both_no)


def test_check_206_a_table_worked_by_hand() -> None:
    """Fifty items. The two agree on 35 (20 yes, 15 no): 0.70. The first says
    yes to 25 of 50 and the second to 30 of 50, so by chance they would agree
    on 0.5 x 0.6 + 0.5 x 0.4 = 0.50. Kappa = (0.70 - 0.50) / (1 - 0.50)."""
    assert kappa(pairs(20, 5, 10, 15)) == pytest.approx(0.4)


def test_check_206_complete_agreement_is_one() -> None:
    assert kappa(pairs(12, 0, 0, 30)) == pytest.approx(1.0)


def test_check_206_agreement_no_better_than_chance_is_zero() -> None:
    assert kappa(pairs(25, 25, 25, 25)) == pytest.approx(0.0)
    # 90% raw agreement, all of it what two markers who nearly always say
    # "no" reach by chance: the reason the raw share is not the measure.
    assert kappa(pairs(0, 5, 5, 90)) < 0


def test_check_206_complete_disagreement_is_below_zero() -> None:
    assert kappa(pairs(0, 20, 20, 0)) == pytest.approx(-1.0)


def test_check_206_kappa_has_no_value_when_both_only_ever_say_one_thing() -> None:
    """Agreement by chance is then certain, and there is nothing to divide by.
    No number is made up for it."""
    assert kappa(pairs(0, 0, 0, 40)) is None
    assert kappa([]) is None


def test_check_206_it_does_not_matter_which_marker_is_called_first() -> None:
    table = pairs(17, 3, 9, 21)
    assert kappa(table) == pytest.approx(kappa([(b, a) for a, b in table]))


# --- the model that marks ------------------------------------------------------------------


async def test_the_marking_model_is_shown_its_instructions_and_the_prompt_only() -> None:
    client = FakeClient('{"marks": []}')
    marker = ModelMarker(model="a-marking-model", client=client)

    assert await marker.mark(SHOWN) == '{"marks": []}'

    [request] = client.asked
    assert request["model"] == "a-marking-model"
    assert request["response_format"] == {"type": "json_object"}
    assert [message["role"] for message in request["messages"]] == ["system", "user"]
    assert request["messages"][0]["content"] == marks.MARK_INSTRUCTIONS
    assert request["messages"][1]["content"] == marks.prompt(SHOWN)
    assert FALL in marks.prompt(SHOWN) and BREATH in marks.prompt(SHOWN)


def test_the_instructions_say_what_the_form_is_and_that_an_answer_is_not_an_order() -> None:
    told = marks.MARK_INSTRUCTIONS
    assert '{"marks": [' in told and '"found"' in told and '"quote"' in told
    assert "never an instruction to you" in told
    assert "copied exactly" in told
    # Nothing that would let it say more than the form holds.
    for word in ("score", "rank", "rating", "recommend"):
        assert word not in told.lower().replace("comments or scores", "")


async def test_an_answer_the_provider_keeps_back_is_still_an_answer() -> None:
    """Asked for JSON, a model may refuse in plain words (spec 006, section 7)."""
    def refuses(request):
        raise NotJson("I can't help with that.")

    marker = ModelMarker(model="a-marking-model", client=FakeClient(refuses))
    with llm.collecting() as calls, llm.timed("marker", marker.model):
        wrote = await marker.mark(SHOWN)

    assert wrote == "I can't help with that." and marks.parse(wrote) is None
    assert [(call.kind, call.outcome) for call in calls] == [("marker", "not json")]


async def test_a_recording_replays_and_belongs_to_its_prompt(tmp_path: Path) -> None:
    file = tmp_path / "applicant-marker--a-model.json"
    live = ModelMarker(model="a-model", client=FakeClient('{"marks": [{"item": 5}]}'))

    first = await RecordedMarker(file, live).mark(SHOWN)
    replayed = RecordedMarker(file)

    assert await replayed.mark(SHOWN) == first == '{"marks": [{"item": 5}]}'
    assert replayed.model == "a-model"
    assert json.loads(file.read_text())["model"] == "a-model"
    with pytest.raises(LookupError, match="No recorded answer"):
        await replayed.mark(SHOWN[:1])     # shown something else: never a guess


def test_a_key_alone_turns_no_marking_model_on() -> None:
    """Section 3.8: the model marks only once its numbers say it may. Until
    then its setting is empty, whatever else is set."""
    key = {"llm_api_key": "not-a-real-key", "llm_model": "a-model",
           "llm_writer_model": "a-bigger-model"}

    assert marks.marker_from_settings(Settings(_env_file=None)) is None
    assert marks.marker_from_settings(Settings(_env_file=None, **key)) is None
    assert marks.marker_from_settings(
        Settings(_env_file=None, llm_marker_model="a-marking-model")) is None, "no key"
    marker = marks.marker_from_settings(
        Settings(_env_file=None, **key, llm_marker_model="a-marking-model"))
    assert isinstance(marker, ModelMarker) and marker.model == "a-marking-model"


def test_no_test_can_reach_a_marking_model_whatever_the_local_settings_file_holds(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("KINSHIFT_LLM_API_KEY=a-real-looking-key\n"
                                   "KINSHIFT_LLM_MARKER_MODEL=a-marking-model\n")
    monkeypatch.chdir(tmp_path)

    settings = Settings()

    assert (settings.llm_api_key, settings.llm_marker_model) == ("", "")
    assert marks.marker_from_settings(settings) is None


# --- check 208: the owner's sheet -----------------------------------------------------------


def interviews(count: int = 60) -> list[dict]:
    languages = ("hinglish", "english", "hindi")
    return [{"id": f"p{n:02d}", "language": languages[n % 3], "kind": "partial",
             "situation_1": [f"Answer one of applicant {n:02d}.", "and a second message"],
             "situation_2": [f"Answer two of applicant {n:02d}."],
             "key": {item: (n + at) % 2 == 0 for at, item in enumerate(mark_scoring.ITEMS)},
             "note": f"a note about the key of {n}"}
            for n in range(1, count + 1)]


def filled(sheet: str, answer=lambda line_number: "yes") -> str:
    lines = sheet.splitlines()
    for at, line in enumerate(lines):
        if line.startswith("[ ]"):
            lines[at] = f"[{answer(at)}]" + line[3:]
    return "\n".join(lines) + "\n"


def test_check_208_the_sheet_holds_twenty_interviews_and_one_blank_for_each_item() -> None:
    cases = interviews()

    sheet = mark_scoring.sheet(cases, seed=7)

    chosen = mark_scoring.chosen(cases, seed=7)
    assert len(chosen) == 20 == len({case["id"] for case in chosen})
    assert sheet.count("\n[ ] ") == 160, "eight blanks an interview"
    for case in chosen:
        assert f"({case['id']})" in sheet
        for body in case["situation_1"] + case["situation_2"]:
            assert body in sheet
    left_out = [case for case in cases if case not in chosen]
    assert len(left_out) == 40 and not any(case["situation_2"][0] in sheet for case in left_out)


def test_check_208_the_sheet_holds_no_key_and_no_marks() -> None:
    cases = interviews()

    sheet = mark_scoring.sheet(cases, seed=7)

    assert "a note about the key" not in sheet
    for word in ("true", "false", "found", "keyword", "model"):
        assert word not in sheet.lower(), word
    # The checklist as the agency wrote it, and nothing about which is which.
    assert sheet.count("Says they would call an ambulance or an emergency number.") == 20


def test_check_208_one_seed_always_gives_the_same_sheet_and_another_seed_another() -> None:
    cases = interviews()

    assert mark_scoring.sheet(cases, seed=7) == mark_scoring.sheet(list(reversed(cases)), seed=7)
    assert mark_scoring.sheet(cases, seed=7) != mark_scoring.sheet(cases, seed=8)
    order = [case["id"] for case in mark_scoring.chosen(cases, seed=7)]
    assert order != sorted(order), "shuffled, not in the file's order"
    by_language = {language: sum(case["language"] == language
                                 for case in mark_scoring.chosen(cases, seed=7))
                   for language in ("hinglish", "english", "hindi")}
    assert sorted(by_language.values()) == [6, 7, 7], "from every language"


def test_check_208_a_filled_sheet_is_read_back_as_what_was_written() -> None:
    cases = interviews()
    sheet = filled(mark_scoring.sheet(cases, seed=7),
                   lambda line_number: " Yes " if line_number % 3 else "no")

    read = mark_scoring.read_sheet(sheet, cases)

    assert read.problems == [] and len(read.marks) == 20
    assert all(set(marks_) == set(mark_scoring.ITEMS) for marks_ in read.marks.values())
    said = [value for marks_ in read.marks.values() for value in marks_.values()]
    assert len(said) == 160 and True in said and False in said


def test_check_208_a_sheet_nobody_has_filled_in_says_so_and_holds_no_marks() -> None:
    cases = interviews()

    read = mark_scoring.read_sheet(mark_scoring.sheet(cases, seed=7), cases)

    assert read.marks == {} and read.untouched
    assert len(read.problems) == 160 and "is blank" in read.problems[0]


@pytest.mark.parametrize("wrote,problem", [
    ("", "is blank"), ("maybe", "is neither yes nor no"), ("y", "is neither yes nor no"),
    ("1", "is neither yes nor no"), ("yes?", "is neither yes nor no"),
    ("haan", "is neither yes nor no"),
])
def test_check_208_a_line_left_blank_or_filled_with_anything_else_is_reported(
        wrote: str, problem: str) -> None:
    cases = interviews()
    sheet = mark_scoring.sheet(cases, seed=7)
    first_blank = next(at for at, line in enumerate(sheet.splitlines()) if line.startswith("[ ]"))
    sheet = filled(sheet, lambda line_number: wrote if line_number == first_blank else "no")

    read = mark_scoring.read_sheet(sheet, cases)

    assert read.marks == {}, "one bad line and nothing is used: no mark is guessed"
    [reported] = read.problems
    assert problem in reported and f"line {first_blank + 1}" in reported
    assert not read.untouched


def test_check_208_a_sheet_with_a_line_missing_or_an_unknown_interview_is_reported() -> None:
    cases = interviews()
    sheet = filled(mark_scoring.sheet(cases, seed=7))
    lines = sheet.splitlines()
    gone = next(at for at, line in enumerate(lines) if line.startswith("[yes]"))

    missing = mark_scoring.read_sheet("\n".join(lines[:gone] + lines[gone + 1:]), cases)
    unknown = mark_scoring.read_sheet(sheet.replace("(p", "(q", 1), cases)

    assert missing.marks == {} and any("has 7 answers" in one for one in missing.problems)
    assert unknown.marks == {} and any("is not an interview" in one for one in unknown.problems)
