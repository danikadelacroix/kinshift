"""Spec 011, section 3.7: a model words the note after a visit, and nothing
else of the coordinator's. Checks 310 to 315.

The writer is given the fixed note with a blank where each name goes, and the
times. Code checks its draft, puts the names in and sends it. A draft that
breaks a rule is dropped, never tried again, and the fixed note goes.
"""

import asyncio
import json
from uuid import UUID, uuid4

import pytest

from kinshift import care_weekly, drafts, gateway, owner
from kinshift.db import Database, from_json
from kinshift.drafts import ScriptedWriter
from kinshift.simulator import CarelessWriter, run_scenario
from kinshift.templates import render
from tests.agency import Agency
from tests.care import at, care_agency, settings, visit
from tests.test_visit_notes import NOTE, NOTE_USUAL, note, plain
from tests.test_weekly_question import DAYS, DUE

LANGUAGES = ("hinglish", "english", "hindi")
SENTENCES = ("care_note", "care_note_usual", "care_note_booked", "care_note_booked_usual")
VALUES = {"caregiver": "Meena", "client": "Mr Sharma", "when": "5 Jan, 8:30 pm",
          "arrived": "8:30 pm", "left": "7:30 am", "end": "8:30 am"}
# The test agency's caregivers are Meena and "Spare 1" to "Spare 3".
CAREGIVERS = ["Meena", "Spare 1", "Rakesh"]
# Something a family typed, so that their notes may be worded (section 3.7).
TYPED = "Kal bhi wahi didi rahengi na"
# A draft that keeps to every rule: the blanks, the three times, "roz jaisi".
GOOD = ("Namaste. [CAREGIVER] 5 Jan, 8:30 pm ki visit mein [CLIENT] ke saath the: 8:30 pm par "
        "pahunche aur 7:30 am par nikle. Unhone hamein bataya ki visit roz jaisi rahi aur "
        "sab kaam ho gaye.")
GOOD_SENT = GOOD.replace("[CAREGIVER]", "Meena").replace("[CLIENT]", "Mr Sharma")


def brief_of(sentence: str = "care_note_usual", language: str = "hinglish") -> dict:
    values = {key: value for key, value in VALUES.items()
              if key not in (("end",) if "booked" not in sentence else ("left",))}
    return drafts.note_brief(sentence, language, values, told_us=sentence.endswith("usual"))


# --- the brief (check 310) -----------------------------------------------------------


def test_check_310_what_the_writer_is_given_has_blanks_for_the_names_and_the_times() -> None:
    brief = brief_of()
    given = drafts.for_writer(brief)

    assert given == {
        "kind": "note", "language": "hinglish", "told_us": True,
        "facts": {"when": "5 Jan, 8:30 pm", "arrived": "8:30 pm", "left": "7:30 am"},
        "form": ("5 Jan, 8:30 pm ki visit mein [CAREGIVER] [CLIENT] ke saath rahe: check-in "
                 "8:30 pm par hua, check-out 7:30 am par. Unhone bataya ki visit roz jaisi "
                 "rahi aur bataye gaye sab kaam ho gaye."),
    }
    assert "Meena" not in json.dumps(given) and "Sharma" not in json.dumps(given)
    # What stays with the message, and is never given to a writer: the fixed
    # note whole, for "say it once" and the rules, and the two names.
    assert brief["fixed"] == NOTE_USUAL
    assert brief["names"] == {"caregiver": "Meena", "client": "Mr Sharma"}


def test_check_310_what_a_model_is_shown_line_by_line() -> None:
    assert drafts.shown(drafts.for_writer(brief_of("care_note_booked", "english"))) == (
        "Language: english\n"
        "Says the caregiver told us the visit went as usual: no\n"
        "Times to copy exactly: 5 Jan, 8:30 pm | 8:30 pm | 8:30 am\n"
        "Fixed note: [CAREGIVER] was with [CLIENT] for the visit of 5 Jan, 8:30 pm: checked "
        "in at 8:30 pm. The visit was booked until 8:30 am.")
    assert drafts.instructions_for(brief_of()) == drafts.NOTE_INSTRUCTIONS
    assert "[CAREGIVER]" in drafts.NOTE_INSTRUCTIONS and "[CLIENT]" in drafts.NOTE_INSTRUCTIONS


