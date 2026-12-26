"""Spec 011, section 3.6: a model reads a report answer and a family's
message. Checks 299 to 307 and 309.

Code's own reading is always made. A model's reading is held beside it, and
where the two disagree the one that sends more to a person wins (rule 70).
The reader here is a stand-in that answers as each test tells it.
"""

import json
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from kinshift import care_family, care_reading, care_weekly, coordinator, llm, owner, spend
from kinshift import db as database
from kinshift.care_family import Visit, Weekly, family_move
from kinshift.care_reading import FamilyRead
from kinshift.config import Settings
from kinshift.coordinator import NOTHING, allows_plain, combine, read_answer
from kinshift.db import Database
from kinshift.llm import ModelCareReader, RuleBasedReader, ScriptedCareReader
from kinshift.reports import NO, WRITTEN, YES, Report
from tests.agency import Agency
from tests.care import (
    ADDED,
    MORE,
    RAISED,
    START,
    TASKS,
    USUAL_AGAIN,
    at,
    care_agency,
    settings,
    visit,
)
from tests.desk import FakeClient, NotJson, TooMany
from tests.test_care_api import _client
from tests.test_weekly_question import ASKED, DAYS, DUE, NOTED, OTHER, TOLD, WILL_REPLY, WORDS

# What code's counting makes of each, with no model (section 3.5 of spec 010).
PLAIN_YES = "Haan"
PLAIN_NO = "Nahi"
EMPTY = "kya?"
SHORT = "accha tha"
OWN = "Sab kaam ho gaya tha aaj subah"
TWELVE = "Aaj unhone khana poora khaya aur shaam ko thodi der bahar baithe"
THIRTEEN = TWELVE + " the"
BUT = "Sab ho gaya lekin der hui"
# On the coordinator's problem list, and not on the emergency list.
FEVER = "Unko bukhar hai aaj"
# Nine words code cannot place, and words about tomorrow's shift. Together
# they are thirteen.
NINE = "Sab kaam ho gaya tha aaj subah jaldi hi"
CANNOT_COME = "Kal nahi aa paungi"


def says(answer: str | None) -> str:
    return json.dumps({"answer": answer})


# --- the table, with no database (check 301) --------------------------------------


@pytest.mark.parametrize("said, code", [
    (PLAIN_YES, YES), (PLAIN_NO, NO), (EMPTY, NOTHING), (SHORT, NOTHING), (OWN, WRITTEN),
    (TWELVE, WRITTEN), (THIRTEEN, WRITTEN), (BUT, WRITTEN),
])
def test_what_code_alone_makes_of_the_replies_used_here(said: str, code: str) -> None:
    assert read_answer(said) == code


@pytest.mark.parametrize("said, model, reading", [
    # A plain yes.
    (PLAIN_YES, YES, YES), (PLAIN_YES, NO, WRITTEN), (PLAIN_YES, WRITTEN, WRITTEN),
    (PLAIN_YES, NOTHING, YES), (PLAIN_YES, None, YES),
    # A plain no.
    (PLAIN_NO, YES, WRITTEN), (PLAIN_NO, NO, NO), (PLAIN_NO, WRITTEN, WRITTEN),
    (PLAIN_NO, NOTHING, NO), (PLAIN_NO, None, NO),
    # Nothing in it.
    (EMPTY, YES, YES), (EMPTY, NO, NO), (EMPTY, WRITTEN, WRITTEN), (EMPTY, NOTHING, NOTHING),
    (EMPTY, None, NOTHING), (SHORT, YES, YES),
    # Their own words.
    (OWN, YES, YES), (OWN, NO, NO), (OWN, WRITTEN, WRITTEN), (OWN, NOTHING, WRITTEN),
    (OWN, None, WRITTEN),
])
def test_check_301_the_table_cell_by_cell(said: str, model: str | None, reading: str) -> None:
    assert combine(read_answer(said), model, said) == reading


@pytest.mark.parametrize("said, allowed", [
    (TWELVE, True), (THIRTEEN, False), (BUT, False), ("Haan par", False), (OWN, True),
])
def test_check_302_code_allows_twelve_words_and_no_but_word(said: str, allowed: bool) -> None:
    assert allows_plain(said) is allowed
    for model in (YES, NO):
        assert combine(read_answer(said), model, said) == (model if allowed else WRITTEN)


def test_check_302_a_but_word_alone_is_never_made_a_plain_answer() -> None:
    """Code says "par" has nothing in it. A model's yes for it is not a yes:
    a person reads it."""
    assert read_answer("par") == NOTHING
    assert combine(NOTHING, YES, "par") == WRITTEN
    assert combine(NOTHING, None, "par") == NOTHING


# --- what the reader is shown, and what is kept of its answer (checks 304, 306) -----


async def test_check_306_the_reader_is_shown_the_question_by_its_kind_and_the_messages() -> None:
    reader = ScriptedCareReader(report=says("yes"))

    reading = await care_reading.report_answer(
        reader, ["Unka number 98765 43210 diary mein likha tha", "sab ho gaya"], "tasks")

    assert reading == YES
    [(kind, messages, asked)] = reader.calls
    assert (kind, asked) == ("report", "tasks")
    assert messages == ["Unka number [number] diary mein likha tha", "sab ho gaya"]
    shown = llm.report_prompt(messages, asked)
    assert shown == ("Question asked: whether everything on the family's list was done\n\n"
                     "New messages:\n- Unka number [number] diary mein likha tha\n- sab ho gaya")


