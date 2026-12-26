"""Spec 011, section 3.9: what the API gives for the note after a visit and
the weekly question, the sandbox's settings and its demo call. Check 322, and
the sandbox's part of checks 268 and 282.

No screen is built for this. A care view is the other session's work; these
endpoints give it everything, so it would format nothing and decide nothing.
"""

from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import text

from kinshift import care_notes, care_weekly, shift_monitor, tenants
from kinshift.db import Database, from_json
from tests.test_care_api import _care_cases, _client, _demo, _pass, _say, _start

QUESTION = {"english": "How has {client}'s care been this week? Reply Fine, or write here "
                       "what we should know.",
            "hinglish": "Is hafte {client} ki dekhbhaal kaisi rahi? Theek likh dijiye, ya jo "
                        "hamein pata hona chahiye woh yahin likh dijiye."}


def _starts_at(monkeypatch: pytest.MonkeyPatch, hour: int) -> None:
    """A new sandbox starts at this hour of its own day, whatever the real
    hour is. A sandbox is seeded from the real time of day, and a note or a
    weekly question is not sent at night: a test that left the hour alone
    would pass all day and fail every evening."""
    create = tenants.create

    async def at_that_hour(conn, **made):
        tenant_id = await create(conn, **made)
        if made.get("kind") == "sandbox":
            row = (await conn.execute(
                text("SELECT tenant_now(:t) AS now, timezone FROM tenants WHERE id = :t"),
                {"t": tenant_id})).one()
            local = row.now.astimezone(ZoneInfo(row.timezone))
            wanted = local.replace(hour=hour, minute=0, second=0, microsecond=0)
            if wanted <= local:
                wanted += timedelta(days=1)
            await conn.execute(
                text("UPDATE tenants SET clock_epoch_virtual = clock_epoch_virtual "
                     "+ make_interval(secs => :s) WHERE id = :t"),
                {"s": (wanted - local).total_seconds(), "t": tenant_id})
        return tenant_id

    monkeypatch.setattr(tenants, "create", at_that_hour)


