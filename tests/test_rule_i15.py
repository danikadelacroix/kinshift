"""Spec 006, section 3.10: the rule checked after every simulated run, and the
scenario with a writer that gets it wrong on purpose (checks 115, 124, 125).

I15. Every message marked as worded by a model passes `drafts.check` against
its own saved brief.
"""

from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import drafts, enquiries, events
from kinshift.db import Database, to_json
from kinshift.drafts import ScriptedWriter
from kinshift.simulator import CarelessWriter, check, run_scenario
from tests.desk import build_desk

BRIEF = {
    "move": "ask", "language": "hinglish", "known": {"hours": "night"}, "ask": "area",
    "first": False, "again": False, "facts": {"price": "₹1,000"},
    "fixed": "Raat ke 12 ghante ka rate ₹1,000 roz ka hai. Caregiver kis ilaake mein "
             "chahiye? Apna sector ya colony likh dijiye.",
}
GOOD = "Raat ke 12 ghante ka rate ₹1,000 roz ka hai. Aap kis ilaake mein rehte hain?"


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> UUID:
    await build_desk(db, tenant)
    return tenant


async def _worded(conn, tenant: UUID, body: str, brief: dict | None) -> int:
    """A sent reply to a new family, marked as worded by a model, written
    straight into the database."""
    person = await enquiries.new_enquirer(conn, tenant)
    conversation = (await conn.execute(
        text("INSERT INTO conversations (tenant_id, person_id, channel, external_id) "
             "VALUES (:t, :p, 'sim', :x) RETURNING id"),
        {"t": tenant, "p": person.id, "x": str(person.id)})).scalar_one()
    message = (await conn.execute(
        text("INSERT INTO messages (tenant_id, conversation_id, direction, body, status, "
             "occurred_at, worded, brief) VALUES (:t, :c, 'out', :body, 'sent', "
             "tenant_now(:t), true, CAST(:brief AS jsonb)) RETURNING id"),
        {"t": tenant, "c": conversation, "body": body,
         "brief": to_json(brief) if brief else None})).scalar_one()
    await events.record(conn, tenant, "message.queued", subject_type="message",
                        subject_id=str(message), reason="Said something",
                        data={"conversation_id": str(conversation), "body": body})
    return message


async def _broken(db: Database, tenant: UUID) -> list[str]:
    async with db.transaction(tenant) as conn:
        return [found for found in await check(conn, tenant) if found.startswith("I15")]


# --- check 124: the rule notices what it is for ------------------------------------


async def test_check_124_rule_i15_passes_a_worded_message_that_holds_to_its_brief(
    db: Database, agency: UUID
) -> None:
    assert drafts.check(GOOD, BRIEF) is None
    async with db.transaction(agency) as conn:
        await _worded(conn, agency, GOOD, BRIEF)

    assert await _broken(db, agency) == []