def test_check_306_each_question_has_its_kind_and_the_instructions_name_all_three() -> None:
    assert set(llm.REPORT_ASKED) == {"usual", "tasks", "more"}
    for kind in llm.REPORT_ASKED.values():
        assert f'"{kind}"' in llm.REPORT_INSTRUCTIONS
    for word in care_reading.ABOUT + care_reading.WEEKLY:
        assert f'"{word}"' in llm.FAMILY_INSTRUCTIONS


async def test_check_306_a_familys_reader_is_told_only_whether_the_weekly_question_was_last() \
        -> None:
    reader = ScriptedCareReader(family='{"about": "other", "weekly": "fine"}')

    read = await care_reading.familys_message(reader, ["Call me on 9876543210"], True)

    assert read == FamilyRead("other", "fine")
    [(kind, messages, after)] = reader.calls
    assert (kind, messages, after) == ("family", ["Call me on [number]"], True)
    assert llm.family_prompt(messages, True) == (
        "The weekly question was the last thing the agency said: yes\n\n"
        "New messages:\n- Call me on [number]")
    assert llm.family_prompt(messages, False).startswith(
        "The weekly question was the last thing the agency said: no\n")


@pytest.mark.parametrize("wrote, reading", [
    ('{"answer": "yes"}', YES), ('{"answer": "no"}', NO), ('{"answer": "words"}', WRITTEN),
    ('{"answer": "nothing"}', NOTHING),
    # A model can be right and still not fit the form exactly.
    ('{"answer": " Yes "}', YES),
    # Not on the form, not JSON, a refusal in plain words: no reading at all.
    ('{"answer": "maybe"}', None), ('{"answer": 1}', None), ('{"reply": "yes"}', None),
    ("[]", None), ('"yes"', None), ("yes", None), ("", None),
    ("I'm sorry, but I can't help with that.", None),
])
async def test_check_304_only_an_answer_on_the_form_is_a_reading(
        wrote: str, reading: str | None) -> None:
    assert await care_reading.report_answer(ScriptedCareReader(report=wrote), [OWN],
                                            "usual") == reading


@pytest.mark.parametrize("wrote, after, read", [
    ('{"about": "arrived"}', False, FamilyRead("arrived")),
    ('{"about": "Complaint", "weekly": "words"}', True, FamilyRead("complaint", "words")),
    # The weekly field counts only when the reader was asked for it.
    ('{"about": "other", "weekly": "fine"}', False, FamilyRead("other")),
    # Each field is kept or dropped by itself.
    ('{"about": "praise", "weekly": "fine"}', True, FamilyRead(None, "fine")),
    ('{"about": "money", "weekly": "good"}', True, FamilyRead("money")),
    ('{"about": ["money"]}', True, FamilyRead()),
    ("no thanks", True, FamilyRead()), ("[]", True, FamilyRead()),
])
async def test_check_304_a_familys_form_is_kept_field_by_field(
        wrote: str, after: bool, read: FamilyRead) -> None:
    assert await care_reading.familys_message(ScriptedCareReader(family=wrote),
                                              ["Namaste"], after) == read


async def test_a_reader_is_never_asked_with_a_transaction_open(db: Database, tenant: UUID) -> None:
    reader = ScriptedCareReader(report=says("yes"), family="{}")
    async with db.transaction(tenant):
        with pytest.raises(RuntimeError, match="transaction"):
            await care_reading.report_answer(reader, [OWN], "usual")
        with pytest.raises(RuntimeError, match="transaction"):
            await care_reading.familys_message(reader, [OWN], False)
    assert reader.calls == []


async def test_a_refusal_the_provider_keeps_back_is_no_reading() -> None:
    """Asked for JSON, a model may refuse in plain words, and the provider
    turns that into an error. It is still an answer: one with no form in it."""
    def refuse(request):
        raise NotJson()

    reader = ModelCareReader(model="a-care-model", client=FakeClient(refuse))

    with llm.collecting() as calls:
        assert await care_reading.report_answer(reader, [OWN], "usual") is None
        assert await care_reading.familys_message(reader, [OWN], True) == FamilyRead()
    assert [(call.kind, call.model, call.outcome) for call in calls] == [
        ("reader", "a-care-model", "not json")] * 2


async def test_the_model_reader_sends_its_instructions_and_what_is_shown() -> None:
    client = FakeClient(says("words"))
    reader = ModelCareReader(model="a-care-model", client=client)

    assert await care_reading.report_answer(reader, [OWN], "more") == WRITTEN
    await care_reading.familys_message(reader, [OWN], False)

    first, second = client.asked
    assert first["model"] == "a-care-model"
    assert first["messages"] == [
        {"role": "system", "content": llm.REPORT_INSTRUCTIONS},
        {"role": "user", "content": llm.report_prompt([OWN], "more")}]
    assert second["messages"] == [
        {"role": "system", "content": llm.FAMILY_INSTRUCTIONS},
        {"role": "user", "content": llm.family_prompt([OWN], False)}]


