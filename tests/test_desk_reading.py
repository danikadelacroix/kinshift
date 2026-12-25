"""Spec 005, section 3.3: reading a family's message into a form, and checking it.

Checks 68 to 72. The reader is not trusted: a value code does not know is
dropped, never saved.
"""

import json
from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift.db import Database
from kinshift.interpreter import NOTHING, EnquiryForm, interpret_enquiry
from kinshift.llm import KeywordDeskReader, ScriptedDeskReader
from tests.agency import Agency
from tests.desk import ALL, HELLO, NIGHT, build_desk, enquiry_of, new_family, says

TODAY = date(2026, 1, 5)
AREAS = ["Sector 14", "DLF Phase 2", "Sector 21", "Sector 45", "Palam Vihar", "Sector 56",
         "Sohna Road", "Sector 82"]


def context(asked: str | None = None, offered: bool = False, **have) -> dict:
    return {"today": str(TODAY), "areas": AREAS, "have": have, "asked": asked,
            "offered": ["5 Jan, 6:00 pm", "5 Jan, 6:30 pm"] if offered else []}


async def checked(answer, **about) -> EnquiryForm:
    reader = ScriptedDeskReader(answer if isinstance(answer, str) else json.dumps(answer))
    return await interpret_enquiry(reader, ["anything"], context(**about))


async def keywords(said: str, **about) -> EnquiryForm:
    return await interpret_enquiry(KeywordDeskReader(), [said], context(**about))


# --- check 68: what code drops -------------------------------------------------


async def test_check_68_a_good_form_is_kept_as_it_is() -> None:
    form = await checked({"hours": "night", "area": 4, "start": "2026-01-06", "who": "father",
                          "preference": "female", "flags": ["price"], "language": "english"})

    assert form == EnquiryForm(
        details={"hours": "night", "area": "Sector 45", "start": "2026-01-06",
                 "who": "father", "preference": "female"},
        flags=frozenset({"price"}), language="english")


@pytest.mark.parametrize("field,value", [
    ("hours", "weekends"), ("hours", 12), ("area", 0), ("area", 9), ("area", "Sector 45"),
    ("start", str(TODAY - timedelta(days=1))), ("start", str(TODAY + timedelta(days=61))),
    ("start", "kal"), ("who", "the dog"), ("preference", "young"),
])
async def test_check_68_a_value_code_does_not_know_saves_nothing_for_that_detail(
    field: str, value
) -> None:
    form = await checked({"who": "mother", "hours": "day", field: value})

    assert field not in form.details
    kept = {"who": "mother", "hours": "day"}
    assert form.details == {key: kept[key] for key in kept if key != field}


@pytest.mark.parametrize("days", [0, 60])
async def test_check_68_a_date_from_today_to_sixty_days_ahead_is_kept(days: int) -> None:
    start = str(TODAY + timedelta(days=days))
    assert (await checked({"start": start})).details == {"start": start}


async def test_check_68_somewhere_else_is_not_an_area_but_is_remembered() -> None:
    reader = ScriptedDeskReader(json.dumps({"area": "elsewhere", "place": "Noida", "hours": "day"}))
    form = await interpret_enquiry(reader, ["Din ke liye, Noida mein"], context())
    assert form.elsewhere and form.details == {"hours": "day"}


@pytest.mark.parametrize("answer", ["this is not a form", "[1, 2]", '"night"', ""])
async def test_check_68_an_answer_that_is_not_a_form_at_all_reads_as_nothing(answer: str) -> None:
    assert await checked(answer) == NOTHING


async def test_check_68_flags_and_a_language_code_does_not_know_are_dropped() -> None:
    form = await checked({"flags": ["medical", "angry"], "language": "french"})
    assert form.flags == frozenset({"medical"}) and form.language is None


# --- found by the first live call (spec 006, section 7) ---------------------------


async def test_found_by_the_first_live_call_a_number_written_as_text_is_still_that_number(
) -> None:
    """The model had the area right and wrote "3" in quotes. A correct answer
    is not thrown away for its quotation marks."""
    assert (await checked({"area": "3"})).details == {"area": "Sector 21"}
    assert (await checked({"time": "2"}, offered=True)).time == 2
    # Still held to the list, and still nothing when no times are on offer.
    for nonsense in ("0", "9", "3.0", "-1", "three", ""):
        assert (await checked({"area": nonsense})).details == {}
    assert (await checked({"time": "3"}, offered=True)).time is None
    assert (await checked({"time": "2"})).time is None


