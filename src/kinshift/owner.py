"""What the owner can do from the console (spec 004, sections 3.2 to 3.4).

Every action has the same four steps:

1. Read the case, without a lock, to learn which person and shift it is about.
2. Take the locks in the one order used everywhere: the person, then the shift.
3. Lock the case and look at it again. Anything that could have closed it has
   either finished by now or is waiting behind us.
4. Hand over to the shift monitor, which checks the shift as it is now and then
   changes it.

So an action taken on a screen that is out of date is refused with a sentence
and changes nothing (rule 16), and an owner and a caregiver acting at the same
moment are settled by the same locks as two caregivers (rule 15).

Run each action in its own transaction. `Refused` means nothing was changed.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import applications, cases, enquiries, events, gateway, shift_monitor
from kinshift.cases import NotFound, Refused
from kinshift.locks import lock_person

__all__ = [
    "ACTIONS", "NotFound", "Refused", "accept", "allowed", "allowed_for_enquiry", "assign",
    "close_enquiry", "close_unfilled", "done", "nothing_wrong", "search_again",
    "spoke_to_family", "take_over", "turn_down", "write",
]

MESSAGE_MAX = 1000

# The event each action leaves on the timeline. Counted for a sandbox's limit.
ACTIONS = ("owner.search_again", "owner.assigned", "owner.closed_unfilled",
           "owner.accepted_condition", "owner.turned_down", "owner.took_over",
           "owner.handed_back", "owner.marked_done", "owner.closed_enquiry",
           "owner.shortlisted", "owner.closed_application", "owner.asked_to_check",
           "owner.spoke_to_family", "owner.nothing_wrong")


def allowed(kind: str, *, is_open: bool, shift_status: str | None, ended: bool,
            held: bool) -> list[str]:
    """What the owner may do to a case right now, most useful first. The console
    shows exactly this list and decides nothing itself (rule 14).

    This is a courtesy, not the guard: a screen can be out of date the moment
    it is drawn. Each action checks again under the locks when it is taken.
    """
    if not is_open:
        return []
    if kind == "uncovered_shift":
        if shift_status != "escalated":
            return []
        return ["close-unfilled"] if ended else ["assign", "search-again", "close-unfilled"]
    if kind == "condition":
        can_still_work = shift_status in ("searching", "escalated") and not ended
        return (["accept"] if can_still_work else []) + ["turn-down"]
    if kind == "care":
        # Either closes the case, and the family's line then does not go.
        return ["spoke-to-family", "nothing-wrong"]
    return ["write" if held else "take-over", "done"]


# --- an uncovered shift --------------------------------------------------------


async def search_again(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    case = await _case(conn, case_id, "uncovered_shift")
    shift = await shift_monitor.lock_shift(conn, case.shift_id)
    await cases.must_be_open(conn, case_id)
    await shift_monitor.search_again(conn, tenant_id, shift, case_id)


async def assign(conn: AsyncConnection, tenant_id: UUID, case_id: UUID,
                 caregiver_id: UUID) -> None:
    case = await _case(conn, case_id, "uncovered_shift")
    await lock_person(conn, caregiver_id)
    shift = await shift_monitor.lock_shift(conn, case.shift_id)
    await cases.must_be_open(conn, case_id)
    name = await shift_monitor.put_on_shift(conn, tenant_id, shift, caregiver_id)
    await cases.close(conn, tenant_id, case_id, f"The owner assigned {name}")


async def close_unfilled(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    case = await _case(conn, case_id, "uncovered_shift")
    shift = await shift_monitor.lock_shift(conn, case.shift_id)
    await cases.must_be_open(conn, case_id)
    await shift_monitor.close_unfilled(conn, tenant_id, shift, case_id)


# --- a yes, with a condition ---------------------------------------------------


async def accept(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    case = await _case(conn, case_id, "condition")
    await lock_person(conn, case.person_id)
    shift = await shift_monitor.lock_shift(conn, case.shift_id)
    await cases.must_be_open(conn, case_id)
    name = await shift_monitor.put_on_shift(conn, tenant_id, shift, case.person_id,
                                            condition_offer=case.offer_id)
    await cases.close(conn, tenant_id, case_id, "The owner accepted it")
    # If the search had already ended, the shift had a case of its own.
    await cases.close_for_shift(conn, tenant_id, case.shift_id,
                                f"Covered: the owner accepted {name}’s yes with a condition")


async def turn_down(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    case = await _case(conn, case_id, "condition")
    shift = await shift_monitor.lock_shift(conn, case.shift_id)
    await cases.must_be_open(conn, case_id)
    await shift_monitor.turn_down(conn, tenant_id, shift, case.person_id, case_id)


# --- chats ---------------------------------------------------------------------


async def take_over(conn: AsyncConnection, tenant_id: UUID, person_id: UUID) -> UUID:
    """Hold this person's chat. Returns the chat's case, opened if there was none.

    From here until `done`, the agent sends nothing to this person and decides
    nothing from what they write (rule 17). Pressing it twice does nothing more.
    """
    await lock_person(conn, person_id)
    known = (
        await conn.execute(
            text("SELECT 1 FROM people WHERE id = :p "
                 "AND role IN ('caregiver', 'family', 'enquirer', 'applicant')"),
            {"p": person_id},
        )
    ).first()
    if known is None:
        raise NotFound("There is no such person.")
    if await gateway.held(conn, person_id):
        open_case = await cases.open_chat_case(conn, person_id)
        if open_case is not None:
            return open_case
    # Someone the agency has never spoken to still has a chat the owner can open.
    await gateway.conversation_for(conn, tenant_id, person_id)
    await conn.execute(
        text("UPDATE conversations SET human_control = true WHERE person_id = :p"),
        {"p": person_id},
    )
    # Anything they sent that the agent has not read yet is the owner's now.
    unread = (
        await conn.execute(
            text(
                "UPDATE messages m SET status = 'held' FROM conversations c "
                "WHERE c.id = m.conversation_id AND c.person_id = :p "
                "AND m.direction = 'in' AND m.status = 'received' RETURNING m.id, m.body"
            ),
            {"p": person_id},
        )
    ).all()
    await events.record(
        conn, tenant_id, "owner.took_over", subject_type="person", subject_id=str(person_id),
        reason="The owner took over this chat; the agent stays out of it",
        data={"person_id": str(person_id)},
    )
    return await cases.note_chat(
        conn, tenant_id, person_id, "The owner took over this chat",
        [row.body for row in sorted(unread, key=lambda row: row.id)],
    )


async def write(conn: AsyncConnection, tenant_id: UUID, person_id: UUID, body: str,
                client_message_id: str) -> bool:
    """Send the owner's own words. Only while the owner holds the chat, so the
    agent and the owner are never both talking to one person.

    `client_message_id` is made up by the console; the same id again is a retry
    and saves nothing. Returns whether a message was saved.
    """
    words = body.strip()
    if not 1 <= len(words) <= MESSAGE_MAX:
        raise Refused(f"A message needs between 1 and {MESSAGE_MAX:,} characters.")
    await lock_person(conn, person_id)
    if not await gateway.held(conn, person_id):
        raise Refused("Take over the chat before writing in it.")
    conversation_id = await gateway.conversation_for(conn, tenant_id, person_id)
    message_id = await gateway.queue_reply(
        conn, tenant_id, conversation_id, words, reason="Written by the owner",
        owner_message_id=client_message_id,
    )
    if message_id is None:
        return False
    await events.record(
        conn, tenant_id, "owner.wrote", subject_type="person", subject_id=str(person_id),
        reason="The owner wrote to this person", data={"person_id": str(person_id)},
    )
    return True


async def done(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    """Close a chat case. If the owner held the chat, the agent has it back and
    answers the next message. Messages that arrived meanwhile stay unread."""
    case = await _case(conn, case_id, "chat")
    await lock_person(conn, case.person_id)
    await cases.must_be_open(conn, case_id)
    was_held = await gateway.held(conn, case.person_id)
    await cases.close(conn, tenant_id, case_id,
                      "The owner handed the chat back to the agent" if was_held
                      else "The owner marked it done")
    if not was_held:
        await events.record(
            conn, tenant_id, "owner.marked_done", subject_type="person",
            subject_id=str(case.person_id), reason="The owner marked this chat as dealt with",
            data={"person_id": str(case.person_id)},
        )
    if was_held:
        await conn.execute(
            text("UPDATE conversations SET human_control = false, unclear_count = 0 "
                 "WHERE person_id = :p"),
            {"p": case.person_id},
        )
        await events.record(
            conn, tenant_id, "owner.handed_back", subject_type="person",
            subject_id=str(case.person_id),
            reason="The owner handed the chat back; the agent answers the next message",
            data={"person_id": str(case.person_id)},
        )


# --- a care case (spec 010, section 3.8) ----------------------------------------

# The two ways an owner closes a care case, and what the timeline then says.
CARE_OUTCOMES = {
    "owner.spoke_to_family": "The owner has spoken to the family",
    "owner.nothing_wrong": "The owner found that nothing was wrong",
}


async def spoke_to_family(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    """"I have spoken to the family": the owner told them, in their own words."""
    await _close_care(conn, tenant_id, case_id, "owner.spoke_to_family")


async def nothing_wrong(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    """"Nothing was wrong": a false alarm, closed before a family is worried by it."""
    await _close_care(conn, tenant_id, case_id, "owner.nothing_wrong")


async def _close_care(conn: AsyncConnection, tenant_id: UUID, case_id: UUID, step: str) -> None:
    """Close a care case. Only the owner does (rule 64). The family's line is
    tied to the case by its id and finds it closed, so it does not go. Refused
    in a sentence, with nothing changed, if the case is already closed."""
    case = await _case(conn, case_id, "care")
    await lock_person(conn, case.person_id)
    await shift_monitor.lock_shift(conn, case.shift_id)
    await cases.must_be_open(conn, case_id)
    await cases.close(conn, tenant_id, case_id, CARE_OUTCOMES[step])
    await events.record(
        conn, tenant_id, step, subject_type="case", subject_id=str(case_id),
        reason=CARE_OUTCOMES[step],
        data={"case_id": str(case_id), "shift_id": str(case.shift_id),
              "person_id": str(case.person_id)},
    )
    # A note to the family that this case was holding is decided again (spec
    # 011, section 3.2): by a job, because that takes the family's lock first.
    from kinshift import care_notes

    await care_notes.case_closed(conn, tenant_id, case.shift_id)


# --- enquiries (spec 005, section 3.8) ------------------------------------------

# How an owner may close an enquiry, and what the timeline then says.
ENQUIRY_OUTCOMES = {"won": "The owner closed it as won", "lost": "The owner closed it as lost"}


def allowed_for_enquiry(stage: str) -> list[str]:
    """What the owner may do to an enquiry right now. A courtesy for the screen,
    like `allowed`: the action checks again under the lock."""
    return [] if stage == "closed" else ["won", "lost"]


async def close_enquiry(conn: AsyncConnection, tenant_id: UUID, enquiry_id: UUID,
                        outcome: str) -> None:
    """Close an enquiry as won or lost, from any stage. Its chat case, if it
    has one, is left open: that is still "Done" in the console.

    The person is locked first, so this and a message from them that is being
    answered happen one after the other (section 3.7)."""
    if outcome not in ENQUIRY_OUTCOMES:
        raise Refused("An enquiry is closed as won or as lost.")
    enquiry = await enquiries.find(conn, enquiry_id)
    await lock_person(conn, enquiry.person_id)
    await enquiries.close(conn, tenant_id, enquiry_id, outcome, ENQUIRY_OUTCOMES[outcome])
    await events.record(
        conn, tenant_id, "owner.closed_enquiry", subject_type="enquiry",
        subject_id=str(enquiry_id), reason=ENQUIRY_OUTCOMES[outcome],
        data={"person_id": str(enquiry.person_id), "outcome": outcome},
    )


# --- applications (spec 008, section 3.9) ---------------------------------------

# Rule 40: these two are the only things that move an application to
# shortlisted or closed. Neither sends the applicant anything (rule 39): the
# owner tells the person themselves, by taking the chat over or by calling.


def allowed_for_application(stage: str, *, finished: bool = False,
                            marked_by: str | None = None, model: bool = False) -> list[str]:
    """What the owner may do to an application right now. A courtesy for the
    screen, like `allowed`: each action checks again under the lock.

    Shortlist and close depend on the stage and on nothing else: no mark
    changes them (rule 47). "Check again" is offered when it would do
    something (spec 009, section 3.6)."""
    actions = {"interviewing": ["shortlist", "close"], "ready": ["shortlist", "close"],
               "shortlisted": ["close"]}.get(stage, [])
    if _why_not_check(finished, marked_by, model) is None:
        return [*actions, "check_again"]
    return actions


def _why_not_check(finished: bool, marked_by: str | None, model: bool) -> str | None:
    """Why the answers cannot be checked again now, in a sentence; None if
    they can: the interview is finished and either there are no marks, or the
    marks are keyword matching's and a model can be asked."""
    if not finished:
        return "This interview is not finished, so there is nothing to check yet."
    if marked_by == "model":
        # Asking until the marks look better is not checking.
        return "A model has already checked these answers. It is not asked a second time."
    if marked_by == "nobody":
        return "Neither situation was answered, so there is nothing to check."
    if marked_by == "keywords" and not model:
        return "These answers were checked by keyword matching, and there is no model to ask."
    return None