# --- the setting (checks 299 and 309) ---------------------------------------------


def test_check_299_a_key_alone_turns_no_care_reader_on() -> None:
    keyed = dict(llm_api_key="not-a-real-key", llm_model="a-model")

    assert llm.care_reader_from_settings(Settings()) is None
    assert llm.care_reader_from_settings(Settings(**keyed)) is None
    assert llm.care_reader_from_settings(Settings(llm_care_model="a-care-model")) is None, \
        "a model's name with no key reads nothing"
    reader = llm.care_reader_from_settings(Settings(**keyed, llm_care_model="a-care-model"))
    assert isinstance(reader, ModelCareReader) and reader.model == "a-care-model"


async def test_check_309_reading_says_who_reads_reports_and_families_by_the_care_setting_alone(
        db: Database) -> None:
    keyed = dict(llm_api_key="not-a-real-key", llm_model="a-model")
    async with _client(db, **keyed) as without:
        key_only = (await without.get("/api/reading")).json()
    async with _client(db, **keyed, llm_care_model="a-care-model") as with_it:
        both = (await with_it.get("/api/reading")).json()
    async with _client(db, llm_care_model="a-care-model") as no_key:
        name_only = (await no_key.get("/api/reading")).json()

    for reading in (key_only, name_only):
        assert (reading["report_reader"], reading["care_family_reader"]) == ("keywords",) * 2
    assert (both["report_reader"], both["care_family_reader"]) == ("model", "model")
    assert key_only["reader"] == both["reader"] == "model"


