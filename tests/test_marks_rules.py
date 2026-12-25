"""Spec 009, section 3.9: rules I20 and I21, and what a simulated day says
about marks. Checks 210 and 211 (the small version: the 300 agencies are a
script's work).

A rule that has never been seen to fail proves nothing by passing, so each
is shown data broken on purpose, one way at a time.
"""

from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from kinshift.db import Database
from kinshift.simulator import check, run_scenario
from tests.agency import Agency
from tests.recruit import (
    BREATH,
    FALL,
    SHORT,
    application_of,
    build_recruiter,
    interviewed,
    marks_of,
    new_applicant,
)


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


@pytest.fixture
async def marked(db: Database, tenant: UUID) -> tuple[Agency, UUID, UUID]:
    """A finished interview with its marks, to break in one way at a time."""
    agency = await build_recruiter(db, tenant)
    person = await interviewed(agency)
    return agency, person, (await application_of(agency, person)).id


async def _broken(agency: Agency, rule: str) -> list[str]:
    async with agency.db.transaction(agency.tenant) as conn:
        return [found for found in await check(conn, agency.tenant) if found.startswith(rule)]


async def _do(agency: Agency, sql: str, **params) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text(sql), params)


async def _message(agency: Agency, person: UUID, body: str, direction: str = "in") -> int:
    return (await agency.one(
        "SELECT m.id FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = :d AND m.body = :body ORDER BY m.id LIMIT 1",
        p=person, d=direction, body=body)).id


async def _point_at(agency: Agency, item: str, message_id: int, quote: str) -> None:
    """Make one found mark quote these words of another message, exactly as
    they stand there, so that only which message it is can be wrong."""
    body = (await agency.one("SELECT body FROM messages WHERE id = :id", id=message_id)).body
    start = body.index(quote)
    await _do(agency, "UPDATE application_marks SET message_id = :m, quote = :q, starts = :s, "
                      "ends = :e WHERE item = :item",
              m=message_id, q=quote, s=start, e=start + len(quote), item=item)


async def test_a_marked_interview_breaks_no_rule(marked) -> None:
    agency, person, _ = marked
    assert sorted(mark.mark for mark in (await marks_of(agency, person)).values()) == [
        "found"] * 4 + ["not_found"] * 4
    async with agency.db.transaction(agency.tenant) as conn:
        assert await check(conn, agency.tenant) == []


# --- I20: a found mark's quote is in the message it names ------------------------------


async def test_rule_i20_notices_a_quote_the_message_does_not_hold(marked) -> None:
    agency, _, _ = marked
    assert await _broken(agency, "I20") == []

    await _do(agency, "UPDATE application_marks SET quote = 'ambulance zaroor bulaungi' "
                      "WHERE item = 'calls_ambulance'")

    [found] = await _broken(agency, "I20")
    assert "is not what its message says there" in found


async def test_rule_i20_notices_a_quote_that_starts_inside_a_word(marked) -> None:
    """Word for word: "ambulance bulaungi" is not found in "noambulance"."""
    agency, _, _ = marked

    await _do(agency, "UPDATE application_marks SET starts = starts + 1, "
                      "quote = substr(quote, 2) WHERE item = 'calls_ambulance'")

    [found] = await _broken(agency, "I20")
    assert "does not start and end on whole words" in found


async def test_rule_i20_notices_a_quote_from_a_message_we_sent(marked) -> None:
    agency, person, _ = marked
    ours = (await agency.one(
        "SELECT m.id, m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'out' ORDER BY m.id DESC LIMIT 1", p=person))

    await _point_at(agency, "calls_ambulance", ours.id, " ".join(ours.body.split()[:3]))

    [found] = await _broken(agency, "I20")
    assert "is not the applicant's own" in found


async def test_rule_i20_notices_a_quote_from_somebody_elses_message(marked) -> None:
    agency, _, _ = marked
    other = await new_applicant(agency, phone="+91 98765 00777")
    await agency.says(other, "Namaste, turant ambulance bulaungi")

    await _point_at(agency, "calls_ambulance",
                    await _message(agency, other, "Namaste, turant ambulance bulaungi"),
                    "turant ambulance bulaungi")

    [found] = await _broken(agency, "I20")
    assert "is not the applicant's own" in found


async def test_rule_i20_notices_a_quote_from_the_answer_to_another_question(marked) -> None:
    agency, person, _ = marked
    assert FALL != BREATH

    # The words are the applicant's own, but they were said about the fall.
    await _point_at(agency, "calls_ambulance", await _message(agency, person, FALL),
                    "family ko call karungi")

    [found] = await _broken(agency, "I20")
    assert "is not behind that question's answer" in found


# --- I21: marks only where they belong ---------------------------------------------------


async def test_rule_i21_notices_marks_for_an_interview_that_did_not_finish(marked) -> None:
    agency, _, application_id = marked
    assert await _broken(agency, "I21") == []

    await _do(agency, "UPDATE applications SET stage = 'interviewing', asked = 'situation_2', "
                      "finished_at = NULL, marked_by = NULL, marked_at = NULL WHERE id = :a",
              a=application_id)

    found = await _broken(agency, "I21")
    assert len(found) == 1 and "an interview that has not finished" in found[0]


