"""Spec 006, sections 3.3 and 3.5: a model words the front desk's replies.

The check on a draft has its own table (test_drafts.py). These tests are about
when a writer is asked, what it is shown, what the family receives, and what
happens when the writer is wrong, slow, down, or overtaken by the owner.
Checks 105 to 108 and 113 to 118.
"""

import asyncio
import json
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from kinshift import db as database
from kinshift import drafts, front_desk, gateway, jobs, owner
from kinshift.db import Database, from_json
from kinshift.drafts import ScriptedWriter
from tests.agency import Agency
from tests.desk import (
    ANY,
    AREA,
    CHEAPER,
    COMPLAINT,
    ELSEWHERE,
    FALLEN,
    FATHER,
    HELLO,
    HUH,
    MEDICINE,
    NIGHT,
    SECOND,
    TOMORROW,
    WOMAN,
    build_desk,
    enquiry_of,
    new_family,
    says,
)

SIX, HALF_PAST = "5 Jan, 6:00 pm", "5 Jan, 6:30 pm"
WORDED = "Worded by a language model, then checked."


def polite(brief: dict) -> str:
    """A draft that always passes: the fixed reply with one word in front."""
    return ("जी, " if brief["language"] == "hindi" else "Ji, ") + brief["fixed"]


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    agency = await build_desk(db, tenant)
    agency.writer = ScriptedWriter(polite)
    return agency


async def replies(agency: Agency, person: UUID) -> list[tuple[str, bool, str]]:
    """Every reply to this person, oldest first: its status, whether a model
    worded it, and its words."""
    rows = await agency.all(
        "SELECT m.status, m.worded, m.body FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'out' "
        "ORDER BY m.id", p=person)
    return [(row.status, row.worded, row.body) for row in rows]


async def steps(agency: Agency, type: str) -> list:
    return [(row.reason, from_json(row.data)) for row in await agency.events(type)]


# --- check 105: when the writer is asked --------------------------------------------