# --- a report answer, through the read job (checks 299, 300, 303, 305) ---------------


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Meena has just finished her visit and been asked the first question.
    A model reads reports, and here it calls everything a plain yes."""
    agency = await care_agency(db, tenant)
    await visit(agency)
    agency.reader.calls.clear()
    agency.care = ScriptedCareReader(report=says("yes"), family='{"about": "other"}')
    agency.counted_before = await counted(agency)
    return agency


async def new_for(agency: Agency, person: UUID, *bodies: str) -> list[str]:
    before = len(await agency.sent_to(person))
    await agency.says(person, *bodies)
    return (await agency.sent_to(person))[before:]


async def counted(agency: Agency) -> int:
    """Model calls counted against this agency since its fixture was made.
    (The visit itself asked the stand-in for the shift reader three times.)"""
    row = await agency.one("SELECT model_calls FROM tenants WHERE id = :t", t=agency.tenant)
    return row.model_calls - getattr(agency, "counted_before", 0)


async def read_jobs(agency: Agency) -> list[tuple[str, int]]:
    """Each job that read a chat: how it ended, and how often it was tried."""
    rows = await agency.all("SELECT status, attempts FROM jobs WHERE kind = 'read_conversation' "
                            "ORDER BY id")
    return [(row.status, row.attempts) for row in rows]


async def saved(agency: Agency) -> dict[str, str]:
    rows = await agency.all("SELECT question, answer FROM shift_report_answers")
    return {row.question: row.answer for row in rows}


async def test_check_299_with_no_care_reader_a_typed_answer_is_read_by_code(
        agency: Agency) -> None:
    agency.care = None

    assert await new_for(agency, agency.meena, OWN) == [RAISED]

    assert await counted(agency) == 0
    assert await agency.all("SELECT 1 FROM model_calls") == []


async def test_check_300_a_typed_answer_no_list_caught_is_read_once_before_any_lock(
        agency: Agency) -> None:
    open_when_asked = []

    def answer(messages: list[str], asked: str) -> str:
        open_when_asked.append(database.in_transaction())
        return says("yes")

    agency.care = ScriptedCareReader(report=answer)

    assert await new_for(agency, agency.meena, OWN) == [TASKS], \
        "seven words the model calls a yes: saved as a plain yes, and on to the next question"

    assert agency.care.calls == [("report", [OWN], "usual")]
    assert open_when_asked == [False]
    assert await saved(agency) == {"usual": "yes"}
    assert await counted(agency) == 1
    assert await agency.cases(kind="care") == []
    [read] = [step for step in await agency.events("conversation.read")
              if step.data.get("by") == "coordinator"]
    assert (read.data["code"], read.data["model"]) == ("written", "yes")


async def test_check_300_the_call_is_counted_against_both_caps_and_recorded_with_no_text(
        agency: Agency) -> None:
    client = FakeClient(says("yes"))
    agency.care = ModelCareReader(model="a-care-model", client=client)
    agency.budget = spend.Budget(daily_cap=5)

    await agency.says(agency.meena, OWN)

    assert len(client.asked) == 1
    assert await counted(agency) == 1 and agency.budget._used == 1
    [call] = await agency.all("SELECT * FROM model_calls")
    assert (call.kind, call.model, call.outcome) == ("reader", "a-care-model", "ok")
    assert (call.tokens_in, call.tokens_out) == (321, 45)
    assert not any(isinstance(value, str) and "kaam" in value for value in call._mapping.values())


async def test_the_model_can_turn_a_short_yes_into_something_a_person_reads(
        agency: Agency) -> None:
    agency.care = ScriptedCareReader(report=says("words"))

    assert await new_for(agency, agency.meena, "Haan thoda sa") == [RAISED]

    [case] = await agency.cases(kind="care")
    assert case.notes[0]["messages"] == ["Haan thoda sa"]
    assert await saved(agency) == {"usual": "written"}


async def test_the_model_can_settle_a_reply_too_short_for_the_lists(agency: Agency) -> None:
    assert await new_for(agency, agency.meena, SHORT) == [TASKS]
    assert await saved(agency) == {"usual": "yes"}


async def test_check_302_a_models_yes_for_thirteen_words_reaches_a_person(agency: Agency) -> None:
    assert await new_for(agency, agency.meena, THIRTEEN) == [RAISED]

    assert len(agency.care.calls) == 1
    [case] = await agency.cases(kind="care")
    assert case.notes[0]["messages"] == [THIRTEEN]


async def test_check_302_a_models_yes_for_a_but_reaches_a_person(agency: Agency) -> None:
    assert await new_for(agency, agency.meena, BUT) == [RAISED]
    assert (await agency.cases(kind="care"))[0].notes[0]["messages"] == [BUT]


async def test_check_303_problem_wording_is_a_problem_and_the_reader_is_never_asked(
        agency: Agency) -> None:
    assert await new_for(agency, agency.meena, FEVER) == [RAISED]

    assert agency.care.calls == []
    assert await counted(agency) == 0
    [problem] = await agency.events("report.problem")
    assert problem.data["why"] == "problem"


async def test_check_300_emergency_wording_asks_nothing(agency: Agency) -> None:
    await agency.says(agency.meena, "Unko saans nahi aa rahi")

    assert agency.care.calls == []
    assert [step.data["why"] for step in await agency.events("report.problem")] == ["emergency"]


async def test_check_300_a_simulated_answer_asks_nothing(agency: Agency) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        from kinshift import gateway
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=agency.tenant, person_id=agency.meena, channel="sim",
            external_conversation_id=str(agency.meena), external_message_id=str(uuid4()),
            body=OWN, sim={"kind": "report", "answer": "yes"}))
    await agency.deliver()

    assert agency.care.calls == [] and await counted(agency) == 0
    assert await saved(agency) == {"usual": "yes"}


async def test_check_300_a_held_chat_asks_nothing(agency: Agency) -> None:
    await agency.act(owner.take_over, agency.meena)

    assert await new_for(agency, agency.meena, OWN) == []

    assert agency.care.calls == [] and await counted(agency) == 0


async def test_check_300_a_report_that_is_finished_asks_nothing(agency: Agency) -> None:
    agency.care = None
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "Nahi")
    assert (await agency.one("SELECT state FROM shift_reports")).state == "finished"
    agency.care = ScriptedCareReader(report=says("yes"))

    await agency.says(agency.meena, OWN)

    assert agency.care.calls == [] and await counted(agency) == 0


async def test_check_300_words_added_after_a_problem_ask_nothing(agency: Agency) -> None:
    await agency.says(agency.meena, FEVER)

    await agency.says(agency.meena, OWN)

    assert agency.care.calls == []
    [case] = await agency.cases(kind="care")
    assert [note["messages"] for note in case.notes] == [[FEVER], [OWN]]


async def test_a_reply_asked_a_second_time_is_read_again_and_each_asking_is_one_call(
        agency: Agency) -> None:
    agency.care = ScriptedCareReader(report=[says("nothing"), says("yes")])

    assert await new_for(agency, agency.meena, EMPTY) == [USUAL_AGAIN]
    assert await new_for(agency, agency.meena, SHORT) == [TASKS]

    assert [call[1:] for call in agency.care.calls] == [([EMPTY], "usual"), ([SHORT], "usual")]
    assert await counted(agency) == 2


async def test_the_reader_is_asked_about_the_question_that_is_open(agency: Agency) -> None:
    agency.care = ScriptedCareReader(report=[says("yes"), says("yes"), says("no")])

    assert await new_for(agency, agency.meena, OWN) == [TASKS]
    assert await new_for(agency, agency.meena, "Sab kaam poore kar diye the") == [MORE]
    await agency.says(agency.meena, "Aur batane ko kuch khaas hai hi kahan")

    assert [call[2] for call in agency.care.calls] == ["usual", "tasks", "more"]
    assert await saved(agency) == {"usual": "yes", "tasks": "yes", "more": "no"}
    assert (await agency.one("SELECT state FROM shift_reports")).state == "finished"


class Typed:
    def __init__(self, id: int, body: str, sim: dict | None = None) -> None:
        self.id, self.body, self.sim = id, body, sim


def test_which_report_replies_a_reader_may_be_given() -> None:
    """Typed words that no list caught, written while a question of the
    report is open. (No test noticed a reader being allowed a reply with no
    question open, or one that is only the shift monitor's.)"""
    def heard(*bodies: str, sim: dict | None = None, shift: bool = False):
        messages = [Typed(n, body, sim) for n, body in enumerate(bodies, 1)]
        turn = coordinator.Turn(ours=tuple(m.id for m in messages), shift_words=shift)
        return coordinator.hear(turn, messages, shift_handles=shift)

    asked = Report(state="open", asked="usual")
    assert heard(OWN).may_be_read(asked)
    assert heard(EMPTY).may_be_read(asked)
    assert heard(NINE, CANNOT_COME, shift=True).may_be_read(asked)

    assert not heard(FEVER).may_be_read(asked), "a list caught it"
    assert not heard("Unko saans nahi aa rahi").may_be_read(asked), "emergency wording"
    assert not heard("Haan", sim={"kind": "report", "answer": YES}).may_be_read(asked)
    assert not heard(CANNOT_COME, shift=True).may_be_read(asked), "only the shift monitor's"
    assert not heard(OWN).may_be_read(Report(state="open", asked=None)), "no question is open"
    assert not heard(OWN).may_be_read(Report(state="finished", asked=None))
    assert not heard(OWN).may_be_read(Report(state="problem", asked=None))


async def shared(db: Database, tenant: UUID) -> tuple[Agency, UUID]:
    """Meena has been asked the first question, and has a shift tomorrow that
    the keyword reader can cancel. A model reads reports and says yes."""
    agency = await care_agency(db, tenant)
    agency.reader = RuleBasedReader()
    await visit(agency)
    tomorrow = await agency.add_shift(START + timedelta(hours=30), agency.meena)
    agency.care = ScriptedCareReader(report=says("yes"))
    agency.counted_before = await counted(agency)
    return agency, tomorrow


async def test_check_300_a_reply_that_is_only_the_shift_monitors_asks_nothing(
        db: Database, tenant: UUID) -> None:
    """ "Kal nahi aa paungi" with a report's question open cancels tomorrow
    and leaves nothing for the report. A reader asked about it could call it
    a yes, and "the visit went as usual" would be saved for a cancellation."""
    agency, tomorrow = await shared(db, tenant)

    await agency.says(agency.meena, CANNOT_COME)

    assert (await agency.shift_row(tomorrow)).cancelled_by == agency.meena
    assert agency.care.calls == []
    assert await saved(agency) == {}
    assert await counted(agency) == 0


async def test_check_302_twelve_words_are_counted_on_the_reports_part_of_a_shared_batch(
        db: Database, tenant: UUID) -> None:
    """The model is shown both messages whole, thirteen words. What code
    allows is counted on what is left for the report: nine and "kal"."""
    agency, tomorrow = await shared(db, tenant)
    assert not allows_plain(f"{NINE} {CANNOT_COME}") and allows_plain(f"{NINE} kal")

    said = await new_for(agency, agency.meena, NINE, CANNOT_COME)

    assert (await agency.shift_row(tomorrow)).cancelled_by == agency.meena
    assert agency.care.calls == [("report", [NINE, CANNOT_COME], "usual")]
    assert await counted(agency) == 1
    assert await saved(agency) == {"usual": "yes"}
    assert said[-1] == TASKS
    assert await agency.cases(kind="care") == []


@pytest.mark.parametrize("wrote", ['{"answer": "perhaps"}', "not a form", "[]"])
async def test_check_304_with_no_reading_from_the_model_codes_reading_stands(
        agency: Agency, wrote: str) -> None:
    agency.care = ScriptedCareReader(report=wrote)

    assert await new_for(agency, agency.meena, OWN) == [RAISED], "their own words, to a person"
    assert await new_for(agency, agency.meena, PLAIN_YES) == [ADDED]

    assert len(agency.care.calls) == 1, "words added to the case are not read by a model"


async def test_check_305_at_a_cap_of_ours_the_lists_read_that_turn_at_once(agency: Agency) -> None:
    agency.budget = spend.Budget(daily_cap=0)

    assert await new_for(agency, agency.meena, OWN) == [RAISED]

    assert agency.care.calls == [] and await counted(agency) == 0
    [limit] = await agency.events("model.limit_reached")
    assert limit.data["cap"] == spend.SITE
    assert (await read_jobs(agency))[-1] == ("done", 1)


async def test_check_305_at_the_sandboxes_cap_the_lists_read(agency: Agency, db: Database) -> None:
    await settings(db, agency.tenant, model_call_cap=0)

    assert await new_for(agency, agency.meena, SHORT) == [USUAL_AGAIN]

    assert agency.care.calls == []
    assert [step.data["cap"] for step in await agency.events("model.limit_reached")] == [
        spend.SANDBOX]


async def test_check_305_a_providers_429_is_a_limit_and_the_job_is_not_tried_again(
        agency: Agency) -> None:
    asked = []

    def refuse(request):
        asked.append(request)
        raise TooMany()

    agency.care = ModelCareReader(model="a-care-model", client=FakeClient(refuse))

    assert await new_for(agency, agency.meena, OWN) == [RAISED]

    assert len(asked) == 1
    assert [step.data["cap"] for step in await agency.events("model.limit_reached")] == [
        spend.PROVIDER]
    [call] = await agency.all("SELECT kind, outcome FROM model_calls")
    assert (call.kind, call.outcome) == ("reader", "limit")
    assert (await read_jobs(agency))[-1] == ("done", 1), "a limit is not tried again"


async def test_check_305_any_other_failure_is_tried_again_and_then_the_chat_goes_to_the_owner(
        agency: Agency) -> None:
    def down(messages: list[str], asked: str) -> str:
        raise RuntimeError("the model is down")

    agency.care = ScriptedCareReader(report=down)

    await agency.say(agency.meena, OWN)
    for _ in range(8):                               # let every retry happen
        await agency.advance(120)
        await agency.worker().run_until_idle()

    assert len(agency.care.calls) == 5
    [case] = await agency.cases(kind="chat")
    assert case.person_id == agency.meena and "could not be read" in case.reason
    assert case.notes[0]["messages"] == [OWN]
    assert (await agency.sent_to(agency.meena))[-1] == WILL_REPLY


# --- a client's family, with no database (check 307) --------------------------------

BOOKED = Visit(uuid4(), "scheduled", START, uuid4(), "Meena")
SAME_NURSE = "Kal bhi wahi didi rahengi na"
ON_HER_PHONE = "Didi poore time phone par lagi rahi"
HOME_NOW = "Didi ghar par hain kya abhi"
WHO = "5 Jan, 8:30 pm se shuru hone wali visit ke liye Meena booked hain."
KAUN = "Kaun aa raha hai kal"
NO_TROUBLE = "Koi dikkat nahi hai sab accha chal raha"
LONG_FINE = ("Hum log kaafi khush hain is hafte ki dekhbhaal se aur didi bhi samay par "
             "aati rahi")


def made(body: str, about: str | None = None, weekly: str | None = None, *,
         last: bool | None = None, read: bool = True) -> tuple[str, str]:
    """The move for one message, with a model's reading beside code's."""
    question = None if last is None else Weekly(last=last, id=uuid4())
    move = family_move([body], clients=1, visit=BOOKED, weekly=question,
                       read=FamilyRead(about, weekly) if read else None)
    return move.kind, move.say


def test_what_code_alone_makes_of_the_family_messages_used_here() -> None:
    assert made(SAME_NURSE, read=False) == ("hand_over", "care_family_other")
    assert made(ON_HER_PHONE, read=False) == ("hand_over", "care_family_other")
    assert made(KAUN, read=False) == ("lookup", "care_who_booked")
    assert made(NO_TROUBLE, last=True, read=False) == ("words", "care_weekly_words")
    assert made("Sab theek raha", last=True, read=False) == ("fine", "care_weekly_noted")


def test_check_307_a_roster_answer_needs_the_model_and_code_to_agree() -> None:
    # The model's gain: a question no word list knew.
    assert made(SAME_NURSE, "who_or_when") == ("lookup", "care_who_booked")
    assert made(HOME_NOW, "arrived") == ("lookup", "care_not_arrived")
    assert made(KAUN, "who_or_when") == ("lookup", "care_who_booked")
    # The model alone: code finds a word about money in it.
    assert made("Kaun aayegi aur bill kitna hai", "who_or_when") == (
        "hand_over", "coordinator_will_reply")
    # Code alone: the model read something else in it.
    assert made(KAUN, "other") == ("hand_over", "coordinator_will_reply")
    assert made(KAUN, "change") == ("hand_over", "coordinator_will_reply")
    assert made("Pahunch gayi kya", "medical") == ("hand_over", "coordinator_will_reply")


def test_check_307_a_models_complaint_is_a_problem_as_rule_3() -> None:
    move = family_move([ON_HER_PHONE], clients=1, visit=BOOKED,
                       weekly=Weekly(last=True, id=uuid4()), read=FamilyRead("complaint", "fine"))

    assert (move.kind, move.say, move.weekly) == ("problem", "care_family_told", "problem")
    assert "complain" in move.reason


@pytest.mark.parametrize("about", ["change", "money", "medical"])
def test_check_307_what_a_model_calls_a_persons_business_is_handed_over(about: str) -> None:
    assert made(SAME_NURSE, about) == ("hand_over", "coordinator_will_reply")


def test_check_307_other_from_the_model_changes_nothing() -> None:
    assert made(SAME_NURSE, "other") == ("hand_over", "care_family_other")
    assert made(SAME_NURSE, None) == ("hand_over", "care_family_other")
    assert made("Kal ki visit cancel kar dijiye", "other") == (
        "hand_over", "coordinator_will_reply"), "code found a word about a change"


def test_check_307_nothing_a_model_says_undoes_what_a_list_found() -> None:
    for about in care_reading.ABOUT:
        assert made("Papa ko bukhar hai, kaun aa raha hai", about) == (
            "problem", "care_family_told")
        assert made("Papa ko saans nahi aa rahi", about) == ("emergency", "desk_emergency")


def test_check_307_a_models_fine_is_kept_only_if_code_allows_it() -> None:
    assert made(NO_TROUBLE, "other", "fine", last=True) == ("fine", "care_weekly_noted")
    assert made(LONG_FINE, "other", "fine", last=True) == ("words", "care_weekly_words")
    assert made("Sab accha hai lekin ek baat hai", "other", "fine", last=True) == (
        "words", "care_weekly_words")
    # A reply too short for the lists.
    assert made("chal raha", "other", last=True, read=False) == ("ask_again", "")
    assert made("chal raha", "other", "fine", last=True) == ("fine", "care_weekly_noted")


def test_check_307_where_the_two_disagree_about_a_fine_a_person_reads_it() -> None:
    assert made("Sab theek raha", "other", "words", last=True) == ("words", "care_weekly_words")
    # Nothing, or not on the form: code's own reading stands.
    assert made("Sab theek raha", "other", "nothing", last=True) == ("fine", "care_weekly_noted")
    assert made("Sab theek raha", "other", None, last=True) == ("fine", "care_weekly_noted")
    assert made(NO_TROUBLE, "other", "nothing", last=True) == ("words", "care_weekly_words")


def test_check_307_a_weekly_reading_counts_only_while_the_question_is_the_last_thing_said() \
        -> None:
    assert made(NO_TROUBLE, "other", "fine", last=False) == ("hand_over", "care_family_other")
    assert made(NO_TROUBLE, "other", "fine") == ("hand_over", "care_family_other")


def test_which_family_messages_a_reader_may_be_given() -> None:
    assert care_family.for_a_reader([SAME_NURSE])
    assert care_family.for_a_reader([KAUN])
    for caught in ("Thank you", "\U0001F64F", "Papa gir gaye", "Papa ko saans nahi aa rahi",
                   "Papa ko bukhar hai kal se", "Didi bahut late aayi thi"):
        assert not care_family.for_a_reader([caught]), caught


# --- a client's family, through the read job (checks 300, 305, 307) -------------------


@pytest.fixture
async def family(db: Database, tenant: UUID) -> Agency:
    """Meena is booked for Mr Sharma tonight. A model reads what Amit writes."""
    agency = await care_agency(db, tenant)
    agency.care = ScriptedCareReader(report=says("yes"), family='{"about": "who_or_when"}')
    agency.counted_before = await counted(agency)
    return agency


async def test_check_307_a_question_no_list_knew_is_answered_from_the_roster(
        family: Agency) -> None:
    open_when_asked = []

    def answer(messages: list[str], after_weekly: bool) -> str:
        open_when_asked.append(database.in_transaction())
        return '{"about": "who_or_when"}'

    family.care = ScriptedCareReader(family=answer)

    assert await new_for(family, family.family, SAME_NURSE) == [WHO]

    assert family.care.calls == [("family", [SAME_NURSE], False)]
    assert open_when_asked == [False]
    assert await counted(family) == 1
    assert await family.cases() == []
    [read] = await family.events("conversation.read")
    assert read.data["about"] == "who_or_when"


async def test_check_307_a_models_complaint_opens_the_care_case_with_their_words(
        family: Agency) -> None:
    await visit(family)
    family.care = ScriptedCareReader(family='{"about": "complaint"}')

    assert await new_for(family, family.family, ON_HER_PHONE) == [TOLD]

    [case] = await family.cases(kind="care")
    assert case.shift_id == family.shift and case.person_id == family.family
    assert case.notes[0]["messages"] == [ON_HER_PHONE]


async def test_check_307_with_no_care_reader_the_same_words_are_handed_over(
        family: Agency) -> None:
    family.care = None

    assert await new_for(family, family.family, SAME_NURSE) == [OTHER]
    assert await counted(family) == 0


@pytest.mark.parametrize("caught", ["Thank you", "Papa ko bukhar hai kal se",
                                    "Papa behosh ho gaye", "Didi bahut late aayi thi"])
async def test_check_307_an_acknowledgement_and_wording_on_a_list_ask_nothing(
        family: Agency, caught: str) -> None:
    await family.says(family.family, caught)

    assert family.care.calls == [] and await counted(family) == 0


async def test_check_300_a_familys_held_chat_and_a_simulated_family_ask_nothing(
        family: Agency) -> None:
    from kinshift import gateway

    async with family.db.transaction(family.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=family.tenant, person_id=family.family, channel="sim",
            external_conversation_id=str(family.family), external_message_id=str(uuid4()),
            body=SAME_NURSE, sim={"kind": "care_family", "asks": "other"}))
    await family.deliver()
    await family.act(owner.take_over, family.family)
    await family.says(family.family, SAME_NURSE)

    assert family.care.calls == [] and await counted(family) == 0


