"""The recruiter's API (spec 008, section 3.11; checks 153, 184 and 185).

A sandbox driven over HTTP, the way a visitor drives it: make an applicant,
write as them, then look at the application as the owner. No screen is built
in this half; this is everything one would need.
"""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from kinshift import handlers, recruiter
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database, from_json
from kinshift.llm import RuleBasedReader, ScriptedApplicantReader
from kinshift.templates import render
from kinshift.worker import Worker

BASE = {"inline_worker": False, "debounce_seconds": 0.05}
KEY = {"llm_api_key": "not-a-real-key", "llm_model": "a-model"}
FALL = "Pehle dekhungi ki chot kahan lagi hai, phir family ko call karungi"
BREATH = "Unhe seedha bithaungi aur turant ambulance bulaungi"
EVERYTHING = ("Namaste, kaam chahiye", "5 saal", "1 aur 3", "Sector 45", "raat aur din dono",
              "15000 mahina", FALL, BREATH)


def _client(db: Database, **settings) -> httpx.AsyncClient:
    app = create_app(db, Settings(_env_file=None, **BASE, **settings))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def visitor(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    async with _client(db) as client:
        yield client


async def _start(client: httpx.AsyncClient) -> UUID:
    return UUID((await client.post("/api/sandbox")).json()["tenant_id"])


async def _run(db: Database, tenant_id: UUID, built=None) -> None:
    await asyncio.sleep(0.2)  # the pause for follow-up messages passes
    plain, staged, on_failure = built or handlers.build(RuleBasedReader())
    await Worker(db, plain, staged=staged, on_failure=on_failure,
                 only_tenant=tenant_id).run_until_idle()


async def _new_applicant(client: httpx.AsyncClient) -> dict:
    made = await client.post("/api/recruiter/applicants")
    assert made.status_code == 201, made.text
    return made.json()


async def _says(db: Database, client: httpx.AsyncClient, tenant_id: UUID, person_id: str,
                *bodies: str, built=None) -> None:
    for body in bodies:
        sent = await client.post(
            "/api/chat/messages",
            json={"person_id": person_id, "text": body, "client_message_id": str(uuid4())},
        )
        assert sent.status_code == 202, sent.text
        await _run(db, tenant_id, built)


async def _applications(client: httpx.AsyncClient, **params) -> list[dict]:
    listed = await client.get("/api/applications", params=params)
    assert listed.status_code == 200, listed.text
    return listed.json()


# --- check 153 -----------------------------------------------------------------------


async def test_check_153_a_visitor_makes_applicants_and_the_sixth_is_refused_with_a_sentence(
    visitor: httpx.AsyncClient,
) -> None:
    await _start(visitor)

    made = [await visitor.post("/api/recruiter/applicants") for _ in range(6)]

    assert [response.status_code for response in made] == [201] * 5 + [429]
    assert [response.json()["name"] for response in made[:5]] == [
        f"Applicant {n}" for n in range(1, 6)]
    assert made[5].json()["detail"] == (
        "This sandbox already has its 5 applicants. Write as one of them.")
    listed = (await visitor.get("/api/people", params={"role": "applicant"})).json()
    assert [person["id"] for person in listed] == [response.json()["id"] for response in made[:5]]


async def test_check_153_two_made_at_the_same_moment_get_different_names(
    visitor: httpx.AsyncClient,
) -> None:
    await _start(visitor)

    made = await asyncio.gather(*(visitor.post("/api/recruiter/applicants") for _ in range(7)))

    assert sorted(response.status_code for response in made) == [201] * 5 + [429] * 2
    names = sorted(response.json()["name"] for response in made if response.status_code == 201)
    assert names == [f"Applicant {n}" for n in range(1, 6)]


async def test_check_153_an_applicant_belongs_to_one_sandbox(db: Database) -> None:
    async with _client(db) as one, _client(db) as other:
        tenant_id = await _start(one)
        await _start(other)
        applicant = await _new_applicant(one)
        await _says(db, one, tenant_id, applicant["id"], "Namaste")
        [application] = await _applications(one)

        assert (await other.get("/api/people", params={"role": "applicant"})).json() == []
        assert await _applications(other) == []
        assert (await other.get(f"/api/applications/{application['id']}")).status_code == 404
        for action in ("shortlist", "close"):
            refused = await other.post(f"/api/applications/{application['id']}/{action}")
            assert refused.status_code == 404
        [unchanged] = await _applications(one)
        assert unchanged["stage"] == "interviewing"


async def test_check_153_making_an_applicant_needs_a_sandbox(visitor: httpx.AsyncClient) -> None:
    assert (await visitor.post("/api/recruiter/applicants")).status_code == 401
    assert (await visitor.get("/api/applications")).status_code == 401


async def test_a_sandbox_is_made_with_the_recruiters_questions(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)

    async with db.transaction(tenant_id) as conn:
        settings = from_json((await conn.execute(
            text("SELECT settings FROM tenants WHERE id = :t"), {"t": tenant_id})).scalar_one())

    assert [skill["key"] for skill in settings["recruit_skills"]] == [
        "bedridden", "dementia", "post_surgery", "feeding_tube", "lifting"]
    assert len(settings["recruit_situations"]) == 2


def test_an_agency_with_no_questions_of_its_own_gets_the_demos() -> None:
    """A sandbox made before the recruiter existed can still interview."""
    facts = recruiter.facts_from({"areas_served": ["Sector 45"]})

    assert [skill.key for skill in facts.skills] == [
        skill["key"] for skill in recruiter.DEMO_FACTS["recruit_skills"]]
    assert len(facts.situations) == 2 and facts.areas == ("Sector 45",)


# --- check 184: the list -----------------------------------------------------------------


async def test_check_184_an_application_is_listed_with_its_stage_facts_and_actions(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    applicant = await _new_applicant(visitor)
    assert await _applications(visitor) == []

    await _says(db, visitor, tenant_id, applicant["id"], "Namaste, kaam chahiye", "5 saal",
                "1 aur 3")
    [listed] = await _applications(visitor)

    assert listed["person"] == {"id": applicant["id"], "name": "Applicant 1"}
    assert (listed["stage"], listed["stage_label"]) == ("interviewing", "Interviewing")
    assert listed["facts"] == [
        {"question": "experience", "label": "Experience", "state": "answered",
         "said": "5 years", "value": 5},
        {"question": "skills", "label": "Skills", "state": "answered",
         "said": "Caring for someone who is bedridden, Care after an operation",
         "value": ["bedridden", "post_surgery"]},
        {"question": "areas", "label": "Areas", "state": "asked", "said": None, "value": None},
        {"question": "shifts", "label": "Shift types", "state": "waiting", "said": None,
         "value": None},
        {"question": "pay", "label": "Expected pay", "state": "waiting", "said": None,
         "value": None},
    ]
    assert (listed["answered"], listed["of"]) == (2, 7)
    assert listed["actions"] == ["shortlist", "close"]
    assert listed["chat"] == {"person_id": applicant["id"], "name": "Applicant 1",
                              "held": False, "can_take_over": True, "can_write": False}
    assert listed["last_wrote_at"] is not None and listed["opened_at"] is not None
    assert (listed["finished_at"], listed["decided_at"]) == (None, None)


async def test_check_184_the_list_is_newest_first_and_can_be_asked_for_one_stage(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    first, second = await _new_applicant(visitor), await _new_applicant(visitor)
    await _says(db, visitor, tenant_id, first["id"], *EVERYTHING)
    await _says(db, visitor, tenant_id, second["id"], "Namaste")

    everyone = await _applications(visitor)
    assert [(one["person"]["name"], one["stage"]) for one in everyone] == [
        ("Applicant 2", "interviewing"), ("Applicant 1", "ready")]
    assert [one["person"]["name"] for one in await _applications(visitor, stage="ready")] == [
        "Applicant 1"]
    assert await _applications(visitor, stage="closed") == []
    assert (await visitor.get("/api/applications", params={"stage": "hired"})).status_code == 422
    [ready] = await _applications(visitor, stage="ready")
    assert (ready["stage_label"], ready["answered"], ready["of"]) == ("Ready for you", 7, 7)
    assert ready["finished_at"] is not None
    assert [fact["said"] for fact in ready["facts"]] == [
        "5 years", "Caring for someone who is bedridden, Care after an operation",
        "Sector 45", "Day, Night", "₹15,000 a month"]


# --- check 184: one application ------------------------------------------------------------


async def test_check_184_one_application_gives_each_question_its_answer_and_its_messages(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    applicant = await _new_applicant(visitor)
    await _says(db, visitor, tenant_id, applicant["id"], *EVERYTHING[:6], "pata nahi",
                "kya?", BREATH)
    [listed] = await _applications(visitor)

    full = (await visitor.get(f"/api/applications/{listed['id']}")).json()

    assert {key: full[key] for key in listed} == listed, "the same row, and more"
    questions = full["questions"]
    assert [question["question"] for question in questions] == [
        "experience", "skills", "areas", "shifts", "pay", "situation_1", "situation_2"]
    assert [question["label"] for question in questions] == [
        "Experience", "Skills", "Areas", "Shift types", "Expected pay", "First situation",
        "Second situation"]
    # Each question as it is asked, in the applicant's own language.
    assert questions[0]["asked"] == render("recruit_ask_experience", "hinglish")
    assert questions[5]["asked"] == recruiter.DEMO_FACTS["recruit_situations"][0]["hinglish"]
    assert questions[6]["asked"] == recruiter.DEMO_FACTS["recruit_situations"][1]["hinglish"]
    assert [question["times_asked"] for question in questions] == [1, 1, 1, 1, 1, 2, 1]
    assert [question["state"] for question in questions] == [
        "answered"] * 5 + ["not_answered", "answered"]
    # The exact messages behind each answer, word for word.
    assert [[message["body"] for message in question["messages"]] for question in questions] == [
        ["5 saal"], ["1 aur 3"], ["Sector 45"], ["raat aur din dono"], ["15000 mahina"], [],
        [BREATH]]
    assert all({"id", "body", "at"} == set(message) for question in questions
               for message in question["messages"])
    assert (questions[5]["said"], questions[6]["said"]) == ("Not answered",
                                                             "In their own words")
    assert full["stage"] == "ready" and full["actions"] == ["shortlist", "close"]
    steps = [step["type"] for step in full["trail"] if step["type"].startswith("application.")]
    # The finish is followed by one more step since spec 009: the two answers
    # were held against the checklist.
    assert steps[0] == "application.opened" and steps[-2:] == ["application.finished",
                                                               "application.checked"]
    assert steps.count("application.answered") == 6 and steps.count("application.gave_up") == 1
    assert all(step["reason"] for step in full["trail"]
               if step["type"].startswith("application."))


async def test_check_184_an_application_that_is_not_there_is_a_404(
    visitor: httpx.AsyncClient,
) -> None:
    await _start(visitor)
    assert (await visitor.get(f"/api/applications/{uuid4()}")).status_code == 404
    assert (await visitor.post(f"/api/applications/{uuid4()}/shortlist")).status_code == 404
    assert (await visitor.post(f"/api/applications/{uuid4()}/close")).status_code == 404


async def test_check_184_a_replaced_number_is_what_the_api_shows(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    applicant = await _new_applicant(visitor)

    await _says(db, visitor, tenant_id, applicant["id"], "Mera Aadhaar 1234 5678 9012 hai")

    said = (await visitor.get("/api/chat/messages",
                              params={"person_id": applicant["id"]})).json()
    assert said[0]["body"] == "Mera Aadhaar [number] hai"
    assert "do not send" in render("recruit_no_ids", "english")
    assert render("recruit_no_ids", "hinglish") in said[1]["body"]
    [listed] = await _applications(visitor)
    full = (await visitor.get(f"/api/applications/{listed['id']}")).text
    assert "9012" not in full and "1234" not in full


# --- check 184: shortlist and close ---------------------------------------------------------


async def test_check_184_the_owner_shortlists_then_closes_and_neither_twice(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    applicant = await _new_applicant(visitor)
    await _says(db, visitor, tenant_id, applicant["id"], *EVERYTHING)
    [application] = await _applications(visitor)
    before = (await visitor.get("/api/chat/messages",
                                params={"person_id": applicant["id"]})).json()

    shortlisted = await visitor.post(f"/api/applications/{application['id']}/shortlist")

    assert shortlisted.status_code == 200, shortlisted.text
    assert (shortlisted.json()["stage"], shortlisted.json()["stage_label"]) == (
        "shortlisted", "Shortlisted")
    assert shortlisted.json()["actions"] == ["close"]
    assert shortlisted.json()["decided_at"] is not None
    again = await visitor.post(f"/api/applications/{application['id']}/shortlist")
    assert again.status_code == 409
    assert again.json()["detail"] == "This application is already shortlisted."

    closed = await visitor.post(f"/api/applications/{application['id']}/close")
    assert closed.status_code == 200, closed.text
    assert (closed.json()["stage"], closed.json()["actions"]) == ("closed", [])
    for action, sentence in (("close", "This application is already closed."),
                             ("shortlist", "This application is closed, so it cannot be "
                                           "shortlisted now.")):
        refused = await visitor.post(f"/api/applications/{application['id']}/{action}")
        assert (refused.status_code, refused.json()["detail"]) == (409, sentence)

    await _run(db, tenant_id)
    after = (await visitor.get("/api/chat/messages",
                               params={"person_id": applicant["id"]})).json()
    assert after == before, "neither action sends the applicant anything"
    full = (await visitor.get(f"/api/applications/{application['id']}")).json()
    assert [step["type"] for step in full["trail"]][-2:] == [
        "owner.shortlisted", "owner.closed_application"]


async def test_check_179_at_the_sandboxs_limit_of_actions_a_decision_is_refused(
    db: Database,
) -> None:
    async with _client(db, sandbox_max_owner_actions=1) as visitor:
        tenant_id = await _start(visitor)
        applicant = await _new_applicant(visitor)
        await _says(db, visitor, tenant_id, applicant["id"], "Namaste")
        [application] = await _applications(visitor)

        assert (await visitor.post(
            f"/api/applications/{application['id']}/shortlist")).status_code == 200
        refused = await visitor.post(f"/api/applications/{application['id']}/close")

        assert refused.status_code == 429
        assert "limit of owner actions" in refused.json()["detail"]
        [unchanged] = await _applications(visitor)
        assert unchanged["stage"] == "shortlisted"


async def test_the_owner_can_open_and_take_an_applicants_chat(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id = await _start(visitor)
    applicant = await _new_applicant(visitor)
    await _says(db, visitor, tenant_id, applicant["id"], "Namaste")

    chat = await visitor.get(f"/api/chats/{applicant['id']}")
    assert chat.status_code == 200, chat.text
    assert chat.json()["person"] == {"id": applicant["id"], "name": "Applicant 1",
                                     "role": "applicant"}
    taken = await visitor.post(f"/api/chats/{applicant['id']}/take-over")
    assert taken.status_code == 200, taken.text
    [listed] = await _applications(visitor)
    assert listed["chat"]["held"] is True and listed["chat"]["can_write"] is True


# --- check 185 --------------------------------------------------------------------------------


async def test_check_185_with_no_key_keywords_read_an_applicant(db: Database) -> None:
    async with _client(db) as visitor:
        reading = (await visitor.get("/api/reading")).json()
        assert (reading["reader"], reading["writer"], reading["applicant_reader"]) == (
            "keywords", "fixed", "keywords")

        await visitor.post("/api/sandbox")
        assert (await visitor.get("/api/me")).json()["applicant_reader"] == "keywords"


async def test_check_185_with_a_key_a_model_reads_an_applicants_facts(db: Database) -> None:
    """Spec 008 built this half with keywords only, whatever the key. Spec
    009, section 3.7, changes it: with a key a model reads the five facts."""
    reader = ScriptedApplicantReader('{"years": 5}')
    app = create_app(db, Settings(_env_file=None, **BASE, **KEY), recruit=reader)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as visitor:
        reading = (await visitor.get("/api/reading")).json()
        assert (reading["reader"], reading["writer"], reading["applicant_reader"]) == (
            "model", "model", "model")

        # And it is true: the app's own jobs ask the reader they were given.
        tenant_id = await _start(visitor)
        applicant = await _new_applicant(visitor)
        await _says(db, visitor, tenant_id, applicant["id"], "Namaste, kaam chahiye", "5 saal",
                    built=app.state.handlers)

        [listed] = await _applications(visitor)
        assert listed["facts"][0]["said"] == "5 years"
        assert [messages for messages, _ in reader.calls] == [
            ["Namaste, kaam chahiye"], ["5 saal"]]
        async with db.transaction() as conn:
            counted = (await conn.execute(text(
                "SELECT model_calls FROM tenants WHERE id = :t"), {"t": tenant_id})).scalar_one()
        assert counted == 2, "each reading is counted against the sandbox's cap"
