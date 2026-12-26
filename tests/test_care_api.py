"""Spec 010, section 3.12: what the API gives for reports and care cases, the
sandbox's demo, and its limits. Checks 238, 247, 263, 265 and 266.

No screen is built for this: these endpoints give one everything it needs, so
it would format nothing and decide nothing.
"""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from kinshift import handlers, shift_monitor, sim_reports, tenants
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.llm import RuleBasedReader, ScriptedReader
from kinshift.worker import Worker

BASE = {"inline_worker": False, "debounce_seconds": 0.05}
# In whichever language the sandbox's caregiver writes.
PLANTED = set(sim_reports.PLANTED["problem"].values())


def _client(db: Database, **settings) -> httpx.AsyncClient:
    app = create_app(db, Settings(_env_file=None, **BASE, **settings))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def owner(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    """A visitor with a sandbox. In a sandbox the visitor is the owner."""
    async with _client(db) as client:
        yield client


async def _start(client: httpx.AsyncClient) -> UUID:
    return UUID((await client.post("/api/sandbox")).json()["tenant_id"])


async def _pass(db: Database, tenant_id: UUID, minutes: float, reader=None) -> None:
    """Let sandbox time pass, then let the worker do everything that fell due."""
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET clock_epoch_virtual = clock_epoch_virtual "
                 "+ make_interval(secs => :s) WHERE id = :t"),
            {"s": minutes * 60, "t": tenant_id},
        )
    plain, staged, on_failure = handlers.build(reader or RuleBasedReader())
    await Worker(db, plain, staged=staged, on_failure=on_failure,
                 only_tenant=tenant_id).run_until_idle()


async def _care_cases(client: httpx.AsyncClient, state: str = "open") -> list[dict]:
    response = await client.get("/api/cases", params={"state": state})
    assert response.status_code == 200, response.text
    return [case for case in response.json() if case["kind"] == "care"]


async def _demo(db: Database, client: httpx.AsyncClient) -> tuple[UUID, dict, dict]:
    """A sandbox, the demo's visit, and the care case it ends in."""
    tenant_id = await _start(client)
    pressed = await client.post("/api/demo/care-problem")
    assert pressed.status_code == 202, pressed.text
    for _ in range(12):
        await _pass(db, tenant_id, 2)
        found = [case for case in await _care_cases(client)
                 if case["shift"]["id"] == pressed.json()["shift_id"]]
        if found:
            return tenant_id, pressed.json(), found[0]
    raise AssertionError("the demo's care case never reached the console")


async def _say(client: httpx.AsyncClient, person_id: str, body: str) -> httpx.Response:
    return await client.post("/api/chat/messages", json={
        "person_id": person_id, "text": body, "client_message_id": str(uuid4())})


# --- the sandbox -------------------------------------------------------------------