def test_a_front_desk_brief_is_given_to_its_writer_whole_as_before() -> None:
    brief = {"move": "ask", "language": "english", "known": {}, "ask": "hours", "first": True,
             "again": False, "facts": {}, "fixed": "Hello. Day or night?"}
    assert drafts.for_writer(brief) == brief
    assert drafts.instructions_for(brief) == drafts.INSTRUCTIONS


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("sentence", SENTENCES)
def test_every_fixed_note_with_its_blanks_passes_its_own_check(
        sentence: str, language: str) -> None:
    brief = brief_of(sentence, language)

    assert drafts.check(brief["form"], brief, CAREGIVERS) is None
    assert drafts.filled(brief["form"], brief) == brief["fixed"]
    assert drafts.check_saved(brief["fixed"], brief, CAREGIVERS) is None


def test_a_good_draft_in_other_words_passes_and_is_filled_in_by_code() -> None:
    brief = brief_of()

    assert drafts.check(GOOD, brief, CAREGIVERS) is None
    assert drafts.filled(GOOD, brief) == GOOD_SENT
    assert drafts.check_saved(GOOD_SENT, brief, CAREGIVERS) is None


@pytest.mark.parametrize("caregiver, client", [
    ("Meena", "Meena Devi"), ("Meena Devi", "Meena"), ("meena", "Mrs MEENA Rao"),
    ("Meena", "Meena"), ("", "Mr Sharma"), ("Meena", " "),
    ("Meena", "Mr [Sharma]"), ("Meena]", "Mr Sharma"), ("[CLIENT]", "Mr Sharma"),
])
def test_check_310_a_note_whose_names_could_be_mistaken_is_not_worded(
        caregiver: str, client: str) -> None:
    """Code puts the names back where the blanks are, and the check after a
    run takes them out again. A name inside the other name, or a bracket in a
    name, would make either go wrong, so such a note keeps its fixed
    sentence. (No test noticed either being allowed.)"""
    values = {**VALUES, "caregiver": caregiver, "client": client}
    del values["end"]

    assert drafts.note_brief("care_note_usual", "hinglish", values, told_us=True) is None
    assert drafts.note_brief("care_note_usual", "hinglish",
                             {**values, "caregiver": "Meena", "client": "Mr Sharma"},
                             told_us=True) is not None


# --- each way a draft can fail (check 312) ---------------------------------------------

PLAIN = ("[CAREGIVER] 5 Jan, 8:30 pm ki visit mein [CLIENT] ke saath the: 8:30 pm par pahunche "
         "aur 7:30 am par nikle.")
