"""What the API needs before it can face the public (spec 003, checks 16 to 21,
29 and 30)."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from kinshift import handlers
from kinshift.api import app as api
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.llm import RuleBasedReader
from kinshift.worker import Worker

BASE = {"inline_worker": False, "debounce_seconds": 0.05}


def _client(db: Database, **settings) -> httpx.AsyncClient:
    app = create_app(db, Settings(**BASE, **settings))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def visitor(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    async with _client(db) as client:
        yield client


async def _run(db: Database, tenant_id: UUID) -> None:
    await asyncio.sleep(0.2)  # the pause for follow-up messages passes
    plain, staged, on_failure = handlers.build(RuleBasedReader())
    await Worker(db, plain, staged=staged, on_failure=on_failure,
                 only_tenant=tenant_id).run_until_idle()


async def _advance(db: Database, tenant_id: UUID, minutes: int) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET clock_epoch_virtual = clock_epoch_virtual "
                 "+ make_interval(mins => :m) WHERE id = :t"), {"m": minutes, "t": tenant_id})


async def _say(client: httpx.AsyncClient, person_id: str, body: str) -> None:
    sent = await client.post(
        "/api/chat/messages",
        json={"person_id": person_id, "text": body, "client_message_id": str(uuid4())},
    )
    assert sent.status_code == 202


async def _shift(client: httpx.AsyncClient, shift_id: str) -> dict | None:
    shifts = (await client.get("/api/shifts")).json()
    return next((s for s in shifts if s["id"] == shift_id), None)


async def _chat(client: httpx.AsyncClient, person_id: str) -> list[dict]:
    return (await client.get("/api/chat/messages", params={"person_id": person_id})).json()


# --- check 16 -----------------------------------------------------------------


async def test_the_built_site_is_served_beside_the_api(db: Database, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<h1>landing</h1>")
    (tmp_path / "sandbox.html").write_text("<h1>sandbox</h1>")
    (tmp_path / "404.html").write_text("<h1>not here</h1>")
    (tmp_path / "_next" / "static").mkdir(parents=True)
    (tmp_path / "_next" / "static" / "app.js").write_text("console.log(1)")

    async with _client(db, web_dir=str(tmp_path)) as client:
        assert "landing" in (await client.get("/")).text
        assert "sandbox" in (await client.get("/sandbox")).text
        assert "console.log" in (await client.get("/_next/static/app.js")).text
        missing = await client.get("/no/such/page")
        assert missing.status_code == 404 and "not here" in missing.text
        assert (await client.get("/api/health")).json()["ok"] is True
        assert (await client.get("/api/no-such-thing")).status_code == 404
        # A path may not climb out of the site's folder.
        assert (await client.get("/..%2Fpyproject.toml")).status_code == 404


async def test_seen_while_building_a_page_is_checked_each_visit_and_its_files_are_kept(
    db: Database, tmp_path: Path
) -> None:
    """A page names its script files, and a build renames them. A browser that
    kept yesterday's page would ask for files that are gone. So a page is always
    checked against the server, and the renamed files may be kept for good."""
    (tmp_path / "index.html").write_text("<h1>landing</h1>")
    (tmp_path / "404.html").write_text("<h1>not here</h1>")
    (tmp_path / "_next" / "static").mkdir(parents=True)
    (tmp_path / "_next" / "static" / "app.js").write_text("console.log(1)")

    async with _client(db, web_dir=str(tmp_path)) as client:
        assert (await client.get("/")).headers["cache-control"] == "no-cache"
        assert (await client.get("/no/such/page")).headers["cache-control"] == "no-cache"
        kept = (await client.get("/_next/static/app.js")).headers["cache-control"]
        assert "immutable" in kept and "max-age=31536000" in kept


# --- check 17 -----------------------------------------------------------------


async def test_the_sixth_sandbox_from_one_address_is_refused_for_a_while(
        db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """The window is ten minutes, on a clock this test moves itself. It used
    to be 0.4 real seconds, so the five sandboxes had to be made in less than
    that: alone they take 0.2, and in a full run on 26 Dec 2026 they took
    longer, the sixth was let in, and the test failed for its own reasons."""
    moved = [0.0]
    monkeypatch.setattr(
        api, "time", SimpleNamespace(monotonic=lambda: time.monotonic() + moved[0]))
    async with _client(db, trust_proxy=True, sandbox_window_seconds=600) as client:
        async def start(address: str) -> httpx.Response:
            client.cookies.clear()  # a new browser each time
            return await client.post("/api/sandbox", headers={"x-forwarded-for": address})

        for _ in range(5):
            assert (await start("203.0.113.7")).status_code == 201
        refused = await start("203.0.113.7")
        assert refused.status_code == 429
        assert "several sandboxes" in refused.json()["detail"]
        # Someone else is not held up, and an earlier hop in the header is ignored.
        assert (await start("198.51.100.9")).status_code == 201
        assert (await start("203.0.113.7, 198.51.100.10")).status_code == 201

        moved[0] += 599
        assert (await start("203.0.113.7")).status_code == 429, "still inside the window"
        moved[0] += 2
        assert (await start("203.0.113.7")).status_code == 201


async def test_the_forwarded_address_is_ignored_unless_the_proxy_is_trusted(
    db: Database,
) -> None:
    async with _client(db) as client:
        for n in range(6):
            client.cookies.clear()
            last = await client.post("/api/sandbox", headers={"x-forwarded-for": f"10.0.0.{n}"})
        # All six came from the same real connection, whatever the header claimed.
        assert last.status_code == 429


# --- check 18 -----------------------------------------------------------------


async def test_there_is_a_ceiling_on_live_sandboxes(db: Database) -> None:
    async with db.transaction() as conn:
        live = (await conn.execute(text(
            "SELECT count(*) FROM tenants WHERE kind = 'sandbox' AND expires_at > now()"
        ))).scalar_one()

    async with _client(db, sandbox_max_live=live + 1) as client:
        first = await client.post("/api/sandbox")
        assert first.status_code == 201
        client.cookies.clear()
        full = await client.post("/api/sandbox")
        assert full.status_code == 429 and "busy" in full.json()["detail"]

        async with db.transaction() as conn:
            await conn.execute(
                text("UPDATE tenants SET expires_at = now() - interval '1 minute' "
                     "WHERE id = :t"), {"t": first.json()["tenant_id"]})
        assert (await client.post("/api/sandbox")).status_code == 201


# --- check 19 -----------------------------------------------------------------


async def test_asking_again_returns_the_sandbox_you_already_have(
    visitor: httpx.AsyncClient,
) -> None:
    first = await visitor.post("/api/sandbox")
    again = await visitor.post("/api/sandbox")
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["tenant_id"] == first.json()["tenant_id"]


# --- check 20 -----------------------------------------------------------------


async def test_health_says_when_the_worker_has_stopped_looking_for_work(db: Database) -> None:
    app = create_app(db, Settings(inline_worker=True, debounce_seconds=0.05))
    hung = asyncio.Event()

    async def never_returns() -> bool:
        await hung.wait()
        return False

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await asyncio.sleep(0.1)
            well = await client.get("/api/health")
            assert well.status_code == 200 and well.json()["worker"] == "running"

            # A worker that hung two minutes ago: it is inside one job and does
            # not look again. Moving its clock back is not enough on its own.
            # The app's worker takes any agency's jobs, and in a full run it
            # finds other tests' and looks again before the question is asked
            # (found 24 Dec 2026: this test passed alone and failed in the suite).
            try:
                app.state.worker.run_once = never_returns
                app.state.worker.last_looked -= 120
                stuck = await client.get("/api/health")
                assert stuck.status_code == 503 and stuck.json()["worker"] == "stuck"
            finally:
                hung.set()  # or the app could never stop its worker


async def test_health_without_a_worker_in_this_process_is_still_well(
    visitor: httpx.AsyncClient,
) -> None:
    health = await visitor.get("/api/health")
    assert health.status_code == 200 and health.json()["worker"] == "elsewhere"


# --- check 21 -----------------------------------------------------------------


async def test_a_stream_ends_by_itself_and_the_next_one_carries_on(db: Database) -> None:
    async with _client(db, stream_lifetime_seconds=0.3) as client:
        await client.post("/api/sandbox")
        await client.post("/api/demo/cancel")

        first = await asyncio.wait_for(client.get("/api/timeline/stream"), timeout=5)
        ids = [int(line[4:]) for line in first.text.splitlines() if line.startswith("id: ")]
        assert len(ids) >= 2 and ids == sorted(ids)

        second = await asyncio.wait_for(
            client.get("/api/timeline/stream", params={"after": ids[0]}), timeout=5)
        again = [int(line[4:]) for line in second.text.splitlines() if line.startswith("id: ")]
        assert again == ids[1:]


async def test_a_quiet_stream_still_sends_something_so_a_proxy_keeps_it_open(db: Database) -> None:
    settings = {"stream_lifetime_seconds": 1.2, "stream_keepalive_seconds": 0.2}
    async with _client(db, **settings) as client:
        tenant_id = UUID((await client.post("/api/sandbox")).json()["tenant_id"])
        await _run(db, tenant_id)
        newest = max(event["id"] for event in (await client.get("/api/timeline")).json())
        quiet = await asyncio.wait_for(
            client.get("/api/timeline/stream", params={"after": newest}), timeout=5)
        assert "id: " not in quiet.text
        assert quiet.text.count(": keep-alive") >= 2


async def test_behind_a_proxy_that_names_the_visitor_in_its_own_header(db: Database) -> None:
    # Fly puts the visitor first in X-Forwarded-For and the app's own address
    # last, so the last entry is the same for everyone. Its own header is used.
    settings = {"trust_proxy": True, "visitor_address_header": "Fly-Client-IP"}
    async with _client(db, **settings) as client:
        async def start(visitor: str) -> httpx.Response:
            client.cookies.clear()
            return await client.post("/api/sandbox", headers={
                "fly-client-ip": visitor, "x-forwarded-for": f"{visitor}, 66.241.124.1"})

        for _ in range(5):
            assert (await start("203.0.113.7")).status_code == 201
        assert (await start("203.0.113.7")).status_code == 429
        assert (await start("198.51.100.9")).status_code == 201


# --- checks 29 and 30 ---------------------------------------------------------


async def _play(db: Database, client: httpx.AsyncClient) -> tuple[UUID, str, dict]:
    tenant_id = UUID((await client.post("/api/sandbox")).json()["tenant_id"])
    played = await client.post("/api/demo/play")
    assert played.status_code == 202
    await _run(db, tenant_id)
    events = (await client.get("/api/timeline")).json()
    plays = [e for e in events if e["type"] == "demo.visitor_plays"]
    assert len(plays) == 1
    return tenant_id, played.json()["shift_id"], plays[0]["data"]


async def test_the_visitor_plays_the_first_caregiver_asked_and_is_confirmed(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id, shift_id, who = await _play(db, visitor)
    assert who["shift_id"] == shift_id and who["name"]
    assert len(who["replies"]) == 2 and all(who["replies"])
    # The visitor may be playing a man or a woman, so the one-tap yes is not gendered.
    assert not any(word in who["replies"][0].lower() for word in ("jaungi", "jaunga"))

    async with db.transaction(tenant_id) as conn:
        offers = (await conn.execute(text(
            "SELECT id, caregiver_id, score FROM offers WHERE shift_id = :s "
            "ORDER BY score DESC, id"), {"s": shift_id})).all()
        waiting = {
            row.offer for row in await conn.execute(text(
                "SELECT payload->>'offer_id' AS offer FROM jobs "
                "WHERE tenant_id = :t AND kind = 'sim_reply'"), {"t": tenant_id})
        }
    mine = next(o for o in offers if str(o.caregiver_id) == who["person_id"])
    assert mine.score == offers[0].score  # the best match is the one the visitor plays
    assert str(mine.id) not in waiting  # nobody answers for them
    assert len(offers) > 1 and all(str(o.id) in waiting for o in offers if o.id != mine.id)

    # Their offer is in their chat, and a yes from them is a confirmation.
    chat = await _chat(visitor, who["person_id"])
    assert any(m["direction"] == "out" for m in chat)
    await _say(visitor, who["person_id"], who["replies"][0])
    await _run(db, tenant_id)

    shift = await _shift(visitor, shift_id)
    assert shift["status"] == "confirmed" and shift["caregiver"] == who["name"]


async def test_nobody_else_can_take_the_shift_for_thirty_sandbox_minutes(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id, shift_id, who = await _play(db, visitor)

    async with db.transaction(tenant_id) as conn:
        early = (await conn.execute(text(
            """
            SELECT count(*) FROM jobs j JOIN offers o ON o.id = CAST(j.payload->>'offer_id' AS uuid)
            WHERE j.tenant_id = :t AND j.kind = 'sim_reply' AND o.shift_id = :s
              AND j.run_at < o.created_at + interval '30 minutes'
            """), {"t": tenant_id, "s": shift_id})).scalar_one()
    assert early == 0

    await _advance(db, tenant_id, 29)
    await _run(db, tenant_id)
    shift = await _shift(visitor, shift_id)
    assert shift["status"] == "searching"  # still theirs to take


async def test_a_visitor_who_answers_too_late_is_told_so(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id, shift_id, who = await _play(db, visitor)

    # An hour on, the search is over one way or the other.
    await _advance(db, tenant_id, 60)
    await _run(db, tenant_id)
    before = await _chat(visitor, who["person_id"])

    await _say(visitor, who["person_id"], who["replies"][0])
    await _run(db, tenant_id)

    shift = await _shift(visitor, shift_id)
    assert shift is None or shift["caregiver"] != who["name"]
    after = await _chat(visitor, who["person_id"])
    told = [m for m in after[len(before):] if m["direction"] == "out"]
    assert told, "they must get an answer, not silence"