async def test_check_300_a_familys_chat_taken_over_before_it_is_read_asks_nothing(
        family: Agency) -> None:
    """The message arrives, the owner takes the chat, and only then is the
    message due to be read. The takeover has put it aside, so no reader is
    thought of and nothing is sent."""
    await family.say(family.family, SAME_NURSE)
    await family.act(owner.take_over, family.family)

    await family.deliver()

    assert family.care.calls == [] and await counted(family) == 0
    assert await family.sent_to(family.family) == []


async def test_check_300_a_chat_found_held_with_its_message_still_new_asks_nothing(
        family: Agency) -> None:
    """A takeover puts the unread messages aside, so in both tests above the
    read job finds nothing to read, and neither noticed the rule "never
    while the owner holds the chat" being taken out. The rule is for a
    takeover that lands between the job's two looks: it has read the message
    as new, and then reads the chat as held. That state is put here by hand."""
    await family.say(family.family, SAME_NURSE)
    await family.all("UPDATE conversations SET human_control = true WHERE person_id = :p "
                     "RETURNING id", p=family.family)

    await family.deliver()

    assert family.care.calls == [] and await counted(family) == 0
    assert await family.sent_to(family.family) == []


async def test_check_315_in_a_typed_scenario_a_simulated_familys_words_are_read(
        family: Agency) -> None:
    """With `sim_typed` a client's family's simulated message is read as if
    somebody typed it: what it carries is put aside, and its words go to the
    lists and to the care model. (No test noticed a client's family being
    left out of that: only the front desk's families were looked at.)"""
    from kinshift import gateway

    await settings(family.db, family.tenant, sim_typed=True)
    async with family.db.transaction(family.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=family.tenant, person_id=family.family, channel="sim",
            external_conversation_id=str(family.family), external_message_id=str(uuid4()),
            body=SAME_NURSE, sim={"kind": "care_family", "asks": "other"}))
    before = len(await family.sent_to(family.family))
    await family.deliver()

    assert family.care.calls == [("family", [SAME_NURSE], False)]
    assert (await family.sent_to(family.family))[before:] == [WHO]