FAILS = [
    ("a blank missing", GOOD.replace("[CLIENT] ke saath", "unke saath"), "facts"),
    ("a blank twice", GOOD + " [CAREGIVER] ko dhanyavaad.", "facts"),
    ("a blank of its own", GOOD.replace("Namaste.", "Namaste [NAME] ji."), "facts"),
    # Both blanks are there, and a name the writer was never given is too. (No
    # test noticed a draft being allowed to write a name itself.)
    ("the client's name beside the blanks", GOOD + " Mr Sharma ko namaste.", "facts"),
    ("the client's name in small letters", GOOD + " mr sharma ko namaste.", "facts"),
    ("the caregiver's name beside the blanks", GOOD + " Meena ko dhanyavaad.", "facts"),
    ("a time changed", GOOD.replace("7:30 am", "7:45 am"), "numbers"),
    ("a time said another way", GOOD.replace("7:30 am", "7:30 baje"), "facts"),
    ("a time left out", GOOD.replace(" aur 7:30 am par nikle", ""), "facts"),
    # Every number in it is one of the brief's. (No test noticed a draft
    # being allowed to give a time more often than it was given.)
    ("a time given once more", GOOD + " Yaani 7:30 am par.", "facts"),
    ("a number added", GOOD + " Yeh unki 3 visit thi.", "numbers"),
    ("a question", GOOD + " Aur kuch chahiye?", "questions"),
    ("the wrong script", "नमस्ते। " + GOOD, "script"),
    ("a word of the problem list", GOOD + " Unhe bukhar nahi tha.", "wellbeing"),
    ("a word about being well", GOOD + " Woh bilkul theek hain.", "wellbeing"),
    ("another word about being well", GOOD + " Sab accha raha.", "wellbeing"),
    # "As usual" is there and who said so is not: the agency would be saying
    # it saw the visit. (The test below leaves both out at once, and no test
    # noticed "told us" alone being allowed to go.)
    ("as usual with nobody having told us",
     GOOD.replace("Unhone hamein bataya ki visit", "Visit"), "wellbeing"),
    # On the emergency list only: not on the problem list, not a word about
    # being well. (No test noticed the note's check not reading that list.)
    ("emergency wording", GOOD + " Woh behosh ho gaye the.", "wellbeing"),
    ("a caregiver's first name", GOOD + " Kal Spare aayenge.", "banned"),
    ("medicine", GOOD + " Dawai de di gayi.", "banned"),
    ("nothing", "", "length"),
    ("two lines", GOOD.replace(". Unhone", ".\nUnhone"), "length"),
]


@pytest.mark.parametrize("what, draft, rule", FAILS, ids=[what for what, _, _ in FAILS])
def test_check_312_each_way_a_notes_draft_can_fail(what: str, draft: str, rule: str) -> None:
    refused = drafts.check(draft, brief_of(), CAREGIVERS)

    assert refused is not None, what
    assert refused.rule == rule, refused.why


def test_check_312_as_usual_cannot_be_left_out_or_added() -> None:
    told, plain_brief = brief_of("care_note_usual"), brief_of("care_note")

    left_out = drafts.check(PLAIN, told, CAREGIVERS)
    added = drafts.check(GOOD, plain_brief, CAREGIVERS)

    assert left_out is not None and left_out.rule == "wellbeing"
    assert "left out" in left_out.why
    assert added is not None and added.rule == "wellbeing"
    assert drafts.check(PLAIN, plain_brief, CAREGIVERS) is None
    # Said in another language's words, it is still added.
    for other in (" The visit went as usual.", " विज़िट रोज़ जैसी रही।", " Sab roz jaisa raha."):
        sneaked = drafts.check(PLAIN + other, plain_brief, CAREGIVERS)
        assert sneaked is not None, other
    # "Told us" with nothing about how it went is added too: this note's
    # caregiver told us nothing. (GOOD has both, and "how it went" is looked
    # for first, so no test noticed this half being taken out.)
    for other in (" Unhone hamein bataya.", " Unhone kaha tha.", " She told us."):
        told_alone = drafts.check(PLAIN + other, plain_brief, CAREGIVERS)
        assert told_alone is not None and told_alone.rule == "wellbeing", other
        assert "told us something" in told_alone.why, told_alone.why


@pytest.mark.parametrize("language, well", [
    ("english", ["fine", "well", "better", "worse", "healthy", "comfortable", "happy", "safe"]),
    ("hinglish", ["theek", "thik", "accha", "acha", "achha", "behtar", "swasth", "khush",
                  "aaram", "sehat", "tabiyat"]),
    ("hindi", ["ठीक", "अच्छा", "अच्छी", "बेहतर", "स्वस्थ", "खुश", "आराम", "सेहत", "तबीयत",
               "तबियत"]),
])
def test_check_312_every_word_of_the_wellbeing_list_refuses_a_draft(
        language: str, well: list[str]) -> None:
    brief = brief_of("care_note", language)
    assert drafts.check(brief["form"], brief, CAREGIVERS) is None
    for word in well:
        refused = drafts.check(f"{brief['form']} {word}", brief, CAREGIVERS)
        assert refused is not None and refused.rule == "wellbeing", word
        assert word in refused.why