async def test_check_105_the_writer_words_a_question_two_times_a_booking_and_a_note(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    for said in (HELLO, NIGHT, AREA, TOMORROW, FATHER, ANY, SECOND, WOMAN):
        await agency.says(family, said)

    assert [brief["move"] for brief in agency.writer.briefs] == [
        "ask", "ask", "ask", "ask", "ask", "offer", "book", "noted"]
    assert [brief["ask"] for brief in agency.writer.briefs] == [
        "hours", "area", "start", "who", "preference", "time", None, None]
    assert await replies(agency, family) == [
        ("sent", True, "Ji, " + fixed) for fixed in (
            says("desk_hello", "desk_ask_hours"),
            says(("desk_price_night", {"amount": "₹1,000"}), "desk_ask_area"),
            says("desk_ask_start"),
            says("desk_ask_who"),
            says("desk_ask_preference"),
            says(("desk_offer_times", {"first": SIX, "second": HALF_PAST})),
            says(("desk_booked", {"when": HALF_PAST})),
            says(("desk_noted", {"when": HALF_PAST})),
        )]


async def test_check_105_no_model_words_an_emergency_a_hand_over_or_not_served(
    agency: Agency,
) -> None:
    areas = ", ".join(front_desk.DEMO_FACTS["areas_served"])
    for said, fixed in ((FALLEN, says("desk_emergency")),
                        (MEDICINE, says("desk_medical")),
                        (CHEAPER, says("desk_price_talk")),
                        (COMPLAINT, says("coordinator_will_reply")),
                        (ELSEWHERE, says(("desk_not_served", {"areas": areas})))):
        family = await new_family(agency)
        await agency.says(family, said)
        assert await replies(agency, family) == [("sent", False, fixed)]

    # Nor anything said after a hand-over.
    handed = await new_family(agency)
    await agency.says(handed, MEDICINE)
    await agency.says(handed, NIGHT)
    assert await replies(agency, handed) == [
        ("sent", False, says("desk_medical")), ("sent", False, says("coordinator_will_reply"))]

    assert agency.writer.briefs == []
    briefs = await agency.one("SELECT count(*) AS n FROM messages WHERE brief IS NOT NULL")
    assert briefs.n == 0


async def test_with_no_writer_every_reply_is_the_fixed_sentence_and_has_no_brief(
    agency: Agency,
) -> None:
    agency.writer = None
    family = await new_family(agency)
    await agency.says(family, HELLO)

    assert await replies(agency, family) == [
        ("sent", False, says("desk_hello", "desk_ask_hours"))]
    briefs = await agency.one("SELECT count(*) AS n FROM messages WHERE brief IS NOT NULL")
    assert briefs.n == 0


# --- check 106: what the writer is shown ---------------------------------------------


async def test_check_106_the_brief_holds_nothing_the_family_typed(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(
        family, f"Mera naam Rohan Mehta hai, zebracrossing, 9876543210 par call kijiye. {NIGHT}")

    [brief] = agency.writer.briefs
    everything = json.dumps(brief, ensure_ascii=False) + drafts.shown(brief)
    for typed in ("Rohan", "Mehta", "zebracrossing", "9876543210", "98765", "New family"):
        assert typed not in everything
    assert brief["known"] == {"hours": "night"}
    assert brief["facts"] == {"price": "₹1,000"}

    # What is saved beside the message is that same brief.
    saved = await agency.one("SELECT brief FROM messages WHERE brief IS NOT NULL")
    assert from_json(saved.brief) == brief


# --- check 107: a good draft is what is sent ------------------------------------------


async def test_check_107_a_draft_that_passes_is_what_the_family_receives(
    agency: Agency,
) -> None:
    draft = "Namaste ji! Aapko caregiver din mein chahiye, raat mein, ya poore 24 ghante?"
    agency.writer = ScriptedWriter(draft)
    family = await new_family(agency)
    await agency.says(family, HELLO)

    assert await replies(agency, family) == [("sent", True, draft)]
    [(reason, data)] = await steps(agency, "message.worded")
    assert reason == WORDED
    assert data["body"] == draft
    # The decision was saved with the fixed sentence; that is still on the timeline.
    queued = [data["body"] for _, data in await steps(agency, "message.queued")]
    assert queued == [says("desk_hello", "desk_ask_hours")]


async def test_the_writer_is_asked_with_no_transaction_open(agency: Agency) -> None:
    open_at_the_time: list[bool] = []

    def watching(brief: dict) -> str:
        open_at_the_time.append(database.in_transaction())
        return polite(brief)

    agency.writer = ScriptedWriter(watching)
    family = await new_family(agency)
    await agency.says(family, HELLO)

    assert open_at_the_time == [False]


# --- check 108: a bad draft is not sent -----------------------------------------------


async def test_check_108_a_draft_with_a_price_that_was_not_given_is_not_sent(
    agency: Agency,
) -> None:
    cheap = "Raat ke 12 ghante ka rate ₹950 roz ka hai. Aap kis ilaake mein rehte hain?"
    agency.writer = ScriptedWriter(
        lambda brief: cheap if "price" in brief["facts"] else polite(brief))
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, NIGHT)

    fixed = says(("desk_price_night", {"amount": "₹1,000"}), "desk_ask_area")
    assert (await replies(agency, family))[-1] == ("sent", False, fixed)
    [(reason, data)] = await steps(agency, "message.draft_refused")
    assert reason == ("The model's draft was not sent: it held a number it was not given: 950. "
                      "The fixed sentence went.")
    assert data["draft"] == cheap
    assert (await enquiry_of(agency, family)).price_told == 1000
    # Nothing was tried a second time (rule 30).
    assert len(agency.writer.briefs) == 2


async def test_seen_on_the_timeline_a_draft_refused_for_its_length_is_kept_only_up_to_the_limit(
    agency: Agency,
) -> None:
    """A draft of 2,000 characters was kept whole and shown whole, so one
    refused draft filled the timeline. Past the limit it is refused whatever
    it says, so the rest tells the owner nothing."""
    long = "Namaste. Caregiver kab chahiye? " + "Dhanyavaad. " * 170
    agency.writer = ScriptedWriter(long)
    family = await new_family(agency)
    await agency.says(family, HELLO)

    [(reason, data)] = await steps(agency, "message.draft_refused")
    assert reason == ("The model's draft was not sent: it was longer than 400 characters. "
                      "The fixed sentence went.")
    assert data["draft"] == long[:drafts.MAX_LENGTH] + "…"
    assert len(data["draft"]) == drafts.MAX_LENGTH + 1


# --- check 113: a writer that is down or slow ------------------------------------------


async def _no_job_failed(agency: Agency) -> bool:
    row = await agency.one("SELECT count(*) AS n FROM jobs WHERE tenant_id = :t "
                           "AND (status = 'failed' OR attempts > 1)", t=agency.tenant)
    return row.n == 0


async def test_check_113_a_writer_that_fails_leads_to_the_fixed_sentence_sent_once(
    agency: Agency,
) -> None:
    def down(brief: dict) -> str:
        raise RuntimeError("the model is down")

    agency.writer = ScriptedWriter(down)
    family = await new_family(agency)
    await agency.says(family, HELLO)

    assert await replies(agency, family) == [
        ("sent", False, says("desk_hello", "desk_ask_hours"))]
    assert await _no_job_failed(agency)
    [(reason, _)] = await steps(agency, "message.not_worded")
    assert reason == "The model could not be reached. The fixed sentence went."


async def test_check_113_a_writer_slower_than_its_time_limit_leads_to_the_fixed_sentence(
    agency: Agency,
) -> None:
    async def slow(brief: dict) -> str:
        await asyncio.sleep(5)
        return polite(brief)

    agency.writer = ScriptedWriter(slow)
    agency.writer_timeout = 0.05
    family = await new_family(agency)
    await agency.says(family, HELLO)

    assert await replies(agency, family) == [
        ("sent", False, says("desk_hello", "desk_ask_hours"))]
    assert await _no_job_failed(agency)
    [(reason, _)] = await steps(agency, "message.not_worded")
    assert reason == "The model did not answer in time. The fixed sentence went."


# --- check 114: never inside a transaction ----------------------------------------------


async def test_check_114_a_writer_called_with_a_transaction_open_raises(
    agency: Agency,
) -> None:
    brief = {"move": "book", "language": "hinglish", "known": {}, "ask": None, "first": False,
             "again": False, "facts": {}, "fixed": "Dhanyavaad."}
    writer = ScriptedWriter("Bahut dhanyavaad.")
    async with agency.db.transaction(agency.tenant):
        with pytest.raises(RuntimeError, match="transaction"):
            await drafts.word(writer, brief)
    assert writer.briefs == []


# --- check 115: a simulated family costs nothing -----------------------------------------


async def test_check_115_a_simulated_message_gets_the_fixed_sentence_and_no_writer_call(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=agency.tenant, person_id=family, channel="sim",
            external_conversation_id=str(family), external_message_id=str(uuid4()),
            body="Raat ke liye chahiye", sim={"details": {"hours": "night"}}))
    await agency.deliver()

    fixed = says("desk_hello", ("desk_price_night", {"amount": "₹1,000"}), "desk_ask_area")
    assert await replies(agency, family) == [("sent", False, fixed)]
    assert agency.writer.briefs == []
    assert agency.desk.calls == []