async def test_rule_i21_notices_a_mark_for_an_item_not_on_the_checklist(marked) -> None:
    agency, _, _ = marked

    await _do(agency, "UPDATE application_marks SET item = 'wears_gloves' "
                      "WHERE item = 'gets_help'")

    found = await _broken(agency, "I21")
    assert any("is not on the agency's checklist" in one for one in found)
    assert any("has no mark for" in one for one in found), "and the real item now has none"


async def test_rule_i21_notices_a_checked_application_with_an_item_left_out(marked) -> None:
    agency, _, _ = marked

    await _do(agency, "DELETE FROM application_marks WHERE item = 'stays_with_them'")

    [found] = await _broken(agency, "I21")
    assert "has no mark for situation_2 stays_with_them" in found


async def test_rule_i21_notices_no_answer_said_of_a_situation_that_was_answered(marked) -> None:
    agency, _, _ = marked

    await _do(agency, "UPDATE application_marks SET mark = 'no_answer' "
                      "WHERE item = 'stays_with_them'")

    [found] = await _broken(agency, "I21")
    assert "says no answer of a situation that was answered" in found


async def test_rule_i21_notices_a_mark_given_for_a_situation_that_was_not_answered(
        db: Database, tenant: UUID) -> None:
    """Found by a deliberate break, 24 Dec 2026: this half of the rule had
    never been shown a case where it must speak."""
    agency = await build_recruiter(db, tenant)
    await interviewed(agency, FALL, (SHORT, SHORT))    # the second: asked twice, no answer
    assert await _broken(agency, "I21") == []

    await _do(agency, "UPDATE application_marks SET mark = 'not_found' "
                      "WHERE item = 'stays_with_them'")

    [found] = await _broken(agency, "I21")
    assert "is given for a situation that was not answered" in found
    assert "situation_2 stays_with_them" in found


async def test_rule_i21_would_notice_two_marks_for_one_item_if_the_database_allowed_them(
        marked) -> None:
    """Kept by a unique index, so the rule can only be shown the index."""
    agency, _, application_id = marked
    with pytest.raises(IntegrityError, match="application_marks_one_per_item"):
        await _do(agency, "INSERT INTO application_marks (tenant_id, application_id, question, "
                          "item, mark) VALUES (:t, :a, 'situation_1', 'gets_help', 'not_found')",
                  t=agency.tenant, a=application_id)


async def test_the_database_refuses_a_found_mark_with_no_quote(marked) -> None:
    """Rule 48, kept where no code can forget it."""
    agency, _, _ = marked
    with pytest.raises(IntegrityError):
        await _do(agency, "UPDATE application_marks SET quote = NULL WHERE mark = 'found'")
    with pytest.raises(IntegrityError):
        await _do(agency, "UPDATE application_marks SET mark = 'found' WHERE mark = 'not_found'")


async def test_rule_i16_looks_inside_a_quote_too(marked) -> None:
    agency, _, _ = marked
    assert await _broken(agency, "I16") == []

    await _do(agency, "UPDATE application_marks SET quote = 'aadhaar 1234 5678 9012 hai' "
                      "WHERE item = 'calls_ambulance'")

    [found] = await _broken(agency, "I16")
    assert "a mark" in found


# --- check 211, small: simulated days -----------------------------------------------------


@pytest.mark.parametrize("seed", range(80, 84))
async def test_check_211_every_finished_interview_is_marked_and_no_model_is_called(
        pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed, applicants=10, workers=3)

    assert outcome.violations == [], f"seed {seed}"
    assert outcome.interviews_finished > 0
    assert outcome.interviews_marked == outcome.interviews_finished
    assert outcome.marker_calls == 0, "a simulated applicant costs no model call (rule 53)"


async def test_check_211_the_simulated_marks_are_not_all_found_and_not_all_missing(
        pooled: Database) -> None:
    """A measure that has only ever been 100% has not been tested."""
    days = [await run_scenario(pooled, seed=seed, applicants=10, workers=3)
            for seed in range(80, 84)]

    found, made = (sum(day.marks_found for day in days), sum(day.marks_made for day in days))
    assert 0 < found < made
    assert all(day.marks_made <= 8 * day.interviews_marked for day in days)


async def test_check_211_the_same_seed_gives_the_same_marks_twice(pooled: Database) -> None:
    # One worker, as in every "same seed twice" test: with several, which job
    # of two runs first is the machine's choice, and a shift's minutes differ.
    first = await run_scenario(pooled, seed=82, applicants=10)
    second = await run_scenario(pooled, seed=82, applicants=10)

    assert (first.interviews_marked, first.marks_found, first.marks_made) == (
        second.interviews_marked, second.marks_found, second.marks_made)
    assert first.summary() == second.summary()
    assert first.interviews_marked > 0


async def test_check_211_with_an_owner_deciding_every_finished_interview_is_still_marked(
        pooled: Database) -> None:
    """Rule 47 the other way round: a decision does not stop a mark either."""
    outcome = await run_scenario(pooled, seed=91, applicants=10, workers=3, owner=True)

    assert outcome.violations == []
    assert outcome.interviews_marked == outcome.interviews_finished > 0