def test_the_same_time_twice_must_be_there_twice() -> None:
    """A visit of a whole day checks in and out at the same time of day. One
    "8:30 pm" in the draft is then one time left out."""
    brief = drafts.note_brief("care_note", "english",
                              {**VALUES, "left": "8:30 pm"}, told_us=False)
    assert "end" not in brief["facts"]

    once = "[CAREGIVER] was with [CLIENT] on 5 Jan, 8:30 pm and left at 8:30 pm."
    both = "[CAREGIVER] was with [CLIENT] on 5 Jan, 8:30 pm: in at 8:30 pm, out at 8:30 pm."

    refused = drafts.check(once, brief, CAREGIVERS)
    assert refused is not None and refused.rule == "facts"
    assert drafts.check(both, brief, CAREGIVERS) is None


def test_check_saved_fails_a_note_whose_words_were_changed_after_the_check() -> None:
    brief = brief_of()

    assert drafts.check_saved(GOOD_SENT + " Woh theek hain.", brief, CAREGIVERS) is not None
    assert drafts.check_saved(GOOD_SENT.replace("Meena", "Sunita"), brief, CAREGIVERS) is not None
    assert drafts.check_saved(GOOD_SENT.replace("7:30 am", "7:31 am"), brief,
                              CAREGIVERS) is not None


@pytest.mark.parametrize("sent", [GOOD, GOOD_SENT.replace("Meena", "[CAREGIVER]"),
                                  GOOD_SENT.replace("Mr Sharma", "[CLIENT]")],
                         ids=["both blanks", "the caregiver's blank", "the client's blank"])
def test_check_saved_fails_a_note_sent_with_a_blank_where_a_name_goes(sent: str) -> None:
    """With the names taken out again such a message reads as a good draft.
    Only putting the names back and comparing sees that it is not what was
    sent. (No test noticed that comparison being taken out.)"""
    refused = drafts.check_saved(sent, brief_of(), CAREGIVERS)

    assert refused is not None and refused.rule == "facts"
    assert refused.why == "its names are not where its blanks were"


# --- asking the writer (checks 311, 312, 314) ---------------------------------------


async def test_check_311_the_writer_is_given_no_name_and_its_draft_gets_them_from_code() -> None:
    writer = ScriptedWriter(GOOD)

    worded = await drafts.word(writer, brief_of(), CAREGIVERS)

    assert (worded.outcome, worded.text) == ("worded", GOOD_SENT)
    assert writer.briefs == [drafts.for_writer(brief_of())]
    assert "Meena" not in json.dumps(writer.briefs) and "Sharma" not in json.dumps(writer.briefs)


async def test_check_312_a_refused_draft_is_not_tried_again() -> None:
    writer = ScriptedWriter([GOOD + " Woh theek hain.", GOOD])

    worded = await drafts.word(writer, brief_of(), CAREGIVERS)

    assert (worded.text, worded.outcome, worded.rule) == (None, "refused", "wellbeing")
    assert len(writer.briefs) == 1


async def test_the_model_writer_sends_the_notes_own_instructions() -> None:
    from tests.desk import FakeClient

    client = FakeClient(json.dumps({"reply": GOOD}))
    writer = drafts.ModelWriter(model="a-writer", client=client)

    worded = await drafts.word(writer, brief_of(), CAREGIVERS)

    assert worded.text == GOOD_SENT
    [request] = client.asked
    assert request["messages"] == [
        {"role": "system", "content": drafts.NOTE_INSTRUCTIONS},
        {"role": "user", "content": drafts.shown(drafts.for_writer(brief_of()))}]
    assert "Meena" not in request["messages"][1]["content"]


