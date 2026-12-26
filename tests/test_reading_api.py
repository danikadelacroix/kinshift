"""Spec 006, section 3.8: the API says who reads and who writes, and a chat
never shows a sentence that is about to be replaced (check 126)."""

import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest

from kinshift import handlers
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.drafts import ScriptedWriter
from kinshift.llm import KeywordDeskReader, RuleBasedReader
from kinshift.worker import Worker
from tests.desk import HELLO, says

BASE = {"inline_worker": False, "debounce_seconds": 0.05}
KEY = {"llm_api_key": "not-a-real-key", "llm_model": "a-model"}
WORDED = "Ji, " + says("desk_hello", "desk_ask_hours")


def polite(brief: dict) -> str:
    return "Ji, " + brief["fixed"]


def _client(db: Database, writer=None, **settings) -> httpx.AsyncClient:
    app = create_app(db, Settings(_env_file=None, **BASE, **settings), writer=writer)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _worker(db: Database, tenant_id: UUID, writer=None) -> Worker:
    plain, staged, on_failure = handlers.build(RuleBasedReader(), KeywordDeskReader(), writer)
    return Worker(db, plain, staged=staged, on_failure=on_failure, only_tenant=tenant_id)


async def _family_says(client: httpx.AsyncClient, body: str) -> tuple[UUID, str]:
    """A sandbox, a new family in it, and their first message."""
    tenant_id = UUID((await client.post("/api/sandbox")).json()["tenant_id"])
    person_id = (await client.post("/api/front-desk/visitors")).json()["id"]
    sent = await client.post("/api/chat/messages", json={
        "person_id": person_id, "text": body, "client_message_id": str(uuid4())})
    assert sent.status_code == 202
    await asyncio.sleep(0.2)  # the pause for follow-up messages passes
    return tenant_id, person_id


async def _chat(client: httpx.AsyncClient, person_id: str) -> list[tuple[str, str, str]]:
    listed = (await client.get("/api/chat/messages", params={"person_id": person_id})).json()
    return [(m["direction"], m["status"], m["body"]) for m in listed]


# --- check 126 ---------------------------------------------------------------------------


async def test_check_126_with_no_key_keywords_read_and_fixed_sentences_are_sent(
    db: Database,
) -> None:
    async with _client(db) as visitor:
        # Open to anyone: the landing page asks before any sandbox exists.
        reading = await visitor.get("/api/reading")
        assert reading.status_code == 200
        # Spec 009 added who marks an applicant's answers and the sentence
        # for the page where a visitor writes as one.
        told = reading.json()
        notice = told.pop("applicant_notice")
        # Spec 010 added who reads a report after a visit and a client's
        # family: code does, with a key or without one.
        # Spec 011 added who words the note after a visit.
        assert told == {"reader": "keywords", "writer": "fixed",
                        "applicant_reader": "keywords", "marker": "keywords",
                        "report_reader": "keywords", "care_family_reader": "keywords",
                        "note_writer": "fixed"}
        assert "keyword matching" in notice

        await visitor.post("/api/sandbox")
        me = (await visitor.get("/api/me")).json()
        assert (me["reader"], me["writer"]) == ("keywords", "fixed")


async def test_check_126_with_a_key_a_model_reads_and_a_model_writes(db: Database) -> None:
    async with _client(db, **KEY) as visitor:
        reading = (await visitor.get("/api/reading")).json()
        # A word each, one sentence for applicants, and nothing else: no
        # provider and no model is named.
        notice = reading.pop("applicant_notice")
        # A key alone turns no marking model on (spec 009, section 3.8).
        # No model reads a report or a client's family on a key alone: that
        # has a setting of its own (spec 011, rule 71). The note after a
        # visit is worded by the same writer as the front desk's replies.
        assert reading == {"reader": "model", "writer": "model",
                           "applicant_reader": "model", "marker": "keywords",
                           "report_reader": "keywords", "care_family_reader": "keywords",
                           "note_writer": "model"}
        assert notice.startswith("What you type is read by a language model run by another")
        assert "a-model" not in notice and "not-a-real-key" not in notice

        await visitor.post("/api/sandbox")
        me = (await visitor.get("/api/me")).json()
        assert (me["reader"], me["writer"]) == ("model", "model")
        assert "a-model" not in str(me) and "not-a-real-key" not in str(me)


