"""The front desk's API (spec 005, section 3.11; checks 64, 89, 90 and 95).

A sandbox is driven the way a visitor drives it: over HTTP. The visitor makes a
new family, writes as them, and then looks at the enquiry as the owner.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import text

from kinshift import handlers
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.llm import RuleBasedReader
from kinshift.worker import Worker

BASE = {"inline_worker": False, "debounce_seconds": 0.05}
INDIA = ZoneInfo("Asia/Kolkata")
ALL = "Papa ke liye kal se raat ka attendant chahiye, Sector 45"


def _client(db: Database, **settings) -> httpx.AsyncClient:
    app = create_app(db, Settings(**BASE, **settings))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def visitor(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    async with _client(db) as client:
        yield client


async def _start(client: httpx.AsyncClient) -> UUID:
    return UUID((await client.post("/api/sandbox")).json()["tenant_id"])


async def _run(db: Database, tenant_id: UUID) -> None:
    await asyncio.sleep(0.2)  # the pause for follow-up messages passes
    plain, staged, on_failure = handlers.build(RuleBasedReader())
    await Worker(db, plain, staged=staged, on_failure=on_failure,
                 only_tenant=tenant_id).run_until_idle()


async def _new_family(client: httpx.AsyncClient) -> dict:
    made = await client.post("/api/front-desk/visitors")
    assert made.status_code == 201, made.text
    return made.json()


async def _says(db: Database, client: httpx.AsyncClient, tenant_id: UUID, person_id: str,
                body: str) -> None:
    sent = await client.post(
        "/api/chat/messages",
        json={"person_id": person_id, "text": body, "client_message_id": str(uuid4())},
    )
    assert sent.status_code == 202, sent.text
    await _run(db, tenant_id)


async def _enquiries(client: httpx.AsyncClient, state: str = "open") -> list[dict]:
    listed = await client.get("/api/enquiries", params={"state": state})
    assert listed.status_code == 200, listed.text
    return listed.json()


# --- check 64 ------------------------------------------------------------------


async def test_check_64_a_visitor_makes_new_families_and_the_sixth_is_refused(
    visitor: httpx.AsyncClient,
) -> None:
    await _start(visitor)

    made = [await visitor.post("/api/front-desk/visitors") for _ in range(6)]

    assert [response.status_code for response in made] == [201] * 5 + [429]
    assert [response.json()["name"] for response in made[:5]] == [
        f"New family {n}" for n in range(1, 6)]
    assert "new families" in made[5].json()["detail"]
    listed = (await visitor.get("/api/people", params={"role": "enquirer"})).json()
    assert [person["id"] for person in listed] == [response.json()["id"] for response in made[:5]]
    assert {person["role"] for person in listed} == {"enquirer"}


async def test_check_64_two_made_at_the_same_moment_get_different_names(
    visitor: httpx.AsyncClient,
) -> None:
    await _start(visitor)

    made = await asyncio.gather(*(visitor.post("/api/front-desk/visitors") for _ in range(7)))

    assert sorted(response.status_code for response in made) == [201] * 5 + [429] * 2
    names = sorted(response.json()["name"] for response in made if response.status_code == 201)
    assert names == [f"New family {n}" for n in range(1, 6)]


async def test_check_64_a_new_family_belongs_to_one_sandbox(db: Database) -> None:
    async with _client(db) as one, _client(db) as other:
        await _start(one)
        await _start(other)
        family = await _new_family(one)

        assert (await other.get("/api/people", params={"role": "enquirer"})).json() == []
        refused = await other.post(
            "/api/chat/messages",
            json={"person_id": family["id"], "text": "Namaste", "client_message_id": str(uuid4())})
        assert refused.status_code == 404


async def test_check_64_making_a_family_needs_a_sandbox(visitor: httpx.AsyncClient) -> None:
    assert (await visitor.post("/api/front-desk/visitors")).status_code == 401


# --- check 89 ------------------------------------------------------------------


async def test_check_89_an_enquiry_is_listed_with_its_stage_details_price_and_actions(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    family = await _new_family(visitor)
    assert await _enquiries(visitor) == []

    await _says(db, visitor, tenant_id, family["id"], "Namaste, raat ke liye chahiye")
    [enquiry] = await _enquiries(visitor)

    assert enquiry["person"] == {"id": family["id"], "name": "New family 1"}
    assert (enquiry["stage"], enquiry["details"]) == ("collecting", {"hours": "night"})
    assert enquiry["missing"] == ["area", "start", "who"]
    assert enquiry["price"] == {"hours": "night", "amount": 1000,
                                "line": "Night, 12 hours: ₹1,000 a day"}
    assert (enquiry["callback_at"], enquiry["outcome"]) == (None, None)
    assert enquiry["actions"] == ["won", "lost"]
    assert enquiry["chat"] == {"person_id": family["id"], "name": "New family 1",
                               "held": False, "can_take_over": True, "can_write": False}


async def test_check_89_one_enquiry_in_full_from_the_first_message_to_a_booked_callback(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    family = await _new_family(visitor)
    today = datetime.fromisoformat((await visitor.get("/api/me")).json()["now"])

    await _says(db, visitor, tenant_id, family["id"], ALL)
    await _says(db, visitor, tenant_id, family["id"], "koi bhi chalega")
    [choosing] = await _enquiries(visitor)
    assert choosing["stage"] == "choosing" and len(choosing["offered"]) == 2
    for offered in choosing["offered"]:
        time = datetime.fromisoformat(offered).astimezone(INDIA)
        assert 9 <= time.hour < 19 and time.minute in (0, 30)
        assert time > today

    await _says(db, visitor, tenant_id, family["id"], "1")
    full = (await visitor.get(f"/api/enquiries/{choosing['id']}")).json()

    assert full["stage"] == "booked"
    # The same moment, whichever time zone each is written in.
    assert datetime.fromisoformat(full["callback_at"]) == datetime.fromisoformat(
        choosing["offered"][0])
    tomorrow = (today.astimezone(INDIA) + timedelta(days=1)).date()
    assert full["details"] == {"hours": "night", "area": "Sector 45", "start": str(tomorrow),
                               "who": "father", "preference": "any"}
    assert full["missing"] == [] and full["offered"] == []
    steps = [step["type"] for step in full["trail"] if step["type"].startswith("enquiry.")]
    assert steps == ["enquiry.opened", "enquiry.updated", "enquiry.quoted", "enquiry.updated",
                     "enquiry.times_offered", "enquiry.booked"]
    assert all(step["reason"] for step in full["trail"] if step["type"].startswith("enquiry."))
    said = [message["body"] for message in
            (await visitor.get("/api/chat/messages", params={"person_id": family["id"]})).json()]
    assert said[0] == ALL and "₹1,000" in said[1] and len(said) == 6


async def test_check_89_an_enquiry_that_is_not_there_is_a_404(visitor: httpx.AsyncClient) -> None:
    await _start(visitor)
    assert (await visitor.get(f"/api/enquiries/{uuid4()}")).status_code == 404


# --- check 90 ------------------------------------------------------------------


@pytest.mark.parametrize("outcome", ["won", "lost"])
async def test_check_90_the_owner_closes_an_enquiry_and_cannot_close_it_twice(
    db: Database, visitor: httpx.AsyncClient, outcome: str
) -> None:
    tenant_id = await _start(visitor)
    family = await _new_family(visitor)
    await _says(db, visitor, tenant_id, family["id"], "raat ke liye")
    [enquiry] = await _enquiries(visitor)

    closed = await visitor.post(f"/api/enquiries/{enquiry['id']}/{outcome}")

    assert closed.status_code == 200, closed.text
    assert (closed.json()["stage"], closed.json()["outcome"]) == ("closed", outcome)
    assert closed.json()["actions"] == []
    assert await _enquiries(visitor) == []
    [listed] = await _enquiries(visitor, "closed")
    assert (listed["id"], listed["outcome"]) == (enquiry["id"], outcome)

    for again in ("won", "lost"):
        refused = await visitor.post(f"/api/enquiries/{enquiry['id']}/{again}")
        assert refused.status_code == 409
        assert refused.json()["detail"] == "This enquiry is already closed."
    [unchanged] = await _enquiries(visitor, "closed")
    assert unchanged == listed
    async with db.transaction(tenant_id) as conn:
        count = (await conn.execute(text(
            "SELECT count(*) FROM events WHERE type = 'owner.closed_enquiry'"))).scalar_one()
    assert count == 1


async def test_check_90_closing_an_enquiry_leaves_its_chat_case_open(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    family = await _new_family(visitor)
    await _says(db, visitor, tenant_id, family["id"], "raat ke liye")
    await _says(db, visitor, tenant_id, family["id"], "Rate thoda kam kar dijiye")
    [enquiry] = await _enquiries(visitor)
    assert enquiry["stage"] == "handed_over"
    assert enquiry["handed_over_because"] == "Asked for a different price"

    assert (await visitor.post(f"/api/enquiries/{enquiry['id']}/lost")).status_code == 200

    [case] = (await visitor.get("/api/cases")).json()
    assert (case["kind"], case["status"], case["person"]["id"]) == ("chat", "open", family["id"])
    assert case["reason"] == "Asked for a different price"


async def test_check_90_closing_an_enquiry_counts_as_an_owner_action(db: Database) -> None:
    async with _client(db, sandbox_max_owner_actions=1) as owner:
        tenant_id = await _start(owner)
        first, second = await _new_family(owner), await _new_family(owner)
        for family in (first, second):
            await _says(db, owner, tenant_id, family["id"], "raat ke liye")
        newest, oldest = await _enquiries(owner)
        assert newest["person"]["id"] == second["id"], "the list is newest first"

        assert (await owner.post(f"/api/enquiries/{oldest['id']}/won")).status_code == 200
        assert (await owner.post(f"/api/enquiries/{newest['id']}/won")).status_code == 429


async def test_check_90_an_enquiry_that_is_not_there_cannot_be_closed(
    visitor: httpx.AsyncClient,
) -> None:
    await _start(visitor)
    assert (await visitor.post(f"/api/enquiries/{uuid4()}/won")).status_code == 404


async def test_the_owner_can_take_over_and_open_a_new_familys_chat(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    family = await _new_family(visitor)
    await _says(db, visitor, tenant_id, family["id"], "Namaste")

    assert (await visitor.post(f"/api/chats/{family['id']}/take-over")).status_code == 200
    chat = (await visitor.get(f"/api/chats/{family['id']}")).json()

    assert chat["person"]["role"] == "enquirer" and chat["held"] is True
    [enquiry] = await _enquiries(visitor)
    assert enquiry["chat"]["can_write"] is True


async def test_a_sandbox_is_given_the_demo_agencys_facts(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    async with db.transaction() as conn:
        settings = (await conn.execute(
            text("SELECT settings FROM tenants WHERE id = :t"), {"t": tenant_id})).scalar_one()

    assert settings["rate_card"] == {"day": 900, "night": 1000, "full": 1700}
    assert settings["office_hours"] == [9, 19] and len(settings["areas_served"]) == 8
    # The sandbox clock runs 60 times faster: three real minutes of notice.
    assert settings["callback_lead_seconds"] == 180 * 60
    facts = (await visitor.get("/api/front-desk/facts")).json()
    assert facts["rate_card"] == ["Day, 12 hours: ₹900 a day", "Night, 12 hours: ₹1,000 a day",
                                  "24 hours: ₹1,700 a day"]
    assert facts["office_hours"] == "9 am to 7 pm" and "Sector 45" in facts["areas"]


# --- check 95 ------------------------------------------------------------------


async def _pass(db: Database, tenant_id: UUID, minutes: int) -> None:
    """Let sandbox time pass, then let the worker do everything that fell due."""
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET clock_epoch_virtual = clock_epoch_virtual "
                 "+ make_interval(mins => :m) WHERE id = :t"),
            {"m": minutes, "t": tenant_id},
        )
    await _run(db, tenant_id)


async def test_check_95_the_demo_family_writes_in_and_ends_with_a_callback_booked(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)

    pressed = await visitor.post("/api/demo/enquiry")
    assert pressed.status_code == 202, pressed.text
    family = pressed.json()
    assert family["name"] == "New family 1"

    enquiry: dict = {}
    for _ in range(30):
        await _pass(db, tenant_id, 2)
        enquiry = next(iter(await _enquiries(visitor)), {})
        if enquiry.get("stage") == "booked":
            break
    assert enquiry.get("stage") == "booked", enquiry
    assert enquiry["person"]["id"] == family["person_id"]
    assert enquiry["missing"] == [] and enquiry["price"] is not None

    # The simulator changed nothing except by sending messages: everything the
    # enquiry holds is something the family said, in a message, in this chat.
    async with db.transaction(tenant_id) as conn:
        said = (await conn.execute(
            text("SELECT m.sim, m.status, c.channel FROM messages m "
                 "JOIN conversations c ON c.id = m.conversation_id "
                 "WHERE c.person_id = :p AND m.direction = 'in' ORDER BY m.id"),
            {"p": family["person_id"]})).all()
        steps = (await conn.execute(
            text("SELECT type FROM events WHERE subject_type = 'enquiry' ORDER BY id"))).all()
    assert len(said) == 7, "hello, four details, the preference, and the time picked"
    assert {(message.status, message.channel) for message in said} == {("processed", "sim")}
    told: dict = {}
    for message in said:
        told |= message.sim["details"]
        if message.sim["area"]:
            told["area"] = message.sim["area"]
    assert enquiry["details"] == told and set(told) == {
        "hours", "area", "start", "who", "preference"}
    assert [step.type for step in steps].count("enquiry.booked") == 1
    chat = (await visitor.get("/api/chat/messages",
                              params={"person_id": family["person_id"]})).json()
    assert [message["direction"] for message in chat] == ["in", "out"] * 7


async def test_check_95_the_demo_can_be_pressed_three_times(visitor: httpx.AsyncClient) -> None:
    await _start(visitor)

    pressed = [await visitor.post("/api/demo/enquiry") for _ in range(4)]

    assert [response.status_code for response in pressed] == [202, 202, 202, 429]
    assert "demo" in pressed[3].json()["detail"]
    assert len({response.json()["person_id"] for response in pressed[:3]}) == 3
    # They do not use up the families a visitor may make for themselves.
    assert (await visitor.post("/api/front-desk/visitors")).status_code == 201


async def test_check_95_a_visitor_who_writes_as_the_demo_family_is_left_to_it(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    family = (await visitor.post("/api/demo/enquiry")).json()
    await _pass(db, tenant_id, 1)                    # the family says hello
    await _says(db, visitor, tenant_id, family["person_id"], "Raat ke liye chahiye")

    for _ in range(6):
        await _pass(db, tenant_id, 3)

    chat = (await visitor.get("/api/chat/messages",
                              params={"person_id": family["person_id"]})).json()
    theirs = [message["body"] for message in chat if message["direction"] == "in"]
    assert len(theirs) == 2 and theirs[1] == "Raat ke liye chahiye", theirs