async def test_check_247_a_sandbox_has_reports_on_and_the_wait_is_three_real_minutes(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id = await _start(owner)

    async with db.transaction() as conn:
        settings = await tenants.settings(conn, tenant_id)

    assert settings["care_reports"] is True
    assert len(settings["care_questions"]) == 3
    # An hour on a clock sixty times as fast is one real minute: too short for
    # an owner to read a case. Three real minutes, in the sandbox's own seconds.
    assert settings["care_family_line_seconds"] == 180 * 60


async def test_the_care_demo_needs_a_sandbox(db: Database) -> None:
    async with _client(db) as stranger:
        assert (await stranger.post("/api/demo/care-problem")).status_code == 401
        assert (await stranger.get("/api/reports")).status_code == 401
        assert (await stranger.post(f"/api/cases/{uuid4()}/nothing-wrong")).status_code == 401


async def test_check_265_the_demo_call_puts_a_care_case_in_the_consoles_list(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, pressed, case = await _demo(db, owner)

    assert case["kind"] == "care" and case["status"] == "open"
    assert case["shift"]["caregiver"] == pressed["caregiver"]
    assert case["person"]["name"] == pressed["caregiver"] and case["person"]["role"] == "caregiver"
    assert set(case["words"]) <= PLANTED and len(case["words"]) == 1, "their own words, whole"
    assert case["reason"] == "Problem wording in a report after a visit"
    assert case["actions"] == ["spoke-to-family", "nothing-wrong"]
    (note,) = case["notes"]
    assert note["messages"] == case["words"] and note["who"] == pressed["caregiver"]
    assert note["role"] == "caregiver"
    line = case["family_line"]
    assert line["due_at"] is not None and line["told_at"] is None
    steps = [step["type"] for step in (await owner.get("/api/timeline")).json()]
    assert "demo.care_problem" in steps


async def test_check_263_a_report_and_the_list_of_reports(
        db: Database, owner: httpx.AsyncClient) -> None:
    _, pressed, case = await _demo(db, owner)

    listed = (await owner.get("/api/reports")).json()
    (report,) = [r for r in listed if r["shift"]["id"] == pressed["shift_id"]]
    one = (await owner.get(f"/api/reports/{report['id']}")).json()

    assert report["state"] == "problem" and report["case_id"] == case["id"]
    assert report["caregiver"]["name"] == pressed["caregiver"]
    assert report["shift"]["client"] == case["shift"]["client"]
    assert {k: one[k] for k in report} == report, "the list shows the same as the one"
    first, second, third = one["questions"]
    assert (first["key"], first["answer"], first["asked"]) == ("usual", "written", 1)
    assert first["said"] == case["words"]
    assert "Haan ya Na" in first["question"] or "Yes or No" in first["question"] \
        or "हाँ या ना" in first["question"], "the question as its caregiver was asked it"
    assert (second["key"], second["answer"], second["asked"]) == ("tasks", None, 0)
    assert (third["key"], third["answer"], third["asked"]) == ("more", None, 0)
    assert one["case"]["id"] == case["id"] and one["case"]["status"] == "open"
    assert [step["type"] for step in one["trail"]][:2] == ["report.opened", "report.asked"]
    assert (await owner.get(f"/api/reports/{uuid4()}")).status_code == 404


async def _a_visit_under_way(db: Database, tenant_id: UUID) -> str:
    """One short visit that is under way and ends in ten sandbox minutes,
    with a free caregiver checked in: the demo's visit without the demo.

    The test puts it there itself. Which of the sandbox's own visits are
    under way depends on the real time of day, and from midnight to eight in
    the morning none is (found 26 Dec 2026, five minutes after midnight: this
    test had waited a sandbox day for one of them to end)."""
    async with db.transaction(tenant_id) as conn:
        shift = (await conn.execute(text(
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
                 LATERAL (SELECT c.id FROM clients c ORDER BY c.name LIMIT 1) c,
                 LATERAL (
                    SELECT p.id FROM people p
                    WHERE p.role = 'caregiver' AND NOT EXISTS (
                        SELECT 1 FROM shifts s WHERE s.caregiver_id = p.id
                          AND s.starts_at < slot.ends_at + :rest * interval '1 hour'
                          AND s.ends_at > slot.starts_at - :rest * interval '1 hour')
                    ORDER BY p.phone LIMIT 1) p
            RETURNING id
            """), {"t": tenant_id, "rest": shift_monitor.REST_HOURS})).scalar_one()
        # Only the end-of-shift timer applies to a visit already under way.
        await shift_monitor.schedule_shift_timers(conn, tenant_id, shift)
    return str(shift)


async def test_check_263_a_finished_report_says_what_was_answered(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id = await _start(owner)
    visit = await _a_visit_under_way(db, tenant_id)
    # The visit ends by its own timer, its report opens, and a sandbox's
    # caregiver answers the whole report in one message. Only this visit's
    # report is looked at: near eight, the sandbox's own visits end as well.
    for _ in range(12):
        await _pass(db, tenant_id, 2)
        finished = [r for r in (await owner.get("/api/reports")).json()
                    if r["shift"]["id"] == visit and r["state"] == "finished"]
        if finished:
            break
    else:
        raise AssertionError("the visit's report was never finished")

    assert [r["answered"] for r in finished] == [3]
    one = (await owner.get(f"/api/reports/{finished[0]['id']}")).json()

    assert [(q["key"], q["answer"], q["asked"]) for q in one["questions"]] == [
        ("usual", "yes", 1), ("tasks", "yes", 0), ("more", "no", 0)]
    assert one["case"] is None and one["case_id"] is None


async def test_check_238_the_two_actions_close_the_case_and_are_refused_in_a_sentence(
        db: Database, owner: httpx.AsyncClient) -> None:
    _, _, case = await _demo(db, owner)

    done = await owner.post(f"/api/cases/{case['id']}/spoke-to-family")

    assert done.status_code == 200, done.text
    closed = done.json()
    assert (closed["status"], closed["outcome"]) == (
        "closed", "The owner has spoken to the family")
    assert closed["actions"] == []
    again = await owner.post(f"/api/cases/{case['id']}/nothing-wrong")
    assert again.status_code == 409 and "already closed" in again.json()["detail"]
    assert (await owner.post(f"/api/cases/{uuid4()}/nothing-wrong")).status_code == 404
    assert await _care_cases(owner) == []
    assert [c["id"] for c in await _care_cases(owner, "closed")] == [case["id"]]


async def test_check_238_a_care_action_counts_against_the_sandboxs_owner_actions(
        db: Database) -> None:
    async with _client(db, sandbox_max_owner_actions=1) as owner:
        _, _, case = await _demo(db, owner)

        first = await owner.post(f"/api/cases/{case['id']}/nothing-wrong")
        second = await owner.post(f"/api/cases/{case['id']}/spoke-to-family")

        assert first.status_code == 200
        assert second.status_code == 429 and "limit of owner actions" in second.json()["detail"]


async def test_check_241_closed_in_time_the_family_is_not_told_and_the_case_says_so(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, _, case = await _demo(db, owner)
    await owner.post(f"/api/cases/{case['id']}/nothing-wrong")

    await _pass(db, tenant_id, 4 * 60)

    full = (await owner.get(f"/api/cases/{case['id']}")).json()
    assert full["family_line"]["told_at"] is None
    assert "care.family_not_told" in [step["type"] for step in full["trail"]]
    assert "care.family_told" not in [step["type"] for step in full["trail"]]


async def test_check_240_left_open_the_family_gets_the_line_and_the_case_says_when(
        db: Database, owner: httpx.AsyncClient) -> None:
    tenant_id, _, case = await _demo(db, owner)

    await _pass(db, tenant_id, 3 * 60 + 5)

    full = (await owner.get(f"/api/cases/{case['id']}")).json()
    quiet = "care.line_moved" in [step["type"] for step in full["trail"]]
    if quiet:   # a sandbox is seeded from the real time of day: it may be night there
        await _pass(db, tenant_id, 9 * 60)
        full = (await owner.get(f"/api/cases/{case['id']}")).json()
    assert full["family_line"]["told_at"] is not None
    assert "care.family_told" in [step["type"] for step in full["trail"]]


# --- the limits on a stranger --------------------------------------------------------


async def test_check_265_simulated_messages_do_not_use_up_the_visitors_messages(
        db: Database) -> None:
    async with _client(db, sandbox_max_inbound_messages=2) as visitor:
        tenant_id, _, _ = await _demo(db, visitor)
        for _ in range(12):
            # A sandbox is seeded from the real time of day: wait for the next
            # round of reminders or reports, whenever that is.
            async with db.transaction(tenant_id) as conn:
                simulated = (await conn.execute(text(
                    "SELECT count(*) FROM messages WHERE direction = 'in' AND sim IS NOT NULL"
                ))).scalar_one()
            if simulated > 2:
                break
            await _pass(db, tenant_id, 120)
        assert simulated > 2, "the simulated people have written more than the limit"
        family = (await visitor.get("/api/people", params={"role": "family"})).json()[0]["id"]

        sent = [(await _say(visitor, family, f"Namaste {n}")).status_code for n in range(3)]

        assert sent == [202, 202, 429], "the limit counts what the visitor typed"


async def test_check_265_a_sandbox_gets_three_demo_reports_and_a_fourth_is_refused(
        db: Database) -> None:
    """A stranger gets a limit: each demo report adds a visit, a report, a
    case and a line to a family. (Found by a deliberate break, 26 Dec 2026:
    the limit was written and never tested.)"""
    async with _client(db) as visitor:
        await _start(visitor)

        pressed = [await visitor.post("/api/demo/care-problem") for _ in range(4)]

        assert [one.status_code for one in pressed] == [202, 202, 202, 429]
        assert "3 demo reports" in pressed[3].json()["detail"]
        assert len({one.json()["shift_id"] for one in pressed[:3]}) == 3
        assert len({one.json()["caregiver_id"] for one in pressed[:3]}) == 3


# --- who reads --------------------------------------------------------------------------


async def test_check_263_reading_says_keywords_read_reports_and_families(db: Database) -> None:
    async with _client(db) as plain:
        without = (await plain.get("/api/reading")).json()
    async with _client(db, llm_api_key="not-a-real-key", llm_model="a-model") as keyed:
        with_key = (await keyed.get("/api/reading")).json()

    for reading in (without, with_key):
        assert reading["report_reader"] == "keywords"
        assert reading["care_family_reader"] == "keywords"
    assert with_key["reader"] == "model" and without["reader"] == "keywords"


async def test_check_266_nothing_in_a_report_or_a_familys_message_asks_a_model(
        db: Database) -> None:
    """With a key set, a typed report answer and a typed family question are
    still read by code. The reader here stands in for a model and would be
    counted if it were asked; `conftest` fails the test if a provider is."""
    reader = ScriptedReader(lambda messages, items: "unclear")
    async with _client(db, llm_api_key="not-a-real-key", llm_model="a-model") as visitor:
        tenant_id = await _start(visitor)
        pressed = (await visitor.post("/api/demo/care-problem")).json()
        # The visitor plays the demo's caregiver, so nobody is simulated here.
        assert (await _say(visitor, pressed["caregiver_id"], "Namaste")).status_code == 202
        await _pass(db, tenant_id, 0.1, reader)
        asked_before = len(reader.calls)
        await _pass(db, tenant_id, 12, reader)

        assert (await _say(visitor, pressed["caregiver_id"], "Nahi")).status_code == 202
        family = (await visitor.get("/api/people", params={"role": "family"})).json()[0]["id"]
        assert (await _say(visitor, family, "Kaun aa rahi hai?")).status_code == 202
        await _pass(db, tenant_id, 0.1, reader)
        await _pass(db, tenant_id, 0.1, reader)

        (case,) = [c for c in await _care_cases(visitor)
                   if c["shift"]["id"] == pressed["shift_id"]]
        assert case["words"] == ["Nahi"]
        assert len(reader.calls) == asked_before, "no reader was asked about either"
        async with db.transaction(tenant_id) as conn:
            calls = (await conn.execute(text("SELECT count(*) FROM model_calls"))).scalar_one()
            answered = (await conn.execute(text(
                "SELECT count(*) FROM events WHERE type IN "
                "('care.answered_family', 'owner.notified')"))).scalar_one()
        assert calls == 0 and answered >= 1