async def check_again(conn: AsyncConnection, tenant_id: UUID, application_id: UUID, *,
                      model: bool = False) -> None:
    """Ask for an application's two answers to be held against the checklist
    again. `model` says whether a model is there to be asked. It decides
    nothing about the applicant and sends them nothing."""
    application = await applications.find(conn, application_id)
    await lock_person(conn, application.person_id)
    application = await applications.find(conn, application_id)
    why_not = _why_not_check(application.finished_at is not None, application.marked_by, model)
    if why_not is not None:
        raise Refused(why_not)
    await conn.execute(text("UPDATE applications SET mark_failed_at = NULL WHERE id = :id"),
                       {"id": application_id})
    await applications.ask_for_marks(conn, tenant_id, application_id)
    await events.record(
        conn, tenant_id, "owner.asked_to_check", subject_type="application",
        subject_id=str(application_id),
        reason="The owner asked for the answers to be checked again",
        data={"person_id": str(application.person_id)},
    )


async def shortlist(conn: AsyncConnection, tenant_id: UUID, application_id: UUID) -> None:
    """Shortlist an application that is ready, or still being interviewed (the
    interview then stops: nothing more is asked)."""
    await _decide(conn, tenant_id, application_id, "shortlisted", ("interviewing", "ready"),
                  "owner.shortlisted", "The owner shortlisted this application")


