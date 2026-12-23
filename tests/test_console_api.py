"""The console's API (spec 004, sections 3.9 and 3.10; checks 49, 50, 58, 59).

The pages decide nothing, so everything the console shows is asked for here:
the cases, what may be done to each one now, and the sentence when an action is
refused. A sandbox is driven the way a visitor drives it: over HTTP, with the
simulated caregivers answering.
"""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from kinshift import handlers
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.llm import RuleBasedReader
from kinshift.worker import Worker

SETTINGS = Settings(inline_worker=False, debounce_seconds=0.05)


def _client(db: Database, settings: Settings = SETTINGS) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app(db, settings))
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
async def owner(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    """A visitor with a sandbox. In a sandbox the visitor is the owner."""
    async with _client(db) as client:
        yield client


async def _start(client: httpx.AsyncClient) -> UUID:
    return UUID((await client.post("/api/sandbox")).json()["tenant_id"])


async def _pass(db: Database, tenant_id: UUID, minutes: int) -> None:
    """Let sandbox time pass, then let the worker do everything that fell due."""
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET clock_epoch_virtual = clock_epoch_virtual "
                 "+ make_interval(mins => :m) WHERE id = :t"),
            {"m": minutes, "t": tenant_id},
        )
    plain, staged, on_failure = handlers.build(RuleBasedReader())
    await Worker(db, plain, staged=staged, on_failure=on_failure,
                 only_tenant=tenant_id).run_until_idle()


async def _cases(client: httpx.AsyncClient, state: str = "open") -> list[dict]:
    response = await client.get("/api/cases", params={"state": state})
    assert response.status_code == 200, response.text
    return response.json()


async def _both_cases(db: Database, client: httpx.AsyncClient, tenant_id: UUID,
                      shift_id: str) -> tuple[dict, dict]:
    """Wait until a hard shift has reached the owner twice over: its "yes, but"
    case and its uncovered-shift case."""
    for _ in range(20):
        await _pass(db, tenant_id, 4)
        about = [c for c in await _cases(client) if c["shift"] and c["shift"]["id"] == shift_id]
        kinds = {c["kind"]: c for c in about}
        if {"condition", "uncovered_shift"} <= set(kinds):
            return kinds["condition"], kinds["uncovered_shift"]
    raise AssertionError(f"the hard case never reached the owner: {await _cases(client)}")


async def _hard_case(db: Database, client: httpx.AsyncClient) -> tuple[UUID, dict, dict]:
    """Start a sandbox, press the hard-case button and wait for both its cases.
    Returns the tenant, the "yes, but" case and the uncovered-shift case."""
    tenant_id = await _start(client)
    pressed = await client.post("/api/demo/hard-case")
    assert pressed.status_code == 202, pressed.text
    return tenant_id, *await _both_cases(db, client, tenant_id, pressed.json()["shift_id"])


async def _caregiver(client: httpx.AsyncClient, index: int = 0) -> dict:
    return (await client.get("/api/people", params={"role": "caregiver"})).json()[index]


async def _timeline(client: httpx.AsyncClient) -> list[dict]:
    seen: list[dict] = []
    while batch := (await client.get("/api/timeline",
                                     params={"after": seen[-1]["id"] if seen else 0})).json():
        seen += batch
    return seen


async def test_the_console_needs_a_sandbox(db: Database) -> None:
    async with _client(db) as stranger:
        assert (await stranger.get("/api/cases")).status_code == 401
        assert (await stranger.post(f"/api/cases/{uuid4()}/done")).status_code == 401
        assert (await stranger.post(f"/api/chats/{uuid4()}/take-over")).status_code == 401


async def test_a_new_sandbox_has_nothing_waiting(owner: httpx.AsyncClient) -> None:
    await _start(owner)

    assert await _cases(owner) == []
    assert await _cases(owner, "closed") == []