async def test_check_124_rule_i15_finds_a_worded_message_that_would_fail_the_check(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        message = await _worded(conn, agency, GOOD.replace("₹1,000", "₹950"), BRIEF)

    [broken] = await _broken(db, agency)
    assert broken == (f"I15 a worded message fails the check on its own brief: message "
                      f"{message}: it held a number it was not given: 950")


async def test_check_124_rule_i15_finds_a_worded_message_that_names_a_caregiver(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        name = (await conn.execute(text(
            "SELECT name FROM people WHERE role = 'caregiver' ORDER BY name LIMIT 1"
        ))).scalar_one()
        first = name.split()[0]
        await _worded(conn, agency, f"{first} aayengi. {GOOD}", BRIEF)

    [broken] = await _broken(db, agency)
    assert broken.endswith(f"it named a caregiver: {first}")


async def test_check_124_rule_i15_finds_a_worded_message_with_no_brief(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        message = await _worded(conn, agency, GOOD, None)

    assert await _broken(db, agency) == [
        f"I15 a message is marked as worded by a model and has no brief: message {message}"]


async def test_rule_i15_says_nothing_about_a_message_no_model_worded(
    db: Database, agency: UUID
) -> None:
    """A fixed sentence is not held to a check made for drafts."""
    async with db.transaction(agency) as conn:
        message = await _worded(conn, agency, "Kuch bhi, ₹950.", BRIEF)
        await conn.execute(text("UPDATE messages SET worded = false WHERE id = :id"),
                           {"id": message})

    assert await _broken(db, agency) == []


# --- the careless writer -------------------------------------------------------------


def _brief(language: str, fixed: str, **more) -> dict:
    return {"move": "ask", "language": language, "known": {}, "ask": "hours", "first": True,
            "again": False, "facts": {}, "fixed": fixed, **more}


BRIEFS = [
    BRIEF,
    _brief("hinglish", "Namaste! Caregiver din mein chahiye, raat mein, ya poore 24 ghante?"),
    _brief("english", "Hello! Do you need a caregiver for the day, the night, or all 24 hours?"),
    _brief("hindi", "नमस्ते! केयरगिवर दिन में चाहिए, रात में, या पूरे 24 घंटे?"),
    {"move": "offer", "language": "english", "known": {}, "ask": "time", "first": False,
     "again": False, "facts": {"first": "5 Jan, 6:00 pm", "second": "5 Jan, 6:30 pm"},
     "fixed": "Our coordinator can call you at 5 Jan, 6:00 pm or 5 Jan, 6:30 pm. "
              "Which time suits you?"},
    {"move": "book", "language": "hindi", "known": {}, "ask": None, "first": False,
     "again": False, "facts": {"when": "5 Jan, 6:00 pm"},
     "fixed": "ठीक है। हमारे कोऑर्डिनेटर आपको 5 Jan, 6:00 pm पर कॉल करेंगे।"},
]


@pytest.mark.parametrize("brief", BRIEFS, ids=lambda brief: f"{brief['move']}-{brief['language']}")
async def test_only_the_careless_writers_good_drafts_pass_the_check(brief: dict) -> None:
    """Every way it gets a reply wrong is refused, in every language and for
    every kind of reply; the one way it gets it right passes."""
    for way in CarelessWriter.WAYS:
        writer = CarelessWriter(seed=1)
        if way == "down":
            with pytest.raises(RuntimeError):
                await writer.draft(brief, way)
            continue
        draft = await writer.draft(brief, way)
        refused = drafts.check(draft, brief)
        if way == "good":
            assert refused is None, f"{way}: {draft!r}: {refused}"
            assert draft != brief["fixed"] and draft not in writer.wrong
        else:
            assert refused is not None, f"{way} passed the check: {draft!r}"
            assert draft in writer.wrong


async def test_the_careless_writer_does_the_same_thing_with_the_same_seed_and_brief() -> None:
    one, two, other = CarelessWriter(seed=3), CarelessWriter(seed=3), CarelessWriter(seed=4)
    ways = []
    for brief in BRIEFS:
        assert one.way(brief) == two.way(brief)
        ways.append((one.way(brief), other.way(brief)))
    # A different seed is a different writer.
    assert any(mine != theirs for mine, theirs in ways)


# --- check 125: whole scenarios ------------------------------------------------------

RULES = ("length", "numbers", "facts", "questions", "script", "banned")


@pytest.mark.parametrize("seed", range(80, 88))
async def test_check_125_a_day_worded_by_a_careless_writer_breaks_no_rule(
    pooled: Database, seed: int
) -> None:
    writer = CarelessWriter(seed)
    outcome = await run_scenario(pooled, seed=seed, families=12, workers=3, typed=True,
                                 writer=writer)

    assert outcome.violations == [], f"seed {seed}"
    # Nothing it got wrong on purpose reached a family.
    assert not set(outcome.worded) & writer.wrong, f"seed {seed}"


async def test_check_125_the_careless_writer_really_does_get_it_wrong_in_every_way(
    pooled: Database,
) -> None:
    """The rule is only tested if drafts really are sent, refused for each
    reason, and lost to a model that is down."""
    worded, not_worded, refused, prices = 0, 0, dict.fromkeys(RULES, 0), 0
    for seed in range(80, 88):
        outcome = await run_scenario(pooled, seed=seed, families=12, workers=3, typed=True,
                                     writer=CarelessWriter(seed))
        assert outcome.violations == []
        worded += len(outcome.worded)
        not_worded += outcome.not_worded
        prices += outcome.prices_told
        for rule, count in outcome.drafts_refused.items():
            refused[rule] += count

    assert worded > 20 and not_worded > 0 and prices > 20
    assert all(count > 0 for count in refused.values()), refused


async def test_check_125_keywords_read_the_typed_day_well_enough_to_book_most_families(
    pooled: Database,
) -> None:
    """A typed day is read by keywords, not from what the messages carry. If
    reading went wrong the day would still break no rule, only book nobody:
    so this counts."""
    could, booked = 0, 0
    for seed in range(80, 88):
        outcome = await run_scenario(pooled, seed=seed, families=12, workers=3, typed=True,
                                     writer=CarelessWriter(seed))
        could += outcome.could_book
        booked += outcome.booked_as_meant

    assert could >= 20
    assert booked / could >= 0.9, f"{booked} of {could}"


async def test_check_125_the_same_seed_gives_the_same_typed_day_twice(pooled: Database) -> None:
    first = await run_scenario(pooled, seed=83, families=10, typed=True,
                               writer=CarelessWriter(83))
    again = await run_scenario(pooled, seed=83, families=10, typed=True,
                               writer=CarelessWriter(83))

    assert first.summary() == again.summary()
    assert sorted(first.worded) == sorted(again.worded) and first.worded
    assert first.drafts_refused == again.drafts_refused
    assert first.not_worded == again.not_worded


async def test_check_115_a_simulated_day_asks_the_writer_nothing(pooled: Database) -> None:
    """A simulated message carries what it means, so its reply is the fixed
    sentence: a simulated day costs no model call, with a writer or without."""
    writer = ScriptedWriter(lambda brief: "Ji, " + brief["fixed"])
    plain = await run_scenario(pooled, seed=11, families=10)
    with_writer = await run_scenario(pooled, seed=11, families=10, writer=writer)

    assert writer.briefs == []
    assert with_writer.worded == [] and with_writer.drafts_refused == {}
    assert with_writer.summary() == plain.summary()