async def close_application(conn: AsyncConnection, tenant_id: UUID,
                            application_id: UUID) -> None:
    """Close an application, from any stage but closed."""
    await _decide(conn, tenant_id, application_id, "closed",
                  ("interviewing", "ready", "shortlisted"), "owner.closed_application",
                  "The owner closed this application")


async def _decide(conn: AsyncConnection, tenant_id: UUID, application_id: UUID, stage: str,
                  allowed_from: tuple[str, ...], event: str, reason: str) -> None:
    # The person is locked first, so this and a message from them that is being
    # answered happen one after the other; then the application is read again.
    application = await applications.find(conn, application_id)
    await lock_person(conn, application.person_id)
    application = await applications.find(conn, application_id)
    if not await applications.decide(conn, tenant_id, application_id, stage, allowed_from):
        if application.stage == stage:
            raise Refused(f"This application is already {stage}.")
        raise Refused(f"This application is {application.stage}, so it cannot be "
                      f"{stage} now.")
    await events.record(
        conn, tenant_id, event, subject_type="application", subject_id=str(application_id),
        reason=reason, data={"person_id": str(application.person_id),
                             "from": application.stage},
    )


async def _case(conn: AsyncConnection, case_id: UUID, kind: str):
    case = await cases.find(conn, case_id)
    if case.kind != kind:
        raise Refused("That cannot be done to this kind of case.")
    return case