@pytest.fixture
async def owner(db: Database, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    """A visitor whose sandbox starts at ten in the morning."""
    _starts_at(monkeypatch, 10)
    async with _client(db) as client:
        yield client


async def _visit(db: Database, tenant_id: UUID, nth: int = 0) -> dict:
    """One short visit for the nth client by name, under way and ending in ten
    sandbox minutes, with a free caregiver checked in. The test puts it there
    itself: which of a sandbox's own visits are over depends on the hour."""
    async with db.transaction(tenant_id) as conn:
        row = (await conn.execute(text(
            """
            WITH slot AS (
                SELECT tenant_now(:t) - interval '50 minutes' AS starts_at,
                       tenant_now(:t) + interval '10 minutes' AS ends_at
            )
            INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at, ends_at,
                                status, confirmed_at, checked_in_at)
            SELECT :t, c.id, p.id, slot.starts_at, slot.ends_at, 'checked_in',
                   slot.starts_at, slot.starts_at
            FROM slot,
                 LATERAL (SELECT c.id FROM clients c ORDER BY c.name LIMIT 1 OFFSET :nth) c,
                 LATERAL (
                    SELECT p.id FROM people p
                    WHERE p.role = 'caregiver' AND NOT EXISTS (
                        SELECT 1 FROM shifts s WHERE s.caregiver_id = p.id
                          AND s.starts_at < slot.ends_at + :rest * interval '1 hour'
                          AND s.ends_at > slot.starts_at - :rest * interval '1 hour')
                    ORDER BY p.phone LIMIT 1) p
            RETURNING id, client_id
            """), {"t": tenant_id, "rest": shift_monitor.REST_HOURS, "nth": nth})).one()
        await shift_monitor.schedule_shift_timers(conn, tenant_id, row.id)
        client = (await conn.execute(text(
            "SELECT c.name, c.family_id, p.name AS family, p.language FROM clients c "
            "JOIN people p ON p.id = c.family_id WHERE c.id = :c"), {"c": row.client_id})).one()
    return {"shift": str(row.id), "client_id": str(row.client_id), "client": client.name,
            "family_id": str(client.family_id), "family": client.family,
            "language": client.language}


async def _report_of(db: Database, client: httpx.AsyncClient, tenant_id: UUID,
                     shift: str, state: str = "finished") -> dict:
    """Let the visit end by its own timer and its simulated caregiver answer."""
    for _ in range(12):
        await _pass(db, tenant_id, 2)
        found = [r for r in (await client.get("/api/reports")).json()
                 if r["shift"]["id"] == shift and r["state"] == state]
        if found:
            return (await client.get(f"/api/reports/{found[0]['id']}")).json()
    raise AssertionError(f"the visit's report never came to {state}")


async def _chat(client: httpx.AsyncClient, person_id: str) -> list[dict]:
    response = await client.get("/api/chat/messages", params={"person_id": person_id})
    assert response.status_code == 200, response.text
    return response.json()


async def _ended_visit(db: Database, client: httpx.AsyncClient, nth: int = 0) -> tuple[UUID, dict]:
    tenant_id = await _start(client)
    visit = await _visit(db, tenant_id, nth)
    visit["report"] = await _report_of(db, client, tenant_id, visit["shift"])
    return tenant_id, visit


# --- the sandbox -------------------------------------------------------------------


async def test_a_sandbox_has_notes_and_the_weekly_question_on(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id = await _start(owner)

    async with db.transaction() as conn:
        settings = await tenants.settings(conn, tenant_id)
        timers = (await conn.execute(text(
            "SELECT payload, run_at FROM jobs WHERE tenant_id = :t AND kind = 'weekly_question'"),
            {"t": tenant_id})).all()
    async with db.transaction(tenant_id) as conn:
        families = (await conn.execute(text(
            "SELECT count(*) FROM clients WHERE family_id IS NOT NULL"))).scalar_one()

    assert settings["care_notes"] is True
    # Thirty minutes on a clock sixty times as fast is half a real minute: a
    # visitor answering a report as the caregiver would never be in time. Two
    # real minutes, in the sandbox's own seconds.
    assert settings["care_note_wait_seconds"] == 120 * 60
    assert settings["care_note_wait_seconds"] > care_notes.NOTE_WAIT_SECONDS
    assert settings["care_weekly"] is True
    asked = settings["care_weekly_question"]
    assert {key: asked[key] for key in QUESTION} == QUESTION
    assert set(asked["again"]) == {"english", "hinglish", "hindi"}
    assert "care_weekly_last" not in settings and "sim_care_families" not in settings
    # One timer a client with a family, for week 1, a week on at eleven.
    assert len(timers) == families == 16
    assert {from_json(timer.payload)["week"] for timer in timers} == {1}
    assert len({from_json(timer.payload)["client_id"] for timer in timers}) == 16
    assert len({timer.run_at for timer in timers}) == 1


async def test_the_new_endpoints_need_a_sandbox(db: Database) -> None:
    async with _client(db) as stranger:
        assert (await stranger.get("/api/weekly-questions")).status_code == 401
        assert (await stranger.get(f"/api/weekly-questions/{uuid4()}")).status_code == 401
        assert (await stranger.post("/api/demo/weekly-question")).status_code == 401


# --- a report's note ---------------------------------------------------------------


async def test_check_322_a_report_returns_the_note_that_was_sent(
        db: Database, owner: httpx.AsyncClient) -> None:
    _, visit = await _ended_visit(db, owner)

    note = visit["report"]["note"]

    assert (note["state"], note["told_us"], note["worded"]) == ("sent", True, False)
    assert note["why"] is None and note["waiting_for"] is None
    assert note["at"] is not None
    assert note["family"] == {"id": visit["family_id"], "name": visit["family"]}
    said = [m["body"] for m in await _chat(owner, visit["family_id"]) if m["direction"] == "out"]
    assert said == [note["said"]], "the note as the family was sent it, and nothing else"
    assert visit["client"] in note["said"]
    assert visit["report"]["caregiver"]["name"] in note["said"]
    steps = [step["type"] for step in (await owner.get("/api/timeline")).json()]
    assert steps.count("care.note_sent") == 1


async def test_check_322_a_report_with_a_care_case_returns_the_note_as_held(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, pressed, case = await _demo(db, owner)
    listed = [r for r in (await owner.get("/api/reports")).json()
              if r["shift"]["id"] == pressed["shift_id"]]

    held = (await owner.get(f"/api/reports/{listed[0]['id']}")).json()["note"]

    assert (held["state"], held["waiting_for"], held["told_us"]) == ("held", "case", False)
    assert held["why"] == care_notes.HELD["case"]
    assert "a care case about this visit is open" in held["why"]
    assert held["said"] is None and held["at"] is None

    # The owner speaks to the family: the note is not sent, and says why.
    spoke = await owner.post(f"/api/cases/{case['id']}/spoke-to-family")
    assert spoke.status_code == 200, spoke.text
    await _pass(db, tenant_id, 0.1)
    after = (await owner.get(f"/api/reports/{listed[0]['id']}")).json()["note"]
    assert (after["state"], after["waiting_for"]) == ("not_sent", None)
    assert after["why"] == "No note: the owner has spoken to the family about this visit"
    assert after["said"] is None and after["at"] is not None


async def test_check_322_closed_as_nothing_wrong_the_held_note_goes_without_told_us(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, pressed, case = await _demo(db, owner)
    (report,) = [r for r in (await owner.get("/api/reports")).json()
                 if r["shift"]["id"] == pressed["shift_id"]]

    closed = await owner.post(f"/api/cases/{case['id']}/nothing-wrong")
    assert closed.status_code == 200, closed.text
    await _pass(db, tenant_id, 0.1)

    note = (await owner.get(f"/api/reports/{report['id']}")).json()["note"]
    assert (note["state"], note["told_us"], note["why"]) == ("sent", False, None)
    assert pressed["caregiver"] in note["said"]


async def test_a_report_whose_note_is_not_decided_yet_has_none(
        db: Database, owner: httpx.AsyncClient) -> None:
    """The demo's caregiver, played by the visitor, has not answered: the
    report is open and the note waits for it or for its two real minutes."""
    tenant_id = await _start(owner)
    pressed = (await owner.post("/api/demo/care-problem")).json()
    assert (await _say(owner, pressed["caregiver_id"], "Namaste")).status_code == 202
    await _pass(db, tenant_id, 0.1)

    report = await _report_of(db, owner, tenant_id, pressed["shift_id"], state="open")

    assert report["note"] is None


# --- the weekly question -----------------------------------------------------------


async def test_check_322_the_demo_asks_one_family_now(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, visit = await _ended_visit(db, owner)

    pressed = await owner.post("/api/demo/weekly-question")

    assert pressed.status_code == 202, pressed.text
    asked = pressed.json()
    # The only client whose visit has ended: nobody else may be asked yet.
    assert asked["client"] == {"id": visit["client_id"], "name": visit["client"]}
    assert asked["family"] == {"id": visit["family_id"], "name": visit["family"]}
    assert (asked["state"], asked["week"], asked["asked_twice"]) == ("open", 1, False)
    assert asked["how"] == "Asked, and not answered yet"
    assert asked["asked_at"] is not None and asked["closes_at"] > asked["asked_at"]
    assert asked["ended_at"] is None and asked["case_id"] is None and asked["said"] == []
    question = QUESTION.get(visit["language"])
    if question is not None:
        assert asked["question"] == question.format(client=visit["client"])
    await _pass(db, tenant_id, 0.1)
    sent = [m["body"] for m in await _chat(owner, visit["family_id"]) if m["direction"] == "out"]
    assert sent[-1] == asked["question"]
    assert (await owner.get("/api/weekly-questions")).json() == [asked]
    steps = [step["type"] for step in (await owner.get("/api/timeline")).json()]
    assert "demo.weekly_question" in steps and "care.weekly_asked" in steps


async def test_check_322_a_fine_is_saved_and_the_question_says_so(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, visit = await _ended_visit(db, owner)
    asked = (await owner.post("/api/demo/weekly-question")).json()
    await _pass(db, tenant_id, 0.1)

    assert (await _say(owner, visit["family_id"], "Theek hai")).status_code == 202
    await _pass(db, tenant_id, 0.2)

    one = (await owner.get(f"/api/weekly-questions/{asked['id']}")).json()
    assert (one["state"], one["how"], one["said"]) == ("fine", "Answered: fine", ["Theek hai"])
    assert one["ended_at"] is not None and one["case"] is None
    assert [step["type"] for step in one["trail"]] == [
        "care.weekly_asked", "demo.weekly_question", "care.weekly_answered"]
    (listed,) = (await owner.get("/api/weekly-questions")).json()
    assert {key: one[key] for key in listed} == listed, "the list shows the same as the one"


async def test_check_322_their_own_words_come_with_the_case(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, visit = await _ended_visit(db, owner)
    asked = (await owner.post("/api/demo/weekly-question")).json()
    await _pass(db, tenant_id, 0.1)
    words = "Theek hai par subah thoda jaldi aa jayein"

    assert (await _say(owner, visit["family_id"], words)).status_code == 202
    await _pass(db, tenant_id, 0.2)

    one = (await owner.get(f"/api/weekly-questions/{asked['id']}")).json()
    assert (one["state"], one["said"]) == ("words", [words])
    assert one["how"] == "Answered in their own words, to the owner"
    assert one["case"]["id"] == one["case_id"] and one["case"]["status"] == "open"
    assert one["case"]["kind"] == "chat" and one["case"]["words"] == [words]
    assert one["case"]["reason"] == "Answered the weekly question in their own words"


async def test_check_322_a_question_that_is_not_there_and_another_sandboxs(
        db: Database, owner: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _ = await _ended_visit(db, owner)
    asked = (await owner.post("/api/demo/weekly-question")).json()

    assert (await owner.get(f"/api/weekly-questions/{uuid4()}")).status_code == 404
    async with _client(db) as other:
        await _start(other)
        assert (await other.get("/api/weekly-questions")).json() == []
        assert (await other.get(f"/api/weekly-questions/{asked['id']}")).status_code == 404


# --- the demo's limits -------------------------------------------------------------


async def test_check_322_the_demo_is_refused_in_a_sentence_before_any_visit_has_ended(
        db: Database, owner: httpx.AsyncClient) -> None:
    """The demo brings a family's weekly timer forward. It skips no rule: at
    ten on a sandbox's first morning no visit has ended, so nobody is asked."""
    await _start(owner)

    pressed = await owner.post("/api/demo/weekly-question")

    assert pressed.status_code == 409
    assert pressed.json()["detail"] == (
        "No family can be asked yet. The weekly question goes to a family whose client "
        "has had a visit end this week, with no care case open.")
    assert (await owner.get("/api/weekly-questions")).json() == []
    steps = [step["type"] for step in (await owner.get("/api/timeline")).json()]
    assert "demo.weekly_question" not in steps, "a refusal leaves nothing behind"


async def test_check_322_the_demo_is_refused_in_a_sentence_at_night(
        db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    _starts_at(monkeypatch, 22)
    async with _client(db) as visitor:
        await _start(visitor)

        pressed = await visitor.post("/api/demo/weekly-question")

        assert pressed.status_code == 409
        assert pressed.json()["detail"] == (
            "It is night in this sandbox. A family is not written to between 9 pm and 6 am.")
        assert (await visitor.get("/api/weekly-questions")).json() == []


async def test_check_322_a_family_with_a_care_case_open_is_passed_over(
        db: Database, owner: httpx.AsyncClient) -> None:
    """The demo's care case is for the only visit that has ended."""
    _, pressed, case = await _demo(db, owner)
    assert [c["id"] for c in await _care_cases(owner)] == [case["id"]]

    refused = await owner.post("/api/demo/weekly-question")

    assert refused.status_code == 409 and "No family can be asked yet" in refused.json()["detail"]


async def test_check_322_three_demo_questions_a_sandbox_and_a_fourth_is_refused(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id = await _start(owner)
    visits = [await _visit(db, tenant_id, nth) for nth in range(4)]
    for visit in visits:
        await _report_of(db, owner, tenant_id, visit["shift"])

    pressed = [await owner.post("/api/demo/weekly-question") for _ in range(4)]

    assert [one.status_code for one in pressed] == [202, 202, 202, 429]
    assert pressed[3].json()["detail"] == "This sandbox has had its 3 demo weekly questions."
    asked = [one.json()["family"]["id"] for one in pressed[:3]]
    assert len(set(asked)) == 3, "a family is asked once a week, the demo included"
    assert set(asked) <= {visit["family_id"] for visit in visits}
    assert len((await owner.get("/api/weekly-questions")).json()) == 3


async def test_the_same_family_is_not_asked_twice_by_the_demo(
        db: Database, owner: httpx.AsyncClient) -> None:
    """One client's visit has ended, so one family can be asked: once."""
    _, visit = await _ended_visit(db, owner)

    first = await owner.post("/api/demo/weekly-question")
    second = await owner.post("/api/demo/weekly-question")

    assert (first.status_code, second.status_code) == (202, 409)
    assert first.json()["family"]["id"] == visit["family_id"]
    assert len((await owner.get("/api/weekly-questions")).json()) == 1


async def _two_ended_visits(db: Database, owner: httpx.AsyncClient) -> tuple[UUID, list[dict]]:
    tenant_id = await _start(owner)
    visits = [await _visit(db, tenant_id, nth) for nth in range(2)]
    for visit in visits:
        await _report_of(db, owner, tenant_id, visit["shift"])
    return tenant_id, visits


async def test_a_family_that_has_answered_this_week_is_passed_over_by_the_demo(
        db: Database, owner: httpx.AsyncClient) -> None:
    """Two clients' visits have ended. The first family is asked and answers;
    the demo then asks the other family, and after that nobody. (While a
    question is open, "asked this week" and "still open" keep the same family
    out, and with one family "passed over" and "refused" look the same.)"""
    tenant_id, _ = await _two_ended_visits(db, owner)
    first = (await owner.post("/api/demo/weekly-question")).json()
    await _pass(db, tenant_id, 0.1)
    assert (await _say(owner, first["family"]["id"], "Theek hai")).status_code == 202
    await _pass(db, tenant_id, 0.2)
    answered = (await owner.get(f"/api/weekly-questions/{first['id']}")).json()
    assert answered["state"] == "fine"

    second = await owner.post("/api/demo/weekly-question")
    third = await owner.post("/api/demo/weekly-question")

    assert second.status_code == 202, second.text
    assert second.json()["family"]["id"] != first["family"]["id"]
    assert third.status_code == 409, "both families have been asked this week"


async def test_a_family_whose_chat_the_owner_holds_is_passed_over_by_the_demo(
        db: Database, owner: httpx.AsyncClient) -> None:
    """Two clients' visits have ended, and the owner has taken over the chat
    of the family the demo would ask first. It asks the other, and the first
    family's week is not used up."""
    tenant_id, visits = await _two_ended_visits(db, owner)
    async with db.transaction(tenant_id) as conn:
        phones = {str(row.id): row.phone for row in await conn.execute(
            text("SELECT id, phone FROM people WHERE role = 'family'"))}
    held, free = sorted((visit["family_id"] for visit in visits), key=phones.__getitem__)
    assert (await owner.post(f"/api/chats/{held}/take-over")).status_code == 200

    pressed = await owner.post("/api/demo/weekly-question")

    assert pressed.status_code == 202, pressed.text
    assert pressed.json()["family"]["id"] == free
    listed = (await owner.get("/api/weekly-questions")).json()
    assert [one["family"]["id"] for one in listed] == [free]


async def test_the_demo_keeps_the_weekly_timers_going(
        db: Database, owner: httpx.AsyncClient) -> None:
    """The demo is the family's own timer come early: the row is this week's,
    next week's timer is set from the week's own time, and the timer that was
    brought forward does nothing when its hour comes."""
    tenant_id, visit = await _ended_visit(db, owner)
    asked = (await owner.post("/api/demo/weekly-question")).json()

    async with db.transaction() as conn:
        timers = [from_json(row.payload) for row in await conn.execute(text(
            "SELECT payload FROM jobs WHERE tenant_id = :t AND kind = 'weekly_question' "
            "AND payload ->> 'client_id' = :c ORDER BY payload ->> 'week'"),
            {"t": tenant_id, "c": visit["client_id"]})]
    assert [timer["week"] for timer in timers] == [1, 2]
    first, second = (care_weekly.datetime.fromisoformat(timer["due_at"]) for timer in timers)
    assert second - first == timedelta(days=7)

    async with db.transaction(tenant_id) as conn:
        await care_weekly.due(conn, tenant_id, UUID(visit["client_id"]), 1, timers[0]["due_at"])
    assert (await owner.get("/api/weekly-questions")).json() == [asked]


# --- who reads and who writes --------------------------------------------------------


async def test_check_309_reading_says_who_words_the_note(db: Database) -> None:
    async with _client(db) as plain:
        without = (await plain.get("/api/reading")).json()
    async with _client(db, llm_api_key="not-a-real-key", llm_model="a-model") as keyed:
        with_key = (await keyed.get("/api/reading")).json()

    assert without["note_writer"] == "fixed"
    assert with_key["note_writer"] == "model"
    assert with_key["writer"] == "model", "the same writer words the front desk's replies"