async def test_check_58_the_hard_case_button_brings_a_condition_and_then_an_uncovered_shift(
    db: Database, owner: httpx.AsyncClient
) -> None:
    tenant_id = await _start(owner)
    shift_id = (await owner.post("/api/demo/hard-case")).json()["shift_id"]

    # The cancellation is read, the first wave goes out, the first answers come in.
    waiting: list[dict] = []
    for _ in range(6):
        await _pass(db, tenant_id, 2)
        if waiting := await _cases(owner):
            break
    assert [c["kind"] for c in waiting] == ["condition"], "the search is still running"
    condition = waiting[0]
    assert condition["shift"]["id"] == shift_id and condition["shift"]["status"] == "searching"
    assert "9" in " ".join(condition["words"]), "the case quotes the caregiver's own words"

    # The simulator only sent messages: the words in the case are a message
    # that came in through the gateway and was read like any other.
    chat = (await owner.get("/api/chat/messages",
                            params={"person_id": condition["person"]["id"]})).json()
    said = [m["body"] for m in chat if m["direction"] == "in"]
    assert said[-len(condition["words"]):] == condition["words"]

    _, uncovered = await _both_cases(db, owner, tenant_id, shift_id)
    assert uncovered["shift"]["id"] == shift_id and uncovered["shift"]["status"] == "escalated"
    assert uncovered["reason"]
    kinds = [c["kind"] for c in await _cases(owner) if c["shift"]["id"] == shift_id]
    assert kinds == ["uncovered_shift", "condition"], "newest first; the yes-but stays open"

    # Rule 10: nothing in the sandbox was changed by the simulator itself. Every
    # offer that closed was closed by a reply that was read, a timer, or the search.
    types = {event["type"] for event in await _timeline(owner)}
    assert not [t for t in types if t.startswith("sim.")]


async def test_check_59_each_case_lists_only_the_actions_allowed_now(
    db: Database, owner: httpx.AsyncClient
) -> None:
    tenant_id, condition, uncovered = await _hard_case(db, owner)

    assert uncovered["actions"] == ["assign", "search-again", "close-unfilled"]
    assert condition["actions"] == ["accept", "turn-down"]
    assert condition["chat"]["can_take_over"] and not condition["chat"]["can_write"]

    # A chat case: take over, then write or finish.
    person = condition["person"]["id"]
    taken = await owner.post(f"/api/chats/{person}/take-over")
    assert taken.status_code == 200, taken.text
    chat_case = next(c for c in await _cases(owner) if c["kind"] == "chat")
    assert chat_case["id"] == taken.json()["case_id"]
    assert chat_case["actions"] == ["write", "done"] and chat_case["chat"]["held"]
    assert (await owner.post(f"/api/cases/{chat_case['id']}/done")).status_code == 200
    closed = next(c for c in await _cases(owner, "closed") if c["id"] == chat_case["id"])
    assert closed["actions"] == [] and closed["outcome"]

    # Two days later the shift is over: nobody can be put on it any more.
    await _pass(db, tenant_id, 2 * 24 * 60)
    later = {c["id"]: c for c in await _cases(owner)}
    assert later[uncovered["id"]]["actions"] == ["close-unfilled"]
    assert later[condition["id"]]["actions"] == ["turn-down"]


async def test_a_case_shows_its_trail_who_was_asked_and_who_can_be_assigned(
    db: Database, owner: httpx.AsyncClient
) -> None:
    _, condition, uncovered = await _hard_case(db, owner)

    case = (await owner.get(f"/api/cases/{uncovered['id']}")).json()

    trail = [event["type"] for event in case["trail"]]
    for step in ("shift.cancelled", "shift.search_started", "offer.sent", "shift.escalated",
                 "case.opened"):
        assert step in trail, f"{step} is part of this shift's story"
    assert all(event["reason"] for event in case["trail"] if event["type"].startswith("shift."))

    said = {row["name"]: row["said"] for row in case["asked"]}
    assert said[condition["person"]["name"]] == "Said yes, with a condition"
    assert "Said no" in said.values()

    people = case["caregivers"]
    assert len(people) == len((await owner.get("/api/people")).json()), "every caregiver"
    assert all(row["line"] for row in people), "each has one line saying why"
    assert [row["can_assign"] for row in people] == sorted(
        (row["can_assign"] for row in people), reverse=True), "those who can come first"
    refused = next(row for row in people if row["name"] in said and said[row["name"]] == "Said no")
    assert refused["can_assign"] and "said no" in refused["line"], "the owner's call, not a stop"
    # Where each one stands comes as its own words, so the screen can put a
    # heading over each group and the line under a name stays short.
    assert refused["standing"] == "The agent would not ask them"
    assert refused["line"] == "They said no"
    standings = [row["standing"] for row in people]
    known = ["The agent would ask them", "The agent would not ask them", "Cannot be assigned"]
    assert standings == sorted(standings, key=known.index), "one group after another"

    # A "yes, but" case has no list to choose from: it is about one person.
    about_one = (await owner.get(f"/api/cases/{condition['id']}")).json()
    assert about_one["caregivers"] == [] and about_one["trail"]


