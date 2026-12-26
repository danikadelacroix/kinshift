"""Spec 009, section 3.10: what the API gives a screen about marks. Checks
199 (over HTTP), 213 and 214. No screen is built here.
"""

import json
import re
from uuid import uuid4

import httpx
from sqlalchemy import text

from kinshift import console, marks
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.llm import KeywordApplicantReader
from kinshift.marks import ScriptedMarker
from tests.desk import TooMany
from tests.test_marks_job import FORM
from tests.test_recruiter_api import (
    BASE,
    BREATH,
    EVERYTHING,
    FALL,
    KEY,
    _applications,
    _new_applicant,
    _run,
    _says,
    _start,
)

BY_KEYWORDS = ("Your answers to the two situations are compared with this agency's checklist "
               "by keyword matching, and a person reads them before anything is decided.")
BY_A_MODEL = ("Your answers to the two situations are compared with this agency's checklist "
              "by a language model run by another company, and a person reads them before "
              "anything is decided.")


def _client(db: Database, marker=None, recruit=None, **settings) -> httpx.AsyncClient:
    app = create_app(db, Settings(_env_file=None, **BASE, **settings), marker=marker,
                     recruit=recruit)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _interviewed(db: Database, client: httpx.AsyncClient, *said: str) -> tuple[dict, dict]:
    """A sandbox with one applicant who said these things, read and marked by
    the app's own jobs. Returns the applicant and their row in the list."""
    tenant_id = await _start(client)
    applicant = await _new_applicant(client)
    await _says(db, client, tenant_id, applicant["id"], *said,
                built=client._transport.app.state.handlers)
    [listed] = await _applications(client)
    return applicant, listed


def _keys(value) -> set[str]:
    """Every key anywhere inside a JSON value."""
    if isinstance(value, dict):
        return set(value) | {key for inner in value.values() for key in _keys(inner)}
    if isinstance(value, list):
        return {key for inner in value for key in _keys(inner)}
    return set()


# --- check 213: one application ---------------------------------------------------------


async def test_check_213_one_application_gives_each_situation_its_checklist_and_marks(
        db: Database) -> None:
    async with _client(db) as visitor:
        _, listed = await _interviewed(db, visitor, *EVERYTHING)

        full = (await visitor.get(f"/api/applications/{listed['id']}")).json()

    facts, situations = full["questions"][:5], full["questions"][5:]
    assert all(question["checklist"] == [] and question["found"] is None for question in facts)
    first, second = situations
    assert [item["item"] for item in first["checklist"]] == [
        "checks_for_injury", "gets_help", "calls_doctor", "tells_family_or_agency"]
    assert [item["says"] for item in second["checklist"]] == [
        "Says they would call an ambulance or an emergency number.",
        "Says they would stay with the person.",
        "Says they would call the family.",
        "Says they would tell the agency or the coordinator."]
    assert [item["mark_label"] for item in first["checklist"]] == [
        "Found", "No words found", "No words found", "Found"]
    assert [item["mark"] for item in second["checklist"]] == [
        "found", "not_found", "not_found", "not_found"]
    assert (first["found"], second["found"]) == ("2 of 4 found", "1 of 4 found")
    # A found item carries the applicant's own words and where they are.
    for situation, said in ((first, FALL), (second, BREATH)):
        [message] = situation["messages"]
        for item in situation["checklist"]:
            if item["mark"] != "found":
                assert item["quote"] is None
                continue
            quote = item["quote"]
            assert set(quote) == {"text", "message_id", "start", "end"}
            assert quote["message_id"] == message["id"]
            assert said[quote["start"]:quote["end"]] == quote["text"] != ""
    assert full["checked"]["at"] is not None
    assert {**full["checked"], "at": None} == {
        "state": "checked", "label": "Checked by keyword matching", "by": "keywords",
        "at": None, "caution": console.KEYWORD_CAUTION}
    assert full["actions"] == ["shortlist", "close"]
    [step] = [step for step in full["trail"] if step["type"] == "application.checked"]
    assert step["reason"] == ("Held the answers against the checklist: 3 of 8 found, "
                              "by keyword matching")


async def test_check_213_a_situation_not_answered_says_no_answer(db: Database) -> None:
    async with _client(db) as visitor:
        _, listed = await _interviewed(db, visitor, *EVERYTHING[:6], "pata nahi", "kya?",
                                       BREATH)

        full = (await visitor.get(f"/api/applications/{listed['id']}")).json()

    first, second = full["questions"][5:]
    assert [item["mark_label"] for item in first["checklist"]] == ["No answer"] * 4
    assert (first["found"], second["found"]) == ("No answer", "1 of 4 found")


async def test_check_213_an_interview_still_going_shows_the_checklist_with_no_marks(
        db: Database) -> None:
    async with _client(db) as visitor:
        _, listed = await _interviewed(db, visitor, *EVERYTHING[:7])

        full = (await visitor.get(f"/api/applications/{listed['id']}")).json()

    first, second = full["questions"][5:]
    assert len(first["checklist"]) == 4 == len(second["checklist"])
    assert {item["mark"] for item in first["checklist"] + second["checklist"]} == {None}
    assert (first["found"], second["found"]) == (None, None)
    assert full["checked"] == {"state": "not_finished", "by": None, "at": None, "caution": None,
                               "label": "The interview is not finished"}


async def test_check_213_a_models_marks_say_a_model_made_them(db: Database) -> None:
    async with _client(db, marker=ScriptedMarker(FORM)) as visitor:
        _, listed = await _interviewed(db, visitor, *EVERYTHING)

        full = (await visitor.get(f"/api/applications/{listed['id']}")).json()

    assert (listed["checked"]["label"], listed["checked"]["caution"]) == (
        "Checked by a model", None)
    assert [question["found"] for question in full["questions"][5:]] == [
        "2 of 4 found", "1 of 4 found"]
    assert full["questions"][6]["checklist"][0]["quote"]["text"] == "turant ambulance bulaungi"