async def test_check_299_a_care_reader_that_is_no_model_is_not_asked(family: Agency) -> None:
    """Only a model is asked beside the lists, and only a model is counted.
    A reader that says it is none would add nothing to them. (No test noticed
    one being asked: every scripted reader stands in for a model.)"""
    family.care.uses_model = False

    assert await new_for(family, family.family, SAME_NURSE) == [OTHER]
    assert family.care.calls == [] and await counted(family) == 0

    await visit(family)
    after_the_visit = await counted(family)     # the shift's own replies were read
    await family.says(family.meena, OWN)
    assert family.care.calls == [] and await counted(family) == after_the_visit
    assert await saved(family) == {"usual": "written"}


async def test_check_305_at_a_cap_a_familys_message_is_read_by_the_lists(family: Agency) -> None:
    family.budget = spend.Budget(daily_cap=0)

    assert await new_for(family, family.family, SAME_NURSE) == [OTHER]

    assert family.care.calls == []
    assert [step.data["cap"] for step in await family.events("model.limit_reached")] == [
        spend.SITE]


async def test_check_305_a_429_on_a_familys_message_is_a_limit(family: Agency) -> None:
    def refuse(request):
        raise TooMany()

    family.care = ModelCareReader(model="a-care-model", client=FakeClient(refuse))

    assert await new_for(family, family.family, SAME_NURSE) == [OTHER]

    assert [step.data["cap"] for step in await family.events("model.limit_reached")] == [
        spend.PROVIDER]
    assert (await read_jobs(family))[-1] == ("done", 1)


