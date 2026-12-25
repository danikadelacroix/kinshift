"""Spec 007, sections 3.1 and 3.2: what the first live run showed.

Checks 133 to 137 and 139 to 143. A real model said "an area we do not serve"
for families who had named no place, and read "next Monday" as a Thursday.
Both are things code can see for certain, so code decides them: a place has to
be in the family's own words, and a date that can be counted is counted here.

(Check 138, over the whole reading set, is in `test_desk_sets.py`. Checks 144
to 147, a limit and a caregiver, are in `test_refill.py`.)
"""

import json
from datetime import date, timedelta
from uuid import UUID

import pytest

from kinshift.db import Database
from kinshift.interpreter import EnquiryForm, interpret_enquiry
from kinshift.llm import KeywordDeskReader, ScriptedDeskReader
from kinshift.templates import render
from tests.desk import START, build_desk, enquiry_of, new_family

# A Monday.
TODAY = date(2026, 1, 5)
AREAS = ["Sector 14", "DLF Phase 2", "Sector 21", "Sector 45", "Palam Vihar", "Sector 56",
         "Sohna Road", "Sector 82"]
CONTEXT = {"today": str(TODAY), "areas": AREAS, "have": {}, "asked": None, "offered": []}


async def read(answer: dict, *said: str) -> EnquiryForm:
    """What is kept of a reader's form, given what the family wrote."""
    reader = ScriptedDeskReader(json.dumps(answer))
    return await interpret_enquiry(reader, list(said) or ["anything"], CONTEXT)


async def keywords(said: str) -> EnquiryForm:
    return await interpret_enquiry(KeywordDeskReader(), [said], CONTEXT)


# --- 3.1: "not served" needs the place ------------------------------------------------------


async def test_check_133_somewhere_else_with_no_place_turns_nobody_away() -> None:
    """Found by the first live run: two families were told the agency does not
    serve their area, and neither had named a place."""
    form = await read({"area": "elsewhere", "hours": "day"}, "Din ke liye attendant chahiye")

    assert not form.elsewhere
    assert form.details == {"hours": "day"}, "nothing is learned about the area"


@pytest.mark.parametrize("place", ["Noida", "Faridabad", "", "N", "  ", 7, None, ["Noida"]])
async def test_check_134_a_place_that_is_not_in_their_message_turns_nobody_away(place) -> None:
    form = await read({"area": "elsewhere", "place": place},
                      "Din ke liye attendant chahiye, jaldi")

    assert not form.elsewhere


@pytest.mark.parametrize("place,said", [
    ("sec 45", "Hum sec 45 mein rehte hain"),
    ("Sector-45", "Sector-45 ke paas ghar hai"),
    ("dlf 2", "dlf 2 mein chahiye"),
    ("सेक्टर 45", "सेक्टर 45 में चाहिए"),
])
async def test_check_135_a_place_code_knows_it_serves_turns_nobody_away(
    place: str, said: str,
) -> None:
    form = await read({"area": "elsewhere", "place": place}, said)

    assert not form.elsewhere and "area" not in form.details


@pytest.mark.parametrize("place,said", [
    ("Noida", "Noida mein chahiye"),
    ("noida", "Hum NOIDA mein rehte hain"),            # capitals do not matter
    ("Sector 99", "sector-99 mein chahiye"),            # nor spacing and punctuation
    ("Greater Noida", "greater  noida, jaldi chahiye"),
    ("नोएडा", "नोएडा में चाहिए"),
])
async def test_check_136_a_place_in_their_own_words_that_nobody_serves_is_somewhere_else(
    place: str, said: str,
) -> None:
    form = await read({"area": "elsewhere", "place": place}, said)

    assert form.elsewhere and "area" not in form.details


async def test_check_136_a_place_may_be_in_any_of_the_messages_read_together() -> None:
    form = await read({"area": "elsewhere", "place": "Noida"}, "Raat ke liye", "Noida mein")

    assert form.elsewhere


@pytest.mark.parametrize("said", [
    "Sector 99 mein chahiye", "Noida mein", "sector-99 ke paas", "सेक्टर 99 में चाहिए",
])
async def test_check_136_keywords_give_the_place_they_saw(said: str) -> None:
    form = await keywords(said)

    assert form.elsewhere and "area" not in form.details


async def test_check_136_a_family_that_names_a_place_nobody_serves_is_told_so_once(
    db: Database, tenant: UUID,
) -> None:
    agency = await build_desk(db, tenant)
    agency.desk = KeywordDeskReader()
    family = await new_family(agency)

    await agency.says(family, "Raat ka attendant chahiye, Noida mein")

    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.outcome) == ("closed", "not_served")
    told = render("desk_not_served", "hinglish", areas=", ".join(AREAS))
    assert [body for body in await agency.sent_to(family) if told in body] == [
        body for body in await agency.sent_to(family)][-1:]


async def test_check_133_a_family_that_named_no_place_is_asked_for_their_area(
    db: Database, tenant: UUID,
) -> None:
    """The same mistake, end to end: the reader says "elsewhere", the family
    said nothing of the kind, and the desk asks where they are."""
    agency = await build_desk(db, tenant)
    agency.desk = ScriptedDeskReader(json.dumps({"area": "elsewhere", "hours": "night"}))
    family = await new_family(agency)

    await agency.says(family, "Raat ke liye attendant chahiye")

    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.outcome, enquiry.asked) == ("collecting", None, "area")
    assert enquiry.details == {"hours": "night"}
    assert await agency.events("enquiry.closed") == []