# --- check 213: the list -----------------------------------------------------------------


async def test_check_213_the_list_says_whether_each_was_checked_and_holds_no_count(
        db: Database) -> None:
    async with _client(db) as visitor:
        tenant_id = await _start(visitor)
        built = visitor._transport.app.state.handlers
        done, going = await _new_applicant(visitor), await _new_applicant(visitor)
        await _says(db, visitor, tenant_id, done["id"], *EVERYTHING, built=built)
        await _says(db, visitor, tenant_id, going["id"], "Namaste", built=built)

        listed = await _applications(visitor)

    assert [(one["person"]["name"], one["checked"]["label"]) for one in listed] == [
        ("Applicant 2", "The interview is not finished"),
        ("Applicant 1", "Checked by keyword matching")]
    # Rule 49: nothing in a list counts what was found, so nothing can be
    # sorted or compared by it. "answered" and "of" are spec 008's count of
    # questions, not of marks.
    assert not _keys(listed) & {"found", "checklist", "marks", "score", "total", "rank"}
    assert not re.search(r"\d+ of \d+", json.dumps(listed))
    assert "found" not in json.dumps(listed).lower()


# --- check 199, over HTTP ----------------------------------------------------------------


async def test_check_199_check_again_is_refused_in_a_sentence_when_it_would_do_nothing(
        db: Database) -> None:
    async with _client(db) as visitor:
        _, listed = await _interviewed(db, visitor, *EVERYTHING)

        refused = await visitor.post(f"/api/applications/{listed['id']}/check-again")
        missing = await visitor.post(f"/api/applications/{uuid4()}/check-again")

    assert "check_again" not in listed["actions"]
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "These answers were checked by keyword matching, and there is no model to ask.")
    assert missing.status_code == 404


async def test_check_199_keyword_marks_are_checked_again_by_the_model_when_asked(
        db: Database) -> None:
    answers = iter([TooMany(), FORM])

    def marker(shown) -> str:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async with _client(db, marker=ScriptedMarker(marker)) as visitor:
        tenant_id = await _start(visitor)
        built = visitor._transport.app.state.handlers
        applicant = await _new_applicant(visitor)
        await _says(db, visitor, tenant_id, applicant["id"], *EVERYTHING, built=built)
        [at_the_limit] = await _applications(visitor)

        asked = await visitor.post(f"/api/applications/{at_the_limit['id']}/check-again")
        await _run(db, tenant_id, built)                      # the queued marking runs
        [after] = await _applications(visitor)
        again = await visitor.post(f"/api/applications/{at_the_limit['id']}/check-again")

    assert at_the_limit["checked"]["by"] == "keywords"
    assert at_the_limit["actions"] == ["shortlist", "close", "check_again"]
    assert asked.status_code == 200 and asked.json()["id"] == at_the_limit["id"]
    assert (after["checked"]["by"], after["actions"]) == ("model", ["shortlist", "close"])
    assert (again.status_code, again.json()["detail"]) == (
        409, "A model has already checked these answers. It is not asked a second time.")


async def test_check_199_another_sandbox_cannot_ask(db: Database) -> None:
    async with _client(db) as one, _client(db) as other:
        _, listed = await _interviewed(db, one, *EVERYTHING)
        await _start(other)

        refused = await other.post(f"/api/applications/{listed['id']}/check-again")

    assert refused.status_code == 404


# --- check 214 ----------------------------------------------------------------------------


async def test_check_214_with_no_key_keywords_mark_and_the_page_is_given_the_sentence(
        db: Database) -> None:
    async with _client(db) as visitor:
        reading = (await visitor.get("/api/reading")).json()
        await visitor.post("/api/sandbox")
        me = (await visitor.get("/api/me")).json()

    assert reading["marker"] == "keywords" and reading["applicant_notice"] == BY_KEYWORDS
    assert (me["marker"], me["applicant_notice"]) == ("keywords", BY_KEYWORDS)
    assert marks.notice("keywords") == BY_KEYWORDS


async def test_check_214_with_a_key_and_no_marking_model_keywords_still_mark(
        db: Database) -> None:
    """Section 3.8: the model marks only once its numbers say it may, and
    until then its setting is empty."""
    # The key is not a real one: the facts are read by keywords here, so that
    # nothing in this test reaches for a network.
    async with _client(db, recruit=KeywordApplicantReader(), **KEY) as visitor:
        reading = (await visitor.get("/api/reading")).json()
        _, listed = await _interviewed(db, visitor, *EVERYTHING)
        async with db.transaction() as conn:
            marker_calls = (await conn.execute(text(
                "SELECT count(*) FROM model_calls WHERE kind = 'marker'"))).scalar_one()

    assert reading["marker"] == "keywords" and reading["applicant_notice"] == BY_KEYWORDS
    assert listed["checked"]["by"] == "keywords" and marker_calls == 0


async def test_check_214_with_a_marking_model_the_sentence_says_so(db: Database) -> None:
    async with _client(db, marker=ScriptedMarker(FORM)) as visitor:
        reading = (await visitor.get("/api/reading")).json()

    assert reading["marker"] == "model" and reading["applicant_notice"] == BY_A_MODEL
    # Nothing about which company or which model (spec 006, rule 34).
    assert set(reading) == {"reader", "writer", "applicant_reader", "marker",
                            "applicant_notice", "report_reader", "care_family_reader",
                            "note_writer"}