async def test_seen_in_the_console_each_step_of_a_trail_says_who_it_is_about(
    db: Database, owner: httpx.AsyncClient
) -> None:
    """Eight rows reading "Caregiver said no" told the owner nothing. A step
    about a person carries that person's name, and a message whose it was to."""
    _, condition, uncovered = await _hard_case(db, owner)

    case = (await owner.get(f"/api/cases/{uncovered['id']}")).json()

    asked = {row["name"] for row in case["asked"]}
    for kind in ("offer.sent", "offer.declined", "offer.conditional"):
        steps = [step for step in case["trail"] if step["type"] == kind]
        assert steps and all(step["who"] in asked for step in steps), kind
    [said_yes_but] = [s for s in case["trail"] if s["type"] == "offer.conditional"]
    assert said_yes_but["who"] == condition["person"]["name"]
    assert all(s["who"] for s in case["trail"] if s["type"] == "message.queued"), "whose chat"
    [started] = [s for s in case["trail"] if s["type"] == "shift.search_started"]
    assert started["who"] is None, "a step about the shift alone names nobody"

    # A chat's case is one person's story, so its steps do not repeat the name.
    person = condition["person"]["id"]
    assert (await owner.post(f"/api/chats/{person}/take-over")).status_code == 200
    [chat_case] = [c for c in await _cases(owner) if c["kind"] == "chat"]
    story = (await owner.get(f"/api/cases/{chat_case['id']}")).json()["trail"]
    assert story and all(step["who"] is None for step in story)


async def test_the_owner_assigns_from_the_console_and_the_cases_settle(
    db: Database, owner: httpx.AsyncClient
) -> None:
    tenant_id, condition, uncovered = await _hard_case(db, owner)
    detail = (await owner.get(f"/api/cases/{uncovered['id']}")).json()
    chosen = next(row for row in detail["caregivers"]
                  if row["can_assign"] and row["id"] != condition["person"]["id"])

    done = await owner.post(f"/api/cases/{uncovered['id']}/assign",
                            json={"caregiver_id": chosen["id"]})

    assert done.status_code == 200, done.text
    assert done.json()["status"] == "closed" and chosen["name"] in done.json()["outcome"]
    shift = next(s for s in (await owner.get("/api/shifts")).json()
                 if s["id"] == uncovered["shift"]["id"])
    assert shift["status"] == "confirmed" and shift["caregiver"] == chosen["name"]
    assert [c for c in await _cases(owner) if c["shift"]
            and c["shift"]["id"] == uncovered["shift"]["id"]] == []
    settled = {c["id"]: c["outcome"] for c in await _cases(owner, "closed")}
    assert chosen["name"] in settled[uncovered["id"]]
    assert "Someone else" in settled[condition["id"]]

    await _pass(db, tenant_id, 1)
    told = (await owner.get("/api/chat/messages", params={"person_id": chosen["id"]})).json()
    assert any(phrase in told[-1]["body"] for phrase in (
        "coordinator ne aapko", "coordinator has booked", "कोऑर्डिनेटर ने आपको"))


async def test_check_49_an_action_from_an_out_of_date_screen_is_refused_and_changes_nothing(
    db: Database, owner: httpx.AsyncClient
) -> None:
    _, condition, uncovered = await _hard_case(db, owner)
    assert (await owner.post(f"/api/cases/{uncovered['id']}/close-unfilled")).status_code == 200
    before = await _timeline(owner)

    # The screen still shows the old buttons. Each one is refused with a sentence.
    again = await owner.post(f"/api/cases/{uncovered['id']}/search-again")
    assert again.status_code == 409 and "already closed" in again.json()["detail"]
    # Closing the shift as unfilled closed the yes-but too.
    late = await owner.post(f"/api/cases/{condition['id']}/accept")
    assert late.status_code == 409 and "already closed" in late.json()["detail"]
    # Not that kind of case, no such case, not a case at all.
    wrong = await owner.post(f"/api/cases/{condition['id']}/search-again")
    assert wrong.status_code == 409 and wrong.json()["detail"]
    assert (await owner.post(f"/api/cases/{uuid4()}/done")).status_code == 404
    assert (await owner.get(f"/api/cases/{uuid4()}")).status_code == 404
    assert (await owner.post("/api/cases/not-a-case/done")).status_code == 422
    assert (await owner.post(f"/api/cases/{uncovered['id']}/assign",
                             json={})).status_code == 422

    assert await _timeline(owner) == before, "a refused action leaves no trace and no change"