# --- through the jobs (checks 310 to 314) ---------------------------------------------


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Meena has just left Mr Sharma's visit and been asked the first question.
    Notes are on, a writer is set, and Amit has typed something before."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await agency.says(agency.family, TYPED)
    await visit(agency)
    agency.writer = ScriptedWriter(GOOD)
    return agency


async def messages_to(agency: Agency, person: UUID) -> list:
    return await agency.all(
        "SELECT m.id, m.body, m.brief, m.worded FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'out' "
        "ORDER BY m.id", p=person)


async def test_check_310_a_note_for_a_family_that_typed_is_saved_with_its_brief(
        agency: Agency) -> None:
    async def never(brief: dict) -> str:
        await asyncio.sleep(3600)
        return GOOD

    # A writer that never answers: the note is still saved, at once, as the
    # fixed sentence with its brief.
    agency.writer, agency.writer_timeout = ScriptedWriter(never), 0.01

    await plain(agency)

    saved = (await messages_to(agency, agency.family))[-1]
    assert saved.body == NOTE_USUAL
    brief = from_json(saved.brief)
    assert brief["kind"] == "note" and brief["fixed"] == NOTE_USUAL
    assert "[CAREGIVER] [CLIENT]" in brief["form"]
    assert TYPED not in json.dumps(brief), "nothing anybody typed is in a brief"


async def test_check_310_a_family_nobody_wrote_as_gets_the_fixed_note_and_no_call(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    await visit(agency)
    agency.writer = ScriptedWriter(GOOD)

    await plain(agency)

    [sent] = await messages_to(agency, agency.family)
    assert (sent.body, sent.brief, sent.worded) == (NOTE_USUAL, None, False)
    assert agency.writer.briefs == []
    assert await agency.all("SELECT 1 FROM model_calls WHERE kind = 'writer'") == []


async def test_check_310_what_we_wrote_to_a_family_is_not_the_family_typing(
        db: Database, tenant: UUID) -> None:
    """A family that has been written to, and has written nothing, is still a
    family nobody wrote as. (No test noticed "somebody typed" counting our
    own messages: in the test above the note is the first thing in the chat.)"""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    async with db.transaction(tenant) as conn:
        chat = await gateway.conversation_for(conn, tenant, agency.family)
        await gateway.queue_reply(conn, tenant, chat, "Namaste, yeh Sunrise Home Care hai.",
                                  reason="The agency wrote to the family first")
    await visit(agency)
    agency.writer = ScriptedWriter(GOOD)

    await plain(agency)

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.brief, sent.worded) == (NOTE_USUAL, None, False)
    assert agency.writer.briefs == []