def test_no_test_can_reach_a_model_whatever_the_local_settings_file_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner's key lives in `.env` on the laptop. A test that builds its
    settings the ordinary way must not pick it up, or a test run could spend
    real money."""
    (tmp_path / ".env").write_text(
        "KINSHIFT_LLM_API_KEY=not-a-real-key\nKINSHIFT_LLM_MODEL=a-model\n"
        "KINSHIFT_LLM_WRITER_MODEL=another-model\nKINSHIFT_LLM_BASE_URL=http://localhost:9\n")
    monkeypatch.chdir(tmp_path)

    settings = Settings()

    assert (settings.llm_api_key, settings.llm_model) == ("", "")
    assert (settings.llm_writer_model, settings.llm_base_url) == ("", "")


# --- a chat never shows a sentence that is about to be replaced -----------------------------


async def test_a_reply_waiting_to_be_worded_is_not_in_the_chat_until_it_is_sent(
    db: Database,
) -> None:
    """The fixed sentence is saved first and may be replaced by the model's
    wording a moment later. A visitor who saw both would watch a message
    change under their eyes."""
    writer = ScriptedWriter(polite)
    async with _client(db, writer=writer) as visitor:
        tenant_id, person_id = await _family_says(visitor, HELLO)
        worker = _worker(db, tenant_id, writer)

        assert await worker.run_once()  # the message is read and the reply saved
        assert await _chat(visitor, person_id) == [("in", "processed", HELLO)]

        await worker.run_until_idle()
        assert await _chat(visitor, person_id) == [
            ("in", "processed", HELLO), ("out", "sent", WORDED)]


async def test_with_no_writer_a_saved_reply_is_in_the_chat_at_once_as_before(
    db: Database,
) -> None:
    async with _client(db) as visitor:
        tenant_id, person_id = await _family_says(visitor, HELLO)
        worker = _worker(db, tenant_id)

        assert await worker.run_once()
        assert await _chat(visitor, person_id) == [
            ("in", "processed", HELLO), ("out", "queued", says("desk_hello", "desk_ask_hours"))]


async def test_a_refused_draft_leaves_the_fixed_sentence_in_the_chat_and_says_why_on_the_timeline(
    db: Database,
) -> None:
    writer = ScriptedWriter("Namaste! Pehle 3 din alag rate hai. Kab chahiye?")
    async with _client(db, writer=writer) as visitor:
        tenant_id, person_id = await _family_says(visitor, HELLO)
        await _worker(db, tenant_id, writer).run_until_idle()

        assert (await _chat(visitor, person_id))[-1] == (
            "out", "sent", says("desk_hello", "desk_ask_hours"))
        steps = [step for step in (await visitor.get("/api/timeline")).json()
                 if step["type"] == "message.draft_refused"]
        [refused] = steps
        assert refused["reason"] == ("The model's draft was not sent: it held a number it was "
                                     "not given: 3. The fixed sentence went.")
        assert refused["data"]["draft"] == "Namaste! Pehle 3 din alag rate hai. Kab chahiye?"


# --- the app's own jobs -----------------------------------------------------------------


async def test_the_apps_own_jobs_word_replies_and_keep_to_the_daily_cap(db: Database) -> None:
    """The pieces are joined in `create_app`: the writer it was given, the time
    limit and the site's daily cap from the settings.

    The jobs are run here for one agency. The app's own worker takes any
    agency's jobs, so in a full test run it is busy with what other tests left
    behind and this agency waits its turn (seen: this test passed alone and
    failed in the full run)."""
    writer = ScriptedWriter(polite)
    app = create_app(db, Settings(_env_file=None, **BASE, llm_daily_call_cap=1), writer=writer)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as visitor:
        tenant_id, person_id = await _family_says(visitor, HELLO)
        plain, staged, on_failure = app.state.handlers
        worker = Worker(db, plain, staged=staged, on_failure=on_failure, only_tenant=tenant_id)
        await worker.run_until_idle()
        assert (await _chat(visitor, person_id))[-1] == ("out", "sent", WORDED)

        # The one call the site may make today is spent: the next reply is fixed.
        sent = await visitor.post("/api/chat/messages", json={
            "person_id": person_id, "text": "Raat mein", "client_message_id": str(uuid4())})
        assert sent.status_code == 202
        await asyncio.sleep(0.2)
        await worker.run_until_idle()

        assert (await _chat(visitor, person_id))[-1] == ("out", "sent", says(
            ("desk_price_night", {"amount": "₹1,000"}), "desk_ask_area"))
        assert len(writer.briefs) == 1
        limit = [step for step in (await visitor.get("/api/timeline")).json()
                 if step["type"] == "model.limit_reached"]
        assert [step["reason"] for step in limit] == [
            "The site has used its model calls for today. Until tomorrow, keywords read "
            "and fixed sentences are sent."]


async def test_the_worker_the_app_starts_runs_those_same_jobs(db: Database) -> None:
    app = create_app(db, Settings(_env_file=None, inline_worker=True, debounce_seconds=0.05))
    async with app.router.lifespan_context(app):
        plain, staged, on_failure = app.state.handlers
        assert app.state.worker.handlers is plain


async def test_a_model_built_with_a_made_up_key_still_cannot_leave_the_machine() -> None:
    """`tests/conftest.py` puts a stand-in where the provider's client is
    made. A test that forgets to pass its own fails loudly and locally."""
    from kinshift.llm import ModelApplicantReader
    from tests.conftest import NoProvider

    reader = ModelApplicantReader(model="a-model", api_key="not-a-real-key")

    with pytest.raises(AssertionError, match="reached for a real model"):
        await reader.read_applicant(["5 saal"], {})

    assert NoProvider.reached == ["a-model"]
    NoProvider.reached.clear()   # this test meant to; the others must not