async def test_check_305_a_reader_that_fails_on_a_family_hands_the_chat_to_the_owner(
        family: Agency) -> None:
    def down(messages: list[str], after_weekly: bool) -> str:
        raise RuntimeError("the model is down")

    family.care = ScriptedCareReader(family=down)

    await family.say(family.family, SAME_NURSE)
    for _ in range(8):
        await family.advance(120)
        await family.worker().run_until_idle()

    [case] = await family.cases(kind="chat")
    assert case.person_id == family.family and case.notes[0]["messages"] == [SAME_NURSE]


# --- the weekly answer with a model (check 307) -------------------------------------


@pytest.fixture
async def asked(db: Database, tenant: UUID) -> Agency:
    """Mr Sharma has had a visit and his family was asked the weekly question
    a few minutes ago."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_weekly=True, care_weekly_days=DAYS)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await visit(agency)
    await at(agency, DUE + 0.1)
    assert await agency.sent_to(agency.family) == [ASKED]
    return agency


async def weekly_state(agency: Agency) -> str:
    return (await agency.one("SELECT state FROM weekly_questions ORDER BY week LIMIT 1")).state


async def test_check_307_a_models_fine_is_saved_where_the_lists_saw_their_own_words(
        asked: Agency) -> None:
    asked.care = ScriptedCareReader(family='{"about": "other", "weekly": "fine"}')

    assert await new_for(asked, asked.family, NO_TROUBLE) == [NOTED]

    assert asked.care.calls == [("family", [NO_TROUBLE], True)]
    assert await weekly_state(asked) == "fine"
    assert await asked.cases() == []


async def test_check_307_a_models_fine_for_seventeen_words_goes_to_the_owner(
        asked: Agency) -> None:
    asked.care = ScriptedCareReader(family='{"about": "other", "weekly": "fine"}')

    assert await new_for(asked, asked.family, LONG_FINE) == [WORDS]

    assert await weekly_state(asked) == "words"
    [case] = await asked.cases(kind="chat")
    assert case.notes[0]["messages"] == [LONG_FINE]


async def test_check_307_a_models_words_beat_the_lists_fine(asked: Agency) -> None:
    asked.care = ScriptedCareReader(family='{"about": "other", "weekly": "words"}')

    assert await new_for(asked, asked.family, "Sab theek raha") == [WORDS]

    assert await weekly_state(asked) == "words"


async def test_a_thank_you_after_the_weekly_question_asks_no_reader(asked: Agency) -> None:
    asked.care = ScriptedCareReader(family='{"about": "other", "weekly": "fine"}')

    await asked.says(asked.family, "Thank you")

    assert asked.care.calls == []