# --- check 116: the owner takes the chat while a reply is being worded -------------------


async def test_check_116_a_takeover_while_a_reply_is_being_worded_cancels_it(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.say(family, HELLO)
    await agency.advance(5)
    worker = agency.worker()
    assert await worker.run_once()                             # read, decided, queued
    job = await worker.claim()
    assert job is not None and job.kind == "send_message"
    send = await worker.staged[job.kind](agency.db, job)       # worded, no lock held
    assert len(agency.writer.briefs) == 1

    await agency.act(owner.take_over, family)                  # at that moment
    async with agency.db.transaction(agency.tenant) as conn:
        await send(conn)
        await jobs.mark_done(conn, job.id)

    assert await replies(agency, family) == [
        ("cancelled", False, says("desk_hello", "desk_ask_hours"))]
    assert await steps(agency, "message.worded") == []
    assert await steps(agency, "message.sent") == []


async def test_check_116_a_reply_in_a_chat_the_owner_already_holds_is_not_worded_at_all(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.say(family, HELLO)
    await agency.advance(5)
    worker = agency.worker()
    assert await worker.run_once()
    await agency.act(owner.take_over, family)
    await worker.run_until_idle()

    assert agency.writer.briefs == []
    assert [status for status, _, _ in await replies(agency, family)] == ["cancelled"]


# --- check 117: order is kept -----------------------------------------------------------


async def test_check_117_two_replies_arrive_in_the_order_they_were_decided(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    conversation = (await agency.one(
        "SELECT id FROM conversations WHERE person_id = :p", p=family)).id

    def brief(fixed: str) -> dict:
        return {"move": "book", "language": "hinglish", "known": {}, "ask": None,
                "first": False, "again": False, "facts": {}, "fixed": fixed}

    for fixed in ("Pehla jawaab.", "Doosra jawaab."):
        async with agency.db.transaction(agency.tenant) as conn:
            await gateway.queue_reply(conn, agency.tenant, conversation, fixed,
                                      reason="Decided in this order", brief=brief(fixed))

    async def slow_on_the_first(made: dict) -> str:
        if made["fixed"].startswith("Pehla"):
            await asyncio.sleep(0.4)
        return polite(made)

    agency.writer = ScriptedWriter(slow_on_the_first)
    # Two workers at once: the second must not send the second reply while the
    # first reply is still being worded.
    first, second = agency.worker(), agency.worker()
    await asyncio.gather(first.run_until_idle(), second.run_until_idle())
    await agency.worker().run_until_idle()

    sent = await agency.all(
        "SELECT m.body FROM messages m WHERE m.conversation_id = :c AND m.direction = 'out' "
        "AND m.status = 'sent' ORDER BY m.sent_at, m.id", c=conversation)
    assert [row.body for row in sent][-2:] == ["Ji, Pehla jawaab.", "Ji, Doosra jawaab."]
    in_order = [data["body"] for _, data in await steps(agency, "message.worded")]
    assert in_order[-2:] == ["Ji, Pehla jawaab.", "Ji, Doosra jawaab."]


# --- check 118: a worker that dies while wording -----------------------------------------


async def test_check_118_a_send_job_that_dies_while_wording_is_retried_and_sends_one_reply(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.say(family, HELLO)
    await agency.advance(5)
    worker = agency.worker()
    assert await worker.run_once()
    job = await worker.claim()
    assert job is not None and job.kind == "send_message"
    await worker.staged[job.kind](agency.db, job)      # worded... and the worker dies here

    async with agency.db.transaction() as conn:        # the visibility timeout passes
        await conn.execute(
            text("UPDATE jobs SET locked_until = now() - interval '1 second' WHERE id = :id"),
            {"id": job.id})
    await agency.worker().run_until_idle()

    assert await replies(agency, family) == [
        ("sent", True, "Ji, " + says("desk_hello", "desk_ask_hours"))]
    assert len(await steps(agency, "message.sent")) == 1
    assert len(agency.writer.briefs) == 2              # it was asked again


# --- "say it once" still holds when the first saying was reworded ------------------------


async def test_a_reply_already_said_in_other_words_is_not_said_again_within_a_minute(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    for said in (HELLO, NIGHT, AREA, TOMORROW, FATHER, ANY, SECOND, WOMAN):
        await agency.says(family, said)
    asked = len(agency.writer.briefs)
    assert (await replies(agency, family))[-1] == (
        "sent", True, "Ji, " + says(("desk_noted", {"when": HALF_PAST})))

    # A message that changes nothing would be answered with the same "noted".
    await agency.says(family, HUH)

    assert len(await replies(agency, family)) == 8
    assert len(agency.writer.briefs) == asked