HINGLISH = "Papa ke liye raat ka attendant chahiye, Sector 21 mein, kal se"
DEVANAGARI = "पापा के लिए रात का अटेंडेंट चाहिए"


async def read_as(language: str | None, said: str) -> str | None:
    answer = {} if language is None else {"language": language}
    reader = ScriptedDeskReader(json.dumps(answer))
    return (await interpret_enquiry(reader, [said], context())).language


async def test_found_by_the_first_live_call_the_script_is_decided_by_code() -> None:
    """The model called a Hinglish message Hindi, and the reply would have
    gone out in Devanagari. Which letters someone wrote in is not a matter of
    opinion."""
    assert await read_as("hindi", HINGLISH) == "hinglish"
    for said_to_be in ("hinglish", "english", None):
        assert await read_as(said_to_be, DEVANAGARI) == "hindi"
    # Between Hinglish and English the reader is still the one who says.
    assert await read_as("english", "I need a night attendant for my father") == "english"
    assert await read_as("hinglish", HINGLISH) == "hinglish"
    assert await read_as(None, HINGLISH) is None


# --- check 69: an answer means what was asked ----------------------------------


async def test_check_69_a_bare_kal_se_is_tomorrow_when_read_by_keywords() -> None:
    form = await keywords("kal se", asked="start", hours="night", area=3)
    assert form.details == {"start": "2026-01-06"}


async def test_check_69_a_bare_2_picks_the_second_time_only_when_two_were_offered() -> None:
    assert (await keywords("2", asked="time", offered=True)).time == 2
    assert (await keywords("2", asked="hours")).time is None
    # The scripted reader could say anything: code still drops a pick with nothing offered.
    assert (await checked({"time": 2})).time is None
    assert (await checked({"time": 3}, offered=True)).time is None


# --- check 70: one long message ------------------------------------------------


async def test_check_70_keywords_read_the_hours_and_the_date_from_one_long_message() -> None:
    form = await keywords("Papa ke liye kal se raat ka attendant chahiye, Sector 45")

    assert form.details["hours"] == "night" and form.details["start"] == "2026-01-06"
    # It happens to find the rest too, but only those two are promised.
    assert form.details.get("area") == "Sector 45" and form.details.get("who") == "father"


@pytest.mark.parametrize("said,expected", [
    ("din mein chahiye", {"hours": "day"}),
    ("24 ghante ke liye", {"hours": "full"}),
    ("We need someone at night for my mother", {"hours": "night", "who": "mother"}),
    ("DLF phase 2 mein", {"area": "DLF Phase 2"}),
    ("sector-21", {"area": "Sector 21"}),
    ("आज से, रात में", {"hours": "night", "start": "2026-01-05"}),
    ("parso se", {"start": "2026-01-07"}),
    ("12 Jan se", {"start": "2026-01-12"}),
    ("meri patni ke liye", {"who": "spouse"}),
])
async def test_keywords_read_guided_answers(said: str, expected: dict) -> None:
    assert (await keywords(said)).details == expected


@pytest.mark.parametrize("said,expected", [
    ("We live in Sector 45", {"area": "Sector 45"}),
    ("We live in Palam Vihar, we need someone at night", {"area": "Palam Vihar",
                                                         "hours": "night"}),
    ("A live-in attendant for my mother", {"hours": "full", "who": "mother"}),
    ("Need a live in caregiver", {"hours": "full"}),
])
async def test_found_by_the_simulated_phrases_we_live_in_is_not_a_live_in_caregiver(
    said: str, expected: dict
) -> None:
    """"We live in Sector 45" was read as wanting 24-hour care, because the
    words for a live-in caregiver are in it. The price told was then the
    24-hour one. Found by checking every simulated phrase against this reader."""
    assert (await keywords(said)).details == expected