async def test_one_visitor_cannot_see_or_act_on_anothers_cases(
    db: Database, owner: httpx.AsyncClient
) -> None:
    _, condition, _ = await _hard_case(db, owner)

    async with _client(db) as stranger:
        await _start(stranger)
        assert await _cases(stranger) == []
        assert (await stranger.get(f"/api/cases/{condition['id']}")).status_code == 404
        assert (await stranger.post(f"/api/cases/{condition['id']}/accept")).status_code == 404
        person = condition["person"]["id"]
        assert (await stranger.post(f"/api/chats/{person}/take-over")).status_code == 404
        assert (await stranger.get(f"/api/chats/{person}")).status_code == 404

    assert [c["id"] for c in await _cases(owner) if c["id"] == condition["id"]]
    assert not (await owner.get(f"/api/chats/{condition['person']['id']}")).json()["held"]


async def test_the_owner_takes_a_chat_over_writes_once_and_hands_it_back(
    db: Database, owner: httpx.AsyncClient
) -> None:
    tenant_id = await _start(owner)
    person = await _caregiver(owner)
    chat = f"/api/chats/{person['id']}"
    words = {"text": "Namaste, kal ke baare mein baat karni thi.", "client_message_id": "console-1"}

    early = await owner.post(f"{chat}/messages", json=words)
    assert early.status_code == 409 and "Take over" in early.json()["detail"]
    assert (await owner.get(chat)).json() == {
        "person": {"id": person["id"], "name": person["name"], "role": "caregiver"},
        "held": False, "can_take_over": True, "can_write": False, "case_id": None,
    }

    case_id = (await owner.post(f"{chat}/take-over")).json()["case_id"]
    assert (await owner.post(f"{chat}/take-over")).json()["case_id"] == case_id, "twice is once"
    state = (await owner.get(chat)).json()
    assert state["held"] and state["can_write"] and not state["can_take_over"]
    assert state["case_id"] == case_id

    first = await owner.post(f"{chat}/messages", json=words)
    retry = await owner.post(f"{chat}/messages", json=words)
    assert first.status_code == 202 and first.json()["duplicate"] is False
    assert retry.status_code == 202 and retry.json()["duplicate"] is True
    assert (await owner.post(f"{chat}/messages", json={**words, "text": "   ",
                                                       "client_message_id": "console-2"})
            ).status_code == 409
    assert (await owner.post(f"{chat}/messages", json={**words, "text": "x" * 1001})
            ).status_code == 422
    await _pass(db, tenant_id, 1)

    sent = [m for m in (await owner.get("/api/chat/messages",
                                        params={"person_id": person["id"]})).json()
            if m["direction"] == "out"]
    assert [(m["body"], m["status"], m["by_owner"]) for m in sent] == [
        (words["text"], "sent", True)], "delivered once, and marked as the owner's"

    assert (await owner.post(f"/api/cases/{case_id}/done")).status_code == 200
    assert not (await owner.get(chat)).json()["held"]
    types = [event["type"] for event in await _timeline(owner)]
    for step in ("owner.took_over", "owner.wrote", "owner.handed_back"):
        assert types.count(step) == 1, f"{step} is on the timeline once"


async def test_check_50_a_sandbox_limits_the_owners_actions_and_messages(db: Database) -> None:
    tight = Settings(inline_worker=False, debounce_seconds=0.05,
                     sandbox_max_owner_actions=3, sandbox_max_owner_messages=2)
    async with _client(db, tight) as owner:
        await _start(owner)
        person = await _caregiver(owner)
        chat = f"/api/chats/{person['id']}"

        case_id = (await owner.post(f"{chat}/take-over")).json()["case_id"]       # action 1
        for n in (1, 2):
            sent = await owner.post(f"{chat}/messages", json={
                "text": f"Message {n}", "client_message_id": f"console-limit-{n}"})
            assert sent.status_code == 202
        third = await owner.post(f"{chat}/messages", json={
            "text": "Message 3", "client_message_id": "console-limit-3"})
        assert third.status_code == 429 and "message" in third.json()["detail"]

        assert (await owner.post(f"/api/cases/{case_id}/done")).status_code == 200  # action 2
        assert (await owner.post(f"{chat}/take-over")).status_code == 200           # action 3
        fourth = await owner.post(f"{chat}/take-over")
        assert fourth.status_code == 429 and fourth.json()["detail"]
        other = await _caregiver(owner, 1)
        assert (await owner.post(f"/api/chats/{other['id']}/take-over")).status_code == 429
        assert not (await owner.get(f"/api/chats/{other['id']}")).json()["held"]


async def test_the_hard_case_button_says_so_when_no_shift_is_left(
    db: Database, owner: httpx.AsyncClient
) -> None:
    tenant_id = await _start(owner)
    async with db.transaction(tenant_id) as conn:
        await conn.execute(text("UPDATE shifts SET status = 'completed'"))

    refused = await owner.post("/api/demo/hard-case")

    assert refused.status_code == 409 and refused.json()["detail"]