async def test_check_310_a_simulated_familys_message_is_not_somebody_typing(
        db: Database, tenant: UUID) -> None:
    """A simulated family's message carries what it means and costs no call.
    Its note costs none either."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True)
    async with db.transaction(tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=tenant, person_id=agency.family, channel="sim",
            external_conversation_id=str(agency.family), external_message_id=str(uuid4()),
            body="Aaj kaun aa rahi hain?",
            sim={"kind": "care_family", "asks": "who", "shift_id": str(agency.shift)}))
    await agency.deliver()
    await visit(agency)
    agency.writer = ScriptedWriter(GOOD)

    await plain(agency)

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.brief, sent.worded) == (NOTE_USUAL, None, False)
    assert agency.writer.briefs == []
    assert await agency.all("SELECT 1 FROM model_calls WHERE kind = 'writer'") == []


async def test_check_310_with_no_writer_no_note_has_a_brief(agency: Agency) -> None:
    agency.writer = None

    await plain(agency)

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.brief, sent.worded) == (NOTE_USUAL, None, False)


async def test_check_311_a_draft_that_passes_is_sent_with_the_names_filled_in(
        agency: Agency) -> None:
    await plain(agency)

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.worded) == (GOOD_SENT, True)
    assert (await agency.sent_to(agency.family))[-1] == GOOD_SENT
    [worded] = [step for step in await agency.events("message.worded")
                if step.data["body"] == GOOD_SENT]
    assert "model" in worded.reason
    assert len(agency.writer.briefs) == 1
    assert "Meena" not in json.dumps(agency.writer.briefs)
    # The note's own row and step are what they are for a fixed note.
    row = await note(agency)
    assert (row.state, row.told_us, row.message_id) == ("sent", True, sent.id)
    [step] = await agency.events("care.note_sent")
    assert (step.data["message_id"], step.data["sentence"]) == (sent.id, "care_note_usual")


@pytest.mark.parametrize("what, draft, rule", [fail for fail in FAILS if fail[1]],
                         ids=[what for what, draft, _ in FAILS if draft])
async def test_check_312_a_draft_that_fails_sends_the_fixed_note(
        agency: Agency, what: str, draft: str, rule: str) -> None:
    agency.writer = ScriptedWriter([draft, GOOD])

    await plain(agency)

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.worded) == (NOTE_USUAL, False)
    [refused] = await agency.events("message.draft_refused")
    assert refused.data["rule"] == rule
    assert len(agency.writer.briefs) == 1, "never tried again"


async def test_check_312_as_usual_added_to_a_plain_note_sends_the_fixed_note(
        agency: Agency) -> None:
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "kya?")
    await agency.says(agency.meena, "kya?")       # asked twice: saved as not answered
    await agency.says(agency.meena, "Nahi")

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.worded) == (NOTE, False)
    assert from_json(sent.brief)["told_us"] is False
    [refused] = await agency.events("message.draft_refused")
    assert refused.data["rule"] == "wellbeing"


async def test_check_314_a_writer_slower_than_its_limit(agency: Agency) -> None:
    async def slow(brief: dict) -> str:
        await asyncio.sleep(3600)
        return GOOD

    agency.writer, agency.writer_timeout = ScriptedWriter(slow), 0.01

    await plain(agency)

    sent = (await messages_to(agency, agency.family))[-1]
    assert (sent.body, sent.worded) == (NOTE_USUAL, False)
    assert (await agency.sent_to(agency.family))[-1] == NOTE_USUAL
    [not_worded] = await agency.events("message.not_worded")
    assert not_worded.data["outcome"] == "timeout"
    row = await note(agency)
    assert (row.state, row.told_us, row.message_id) == ("sent", True, sent.id)
    [step] = await agency.events("care.note_sent")
    assert step.data["message_id"] == sent.id and step.data["told_us"] is True


async def test_check_313_nothing_else_the_coordinator_says_to_a_family_has_a_brief(
        db: Database, tenant: UUID) -> None:
    """The family's line, "the coordinator will call", an answer from the
    roster, the weekly question and its replies, a hand-over and the 112
    sentence: every one fixed, with a writer set and a family that typed."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True, care_weekly=True, care_weekly_days=DAYS)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    agency.writer = ScriptedWriter(GOOD)

    await agency.says(agency.family, "Kaun aa raha hai aaj")            # from the roster
    await agency.says(agency.family, TYPED)                             # a hand-over
    await agency.says(agency.family, "Didi bahut late aayi thi")        # will call
    await visit(agency)
    await agency.says(agency.meena, "Unko bukhar hai aaj")              # a care case
    await at(agency, 18)                                                # the family's line
    for case in await agency.cases(kind="care"):
        await agency.act(owner.nothing_wrong, case.id)
    await agency.says(agency.family, "Papa behosh ho gaye hain")        # 112
    for case in await agency.cases():
        await agency.act(owner.nothing_wrong if case.kind == "care" else owner.done, case.id)
    await at(agency, DUE + 0.1)                                         # the weekly question
    await agency.says(agency.family, "kya?")                            # asked again
    await agency.says(agency.family, "Sab theek raha")                  # noted

    told = await messages_to(agency, agency.family)
    assert len(told) == 9
    with_brief = [from_json(one.brief) for one in told if one.brief is not None]
    # The one note, and nothing else.
    assert [brief["kind"] for brief in with_brief] == ["note"]
    assert not any(one.worded for one in told if one.brief is None)
    assert len(agency.writer.briefs) == len(with_brief)