@pytest.mark.parametrize("said", [
    "Sector 14. Aur haan, raat nahi, din mein chahiye",
    "sirf raat ke 12 ghante, din mein hum khud hain",
    "Not at night, we need someone in the day",
])
async def test_found_by_the_reading_set_day_and_night_in_one_message_is_not_24_hours(
    said: str,
) -> None:
    """A message with a word for the day and a word for the night was read as
    24 hours, so "raat nahi, din mein" was told the 24-hour rate. Keywords
    cannot tell "not at night" from "day and night"; reading nothing costs one
    more question, and guessing tells the wrong price. Found by scoring this
    reader on the reading set (spec 006, section 3.7)."""
    assert "hours" not in (await keywords(said)).details


@pytest.mark.parametrize("said", [
    "din aur raat dono ke liye", "din raat chahiye", "Day and night please",
    "round the clock", "दिन और रात",
])
async def test_day_and_night_said_as_one_thing_is_still_24_hours(said: str) -> None:
    assert (await keywords(said)).details == {"hours": "full"}


async def test_keywords_read_no_preference_only_as_an_answer_to_that_question() -> None:
    assert (await keywords("koi bhi chalega", asked="preference")).details == {"preference": "any"}
    assert (await keywords("koi bhi chalega", asked="area")).details == {}
    assert (await keywords("mahila caregiver chahiye")).details == {"preference": "female"}


@pytest.mark.parametrize("said,flag", [
    ("Unhe kaun si dawai deni chahiye?", "medical"),
    ("Rate thoda kam kar dijiye", "price"),
    ("Aapki service bahut bekaar hai, complaint karni hai", "complaint"),
])
async def test_keywords_raise_a_flag(said: str, flag: str) -> None:
    assert flag in (await keywords(said)).flags


async def test_keywords_know_a_sector_the_agency_does_not_serve_is_somewhere_else() -> None:
    form = await keywords("Sector 99 mein chahiye")
    assert form.elsewhere and "area" not in form.details
    assert (await keywords("Noida mein")).elsewhere


@pytest.mark.parametrize("said,language", [
    ("I need a caregiver for my father", "english"),
    ("Papa ke liye attendant chahiye", "hinglish"),
    ("पापा के लिए अटेंडेंट चाहिए", "hindi"),
])
async def test_keywords_tell_the_language(said: str, language: str) -> None:
    assert (await keywords(said)).language == language


# --- checks 70 to 72, through the whole system ---------------------------------


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_desk(db, tenant)


async def test_check_70_one_message_saves_all_four_details(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(family, ALL)

    enquiry = await enquiry_of(agency, family)
    assert enquiry.details == {"hours": "night", "area": "Sector 21", "start": "2026-01-06",
                               "who": "father"}
    assert await agency.sent_to(family) == [
        says("desk_hello", ("desk_price_night", {"amount": "₹1,000"}), "desk_ask_preference")]


async def test_check_71_the_reader_is_shown_no_name_and_no_phone_number(agency: Agency) -> None:
    family = await new_family(agency)
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE people SET phone = '+91 00000 91234' WHERE id = :p"),
                           {"p": family})
    await agency.says(family, HELLO)
    await agency.says(family, f"{NIGHT}, mera number 98765 43210 hai")

    assert len(agency.desk.calls) == 2
    shown = json.dumps(agency.desk.calls, ensure_ascii=False)
    assert "New family" not in shown and "91234" not in shown and str(family) not in shown
    assert "98765" not in shown and "[number]" in shown
    assert agency.desk.calls[1][1]["asked"] == "hours"


async def test_check_71_a_reader_is_never_called_with_a_transaction_open(db: Database) -> None:
    reader = ScriptedDeskReader("{}")
    async with db.transaction():
        with pytest.raises(RuntimeError, match="transaction is open"):
            await interpret_enquiry(reader, ["Namaste"], context())
    assert reader.calls == []


async def test_check_72_with_the_model_limit_spent_keywords_read_the_message(
    agency: Agency,
) -> None:
    async with agency.db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || '{\"model_call_cap\": 1}' "
                 "WHERE id = :t"), {"t": agency.tenant})
    family = await new_family(agency)
    await agency.says(family, HELLO)       # the one call the limit allows
    await agency.says(family, "raat ke liye chahiye")

    assert len(agency.desk.calls) == 1, "the second message was not sent to the model"
    assert (await enquiry_of(agency, family)).details == {"hours": "night"}
    assert (await agency.sent_to(family))[-1] == says(
        ("desk_price_night", {"amount": "₹1,000"}), "desk_ask_area")