async def test_check_137_the_place_is_not_saved_put_on_the_timeline_or_sent(
    db: Database, tenant: UUID,
) -> None:
    agency = await build_desk(db, tenant)
    agency.desk = ScriptedDeskReader(
        json.dumps({"area": "elsewhere", "place": "Faridabad", "hours": "night"}))
    family = await new_family(agency)

    await agency.says(family, "Raat ka attendant chahiye, Faridabad mein")

    enquiry = await enquiry_of(agency, family)
    assert enquiry.outcome == "not_served"
    assert enquiry.details == {"hours": "night"}
    for step in await agency.events():
        if step.type != "message.received":   # their own message, shown word for word
            assert "faridabad" not in f"{step.reason} {step.data}".lower(), step.type
    for body in await agency.sent_to(family):
        assert "faridabad" not in body.lower()
    saved = await agency.all("SELECT CAST(e AS text) AS row FROM enquiries e")
    assert all("faridabad" not in row.row.lower() for row in saved)


# --- 3.2: code counts the days --------------------------------------------------------------


@pytest.mark.parametrize("days", [0, 1, 2, 3, 60, "3"])
async def test_check_139_days_from_today_are_counted_by_code(days) -> None:
    form = await read({"start": {"days": days}})

    assert form.details == {"start": str(TODAY + timedelta(days=int(days)))}


@pytest.mark.parametrize("days", [-1, 61, 400, 10**12, 1.5, "three", "1.0", True, None, [1]])
async def test_check_139_days_code_cannot_count_save_no_start(days) -> None:
    assert (await read({"start": {"days": days}, "hours": "day"})).details == {"hours": "day"}


@pytest.mark.parametrize("weekday,expect", [
    ("monday", "2026-01-12"),      # said on a Monday, "Monday" is a week away
    ("tuesday", "2026-01-06"),
    ("sunday", "2026-01-11"),
    ("Monday", "2026-01-12"),
    ("somvar", "2026-01-12"),
    ("shukravar", "2026-01-09"),
    ("itwar", "2026-01-11"),
])
async def test_check_140_a_weekday_is_the_first_such_day_after_today(
    weekday: str, expect: str,
) -> None:
    """Found by the first live run: "from next Monday", said on a Thursday,
    was read as the Thursday after. The reader now names the day and code
    finds the date."""
    assert (await read({"start": {"weekday": weekday}})).details == {"start": expect}


@pytest.mark.parametrize("weekday", ["someday", "", "mon day", 1, None, ["monday"]])
async def test_check_140_a_weekday_that_is_not_one_saves_no_start(weekday) -> None:
    assert (await read({"start": {"weekday": weekday}})).details == {}


@pytest.mark.parametrize("start,expect", [
    ({"day": 12, "month": 1}, "2026-01-12"),
    ({"day": 5, "month": 1}, "2026-01-05"),      # today counts
    ({"day": 1, "month": 2}, "2026-02-01"),
    ({"day": "12", "month": "1"}, "2026-01-12"),
    ({"day": 10}, "2026-01-10"),
    ({"day": 5}, "2026-01-05"),
    ({"day": 4}, "2026-02-04"),                  # the 4th has gone: next month's
])
async def test_check_141_a_day_of_a_month_is_the_next_such_date(start: dict, expect: str) -> None:
    assert (await read({"start": start})).details == {"start": expect}


@pytest.mark.parametrize("start", [
    {"day": 31, "month": 2},       # no such date
    {"day": 4, "month": 1},        # 4 January has gone, and next year's is too far
    {"day": 20, "month": 3},       # more than 60 days ahead
    {"day": 0}, {"day": 32}, {"month": 1}, {"day": 12, "month": 13}, {"day": "twelve"},
])
async def test_check_141_a_date_that_does_not_exist_or_is_too_far_saves_no_start(
    start: dict,
) -> None:
    assert (await read({"start": start})).details == {}


async def test_check_142_a_full_date_is_still_accepted() -> None:
    assert (await read({"start": "2026-01-06"})).details == {"start": "2026-01-06"}


@pytest.mark.parametrize("start", [
    {"days": 1, "weekday": "monday"},      # two shapes at once
    {"days": 1, "day": 6},
    {"weekday": "monday", "day": 12},
    {"days": 1, "about": "tomorrow"},
    {"when": "tomorrow"}, {}, [1], 3, "next monday",
])
async def test_check_142_a_shape_code_does_not_know_reads_as_no_start(start) -> None:
    assert (await read({"start": start, "who": "mother"})).details == {"who": "mother"}


async def test_check_143_today_is_the_agencys_own_clock(db: Database, tenant: UUID) -> None:
    """The count starts from the agency's clock, never the laptop's: the same
    form means a different date once the agency's clock has moved."""
    agency = await build_desk(db, tenant)
    agency.desk = ScriptedDeskReader(json.dumps({"start": {"days": 1}}))

    first = await new_family(agency)
    await agency.says(first, "kal se chahiye")
    await agency.advance(3 * 24 * 60 * 60)
    second = await new_family(agency)
    await agency.says(second, "kal se chahiye")

    # START is 5:00 pm on 5 January in India.
    assert START.date() == date(2026, 1, 5)
    assert (await enquiry_of(agency, first)).details["start"] == "2026-01-06"
    assert (await enquiry_of(agency, second)).details["start"] == "2026-01-09"