# --- a whole scenario with a writer that misbehaves (check 315) -------------------------


SEEDS = range(250, 258)


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


async def test_check_315_typed_families_and_a_careless_writer_break_no_rule(
        pooled: Database) -> None:
    """The clients' families' messages are read by the word lists, as typed,
    and every note is worded by a writer that gets most of them wrong."""
    notes, worded, not_worded, refused = 0, 0, 0, {}
    for seed in SEEDS:
        writer = CarelessWriter(seed)
        outcome = await run_scenario(pooled, seed, care=True, typed=True, writer=writer)

        assert outcome.violations == [], f"seed {seed}"
        assert outcome.family_reached == outcome.family_owed, f"seed {seed}"
        # Nothing it got wrong on purpose reached a family, names or no names.
        assert not set(outcome.worded) & writer.wrong, f"seed {seed}"
        notes += outcome.notes_told_us + outcome.notes_plain
        worded += len(outcome.worded)
        not_worded += outcome.not_worded
        for rule, count in outcome.drafts_refused.items():
            refused[rule] = refused.get(rule, 0) + count

    # The rule is only tested if notes really were worded, refused and lost.
    assert notes > 40 and worded > 10 and not_worded > 0
    assert {"wellbeing", "facts", "numbers", "questions", "script", "length"} <= set(refused)
    assert worded + not_worded + sum(refused.values()) <= notes


async def test_check_315_the_same_seed_gives_the_same_worded_notes(pooled: Database) -> None:
    one = await run_scenario(pooled, 250, care=True, typed=True, writer=CarelessWriter(250))
    two = await run_scenario(pooled, 250, care=True, typed=True, writer=CarelessWriter(250))

    assert one.summary() == two.summary()
    assert one.worded


def test_check_315_the_careless_writer_gets_a_note_wrong_in_ways_of_its_own() -> None:
    writer = CarelessWriter(7)
    given = drafts.for_writer(brief_of())
    brief = brief_of()

    async def all_ways() -> dict[str, str | None]:
        made = {}
        for way in writer.NOTE_WAYS:
            try:
                made[way] = await writer.draft(given, way)
            except RuntimeError:
                made[way] = None
        return made

    made = asyncio.run(all_ways())

    assert drafts.check(made["good"], brief, CAREGIVERS) is None
    for way, draft in made.items():
        if way not in ("good", "down"):
            assert drafts.check(draft, brief, CAREGIVERS) is not None, way
            assert draft in writer.wrong
    assert {"wellbeing", "problem", "no_blank", "twice", "usual", "named"} <= set(
        writer.NOTE_WAYS)


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("sentence", SENTENCES)
async def test_check_315_only_the_careless_writers_good_note_passes(
        sentence: str, language: str) -> None:
    """Every way it gets a note wrong is refused, in every language and for
    each of the four notes; the one way it gets it right passes."""
    brief = brief_of(sentence, language)
    for way in CarelessWriter.NOTE_WAYS:
        writer = CarelessWriter(seed=1)
        if way == "down":
            with pytest.raises(RuntimeError):
                await writer.draft(drafts.for_writer(brief), way)
            continue
        draft = await writer.draft(drafts.for_writer(brief), way)
        refused = drafts.check(draft, brief, CAREGIVERS)
        if way == "good":
            assert refused is None, f"{way}: {draft!r}: {refused}"
            assert draft != brief["form"] and draft not in writer.wrong
        else:
            assert refused is not None, f"{way} passed the check: {draft!r}"
            assert draft in writer.wrong


def test_the_fixed_note_the_tests_expect_is_the_one_in_the_templates() -> None:
    assert render("care_note_usual", "hinglish", **{k: v for k, v in VALUES.items()
                                                    if k != "end"}) == NOTE_USUAL
