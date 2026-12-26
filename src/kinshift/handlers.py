"""Job handlers: what each kind of background job does.

Two kinds:

- Plain handlers run inside one transaction.
- Staged handlers do slow work first with no transaction open (calling a
  model), then return the step that saves the result. Reading a chat is
  staged, and so is sending a reply: a writer may word it first.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    applications,
    care_family,
    care_notes,
    care_reading,
    care_weekly,
    cases,
    channels,
    coordinator,
    drafts,
    events,
    front_desk,
    gateway,
    llm,
    marks,
    recruiter,
    router,
    shift_monitor,
    sim,
    sim_applicants,
    sim_families,
    sim_owner,
    sim_reports,
    spend,
    tenants,
)
from kinshift.db import Database, from_json
from kinshift.drafts import Worded, Writer
from kinshift.interpreter import UNCLEAR, interpret
from kinshift.jobs import Job
from kinshift.llm import (
    ApplicantReader,
    CareReader,
    DeskReader,
    KeywordApplicantReader,
    KeywordDeskReader,
    Reader,
    RuleBasedReader,
)
from kinshift.locks import lock_person
from kinshift.templates import render
from kinshift.worker import Apply, Handler, StagedHandler


def build(
    reader: Reader, desk: DeskReader | None = None, writer: Writer | None = None, *,
    budget: spend.Budget | None = None, writer_timeout: float = 8.0,
    recruit: ApplicantReader | None = None, marker: marks.Marker | None = None,
    care: CareReader | None = None,
) -> tuple[dict[str, Handler], dict[str, StagedHandler], dict[str, Handler]]:
    """The handler tables for a worker, wired to the given models: plain
    handlers, staged handlers, and what to do when a job of some kind gives up.

    `reader` reads a caregiver's reply; `desk` reads a family's enquiry, and is
    keyword matching unless one is given. `writer` words the front desk's
    replies; with none, the fixed sentences are sent. `budget` holds the caps
    on model calls, and `writer_timeout` is how long a reply waits for a draft
    in real seconds (rule 30). `recruit` reads an applicant's answers: keyword
    matching unless one is given, whether or not a model is configured (spec
    008, section 3.3). `marker` holds a finished interview's two answers
    against the checklist; with none, keyword matching does (spec 009). `care`
    reads a typed report answer and what a client's family types, beside
    code's own reading; with none, the word lists read alone (spec 011)."""
    desk = desk or KeywordDeskReader()
    recruit = recruit or KeywordApplicantReader()
    budget = budget or spend.Budget()
    # What reads a caregiver's reply when the model is at a limit.
    keywords = RuleBasedReader()
    # A care reader that costs nothing would add nothing to the word lists.
    care_model = care if care is not None and care.uses_model else None

    async def read_conversation(db: Database, job: Job) -> Apply | None:
        """Read everything new in one chat, together, and act on it.

        1. Short read: the new messages, and what this person has open.
        2. No transaction: ask the reader what the messages mean.
        3. Returned step: lock, look again, and save the outcome.
        """
        conversation_id = UUID(job.payload["conversation_id"])
        async with db.transaction(job.tenant_id) as conn:
            messages = (
                await conn.execute(
                    text(
                        "SELECT id, body, sim FROM messages WHERE conversation_id = :c "
                        "AND direction = 'in' AND status = 'received' ORDER BY id"
                    ),
                    {"c": conversation_id},
                )
            ).all()
            if not messages:
                return None
            person_id, role = (
                await conn.execute(
                    text("SELECT c.person_id, p.role FROM conversations c "
                         "JOIN people p ON p.id = c.person_id WHERE c.id = :c"),
                    {"c": conversation_id},
                )
            ).one()
            if (role in ("enquirer", "family")
                    and any(message.sim is not None for message in messages)):
                if (await tenants.settings(conn, job.tenant_id)).get("sim_typed"):
                    # A scenario that tests reading and wording (spec 006,
                    # section 3.10, and spec 011, check 315): what the
                    # families' messages carry is left for their own
                    # bookkeeping, and their words are read.
                    messages = [_Typed(message.id, message.body) for message in messages]
            simulated = all(message.sim is not None for message in messages)
            # Who answers is decided by who wrote (spec 005, section 3.1): a
            # family that is not yet a client is answered by the front desk.
            seen = applying = care = None
            family = False
            # A model's reading of a family's messages: whether one is asked
            # for, whether the weekly question was the last thing said to
            # them, and which cap said no, if one did.
            ask_about_family = after_weekly = False
            family_spent = None
            turn = coordinator.Turn(shifts=tuple(message.id for message in messages))
            if role == "enquirer":
                seen = await front_desk.look(
                    conn, job.tenant_id, person_id, [message.body for message in messages],
                    uses_model=desk.uses_model, simulated=simulated, budget=budget,
                )
            elif role == "applicant":
                # Someone who wants to work here is interviewed by the recruiter
                # (spec 008, section 3.1).
                applying = await recruiter.look(
                    conn, job.tenant_id, person_id, uses_model=recruit.uses_model,
                    simulated=simulated, budget=budget)
            elif role == "family" and await care_family.is_a_clients(conn, person_id):
                # A client's family is answered by the care coordinator (spec
                # 010, section 3.10). Code reads them. With a care model set,
                # typed words that no list caught are read by it as well (spec
                # 011, section 3.6), never while the owner holds the chat.
                family = True
                if (care_model is not None and not simulated
                        and care_family.for_a_reader([message.body for message in messages])
                        and not await gateway.held(conn, person_id)):
                    ask_about_family = True
                    weekly = await care_weekly.open_for(
                        conn, person_id, newest=max(message.id for message in messages))
                    after_weekly = weekly is not None and weekly.last
                    took = await budget.take(conn, job.tenant_id)
                    family_spent = None if took == spend.OK else took
            else:
                # If the owner holds this chat, nothing is read: no model call is
                # spent, and the saving step below only keeps the messages for them.
                held = await gateway.held(conn, person_id)
                items = [] if held else await router.open_items(conn, job.tenant_id, person_id)
                closed_offer = None if items or held else await router.recently_closed_offer(
                    conn, job.tenant_id, person_id
                )
                # A caregiver with a report open, or a care case of theirs still
                # waiting, may be answering the coordinator (spec 010, section
                # 3.3). Which messages are whose is decided by code.
                if role == "caregiver" and not held:
                    care = await coordinator.look(conn, job.tenant_id, person_id)
                    turn = coordinator.split(care, messages, items)
                # A reader that costs nothing is not counted against the caps, and
                # neither is a message whose meaning the simulator already knows.
                # The coordinator's own messages are read by code.
                spent = None
                if turn.shifts and items and reader.uses_model and not simulated:
                    took = await budget.take(conn, job.tenant_id)
                    spent = None if took == spend.OK else took

        async def familys_message() -> Apply:
            bodies = [message.body for message in messages]
            read = None
            limit = family_spent
            if ask_about_family and limit is None:
                assert care_model is not None
                try:
                    read = await care_reading.familys_message(care_model, bodies, after_weekly)
                except Exception as error:
                    if not llm.at_its_limit(error):
                        raise
                    # The provider's own limit: the lists read this turn, now.
                    limit = spend.PROVIDER

            async def apply(conn: AsyncConnection) -> None:
                await care_family.handle_family(
                    conn, job.tenant_id, conversation_id, person_id,
                    [message.id for message in messages], bodies, read)
                if limit is not None:
                    await spend.say_once(conn, job.tenant_id, limit)

            return apply

        async def caregivers_reply() -> Apply:
            # The shift monitor's part of the batch: all of it, unless some or
            # all of it is the coordinator's.
            theirs = [message for message in messages if message.id in turn.shifts]
            bodies = [message.body for message in theirs]
            meant = [from_json(message.sim) for message in theirs if message.sim is not None]
            # Which limit stopped the model, if one did: a cap of ours, or the
            # provider's own.
            limit = spent
            interpretation = None
            if not theirs:
                pass
            elif items and len(meant) == len(theirs):
                # Every message came from the simulator, which knows what its people
                # mean. No reader is asked, so a simulated day costs nothing.
                interpretation = sim.meaning(meant[-1], items)
            elif items:
                if limit is None:
                    try:
                        interpretation = await interpret(reader, bodies, items)
                    except Exception as error:
                        if not llm.at_its_limit(error):
                            raise
                        # The provider refused for its rate limit. That is a
                        # limit like our own, not a failure to be tried again
                        # (spec 006, section 7).
                        limit = spend.PROVIDER
                if limit is not None:
                    # A limit is not a reason to give a reply to the owner
                    # (spec 007, rule 38): keywords read it, at once, as they
                    # read every reply when there is no key at all.
                    interpretation = await interpret(keywords, bodies, items)

            # Typed words about a shift found in the coordinator's batch are
            # the shift monitor's only if its reader found something in them.
            shift_handles = bool(theirs) and (
                not turn.shift_words
                or (interpretation is not None and interpretation.intent != UNCLEAR.intent))
            heard = coordinator.hear(turn, messages, shift_handles=shift_handles) \
                if turn.ours else None

            # A typed answer that no list caught, to a question that is open,
            # is read by the care model as well, once (spec 011, section 3.6).
            # Code's own reading is already made, and stands at any limit.
            care_limit = None
            if (care_model is not None and heard is not None and care is not None
                    and heard.may_be_read(care.report)):
                async with db.transaction(job.tenant_id) as conn:
                    took = await budget.take(conn, job.tenant_id)
                if took != spend.OK:
                    care_limit = took
                else:
                    try:
                        heard = heard.with_model(await care_reading.report_answer(
                            care_model, list(heard.bodies), care.report.asked))
                    except Exception as error:
                        if not llm.at_its_limit(error):
                            raise
                        care_limit = spend.PROVIDER

            async def apply(conn: AsyncConnection) -> None:
                for reached in dict.fromkeys((limit, care_limit)):
                    if reached is not None:
                        await spend.say_once(conn, job.tenant_id, reached)

                async def shift_reply() -> None:
                    await shift_monitor.handle_reply(
                        conn, job.tenant_id, conversation_id, person_id,
                        [message.id for message in theirs], bodies, items, interpretation,
                        closed_offer=closed_offer, held_when_read=held,
                    )

                if heard is None or care is None:
                    await shift_reply()
                    return

                async def as_today() -> None:
                    # Nothing was the coordinator's after all (its report
                    # closed while this was being read). A person's words are
                    # then handled as before there were reports, but never
                    # read as a reply to a shift: no reader was asked that.
                    # A simulated report answer is about no shift at all, so
                    # it is handled as a message with nothing open: the owner
                    # gets the words, and no offer or shift is touched.
                    open_now = [] if simulated else items
                    await shift_monitor.handle_reply(
                        conn, job.tenant_id, conversation_id, person_id, list(heard.ids),
                        list(heard.bodies), open_now, UNCLEAR if open_now else None,
                        closed_offer=None if simulated else closed_offer, held_when_read=held,
                    )

                await coordinator.handle_turn(
                    conn, job.tenant_id, conversation_id, person_id, care, heard,
                    shift_reply=shift_reply if shift_handles else None,
                    shares_messages=turn.shift_words,
                    as_today=as_today,
                )

            return apply

        with llm.collecting() as calls:
            try:
                if seen is not None:
                    apply = await front_desk.read(
                        desk, seen, job.tenant_id, conversation_id, person_id, messages,
                        wording=writer is not None)
                elif applying is not None:
                    apply = await recruiter.read(
                        recruit, applying, job.tenant_id, conversation_id, person_id, messages)
                elif family:
                    apply = await familys_message()
                else:
                    apply = await caregivers_reply()
            except Exception:
                # The job will be tried again. What the failed call cost is kept.
                async with db.transaction(job.tenant_id) as conn:
                    await spend.record(conn, job.tenant_id, calls)
                raise
        return _and_record(apply, job.tenant_id, calls)

    async def send_message(db: Database, job: Job) -> Apply | None:
        """Send one message from the outbox, worded by a model first if it was
        saved with a brief (spec 006, section 3.5).

        1. Short read: is there a brief, is the message still waiting, does the
           owner hold the chat? If a writer is to be asked, one call is taken
           from the caps; if a cap is spent, nobody is asked.
        2. No transaction and no lock: the writer words the brief, with its
           time limit, and code checks the draft. However that ends, the job
           goes on: a failed draft is not a failed send.
        3. Returned step: `_send`, which locks the person, looks again, and
           sends the draft that passed, or the fixed sentence.

        One person's sends run one at a time, oldest first, so a slow draft
        cannot let a later reply overtake it.
        """
        brief, names, spent = None, [], None
        if writer is not None:
            async with db.transaction(job.tenant_id) as conn:
                row = (
                    await conn.execute(
                        text("SELECT m.brief, m.status, c.human_control FROM messages m "
                             "JOIN conversations c ON c.id = m.conversation_id WHERE m.id = :id"),
                        {"id": job.payload["message_id"]},
                    )
                ).first()
                if (row is not None and row.brief is not None and row.status == "queued"
                        and not row.human_control):
                    took = await budget.take(conn, job.tenant_id)
                    if took == spend.OK:
                        brief = from_json(row.brief)
                        # A reply to a family never names a caregiver (rule 23).
                        names = [name for (name,) in await conn.execute(
                            text("SELECT name FROM people WHERE role = 'caregiver'"))]
                    else:
                        spent = took

        worded: Worded | None = None
        with llm.collecting() as calls:
            if brief is not None:
                worded = await drafts.word(writer, brief, names, timeout_seconds=writer_timeout)

        async def apply(conn: AsyncConnection) -> None:
            await _send(conn, job, worded, spent)

        return _and_record(apply, job.tenant_id, calls)

    async def mark_application(db: Database, job: Job) -> Apply | None:
        """Hold a finished interview's answers against the checklist (spec
        009, section 3.3): a short read, the marker with no transaction open,
        then the step that locks the person, looks again and saves."""
        with llm.collecting() as calls:
            try:
                apply = await marks.mark(db, job, marker, budget)
            except Exception:
                # The job will be tried again. What the failed call cost is kept.
                async with db.transaction(job.tenant_id) as conn:
                    await spend.record(conn, job.tenant_id, calls)
                raise
        return None if apply is None else _and_record(apply, job.tenant_id, calls)

    async def visit_note(conn: AsyncConnection, job: Job) -> None:
        """The note a family gets after a visit is decided (spec 011, section
        3.2). With a writer set it may be saved with a brief, to be worded in
        the send job like any other reply."""
        await care_notes.decide(conn, job.tenant_id, UUID(job.payload["report_id"]),
                                at_six=bool(job.payload.get("at_six")),
                                wording=writer is not None)

    plain: dict[str, Handler] = {
        "expire_sandbox": expire_sandbox,
        "next_wave": next_wave,
        "search_deadline": search_deadline,
        "shift_reminder": shift_timer,
        "shift_confirm_deadline": shift_timer,
        "shift_no_show": shift_timer,
        "shift_end": shift_timer,
        "report_close": report_close,
        "care_family_line": care_family_line,
        "visit_note": visit_note,
        "weekly_question": weekly_question,
        "weekly_close": weekly_close,
        "sim_report": sim_reports.act,
        "sim_care_owner": sim_reports.owner_acts,
        "sim_care_family": sim_reports.family_writes,
        "sim_care_weekly": sim_reports.weekly_writes,
        "sim_reply": sim.sim_reply,
        "sim_say": sim.sim_say,
        "sim_owner": sim_owner.act,
        "sim_family": sim_families.act,
        "sim_applicant": sim_applicants.act,
    }
    on_failure: dict[str, Handler] = {
        "read_conversation": conversation_unreadable,
        applications.MARKING: marks.gave_up,
        "next_wave": search_timer_failed,
        "search_deadline": search_timer_failed,
    }
    staged: dict[str, StagedHandler] = {
        "read_conversation": read_conversation,
        "send_message": send_message,
        applications.MARKING: mark_application,
    }
    return plain, staged, on_failure


@dataclass(frozen=True)
class _Typed:
    """A simulated family's message, read as if a person had typed it."""

    id: int
    body: str
    sim: None = None


def _and_record(apply: Apply, tenant_id: UUID, calls: list[llm.Call]) -> Apply:
    """The saving step, followed by a row for each model call the job made."""

    async def step(conn: AsyncConnection) -> None:
        await apply(conn)
        await spend.record(conn, tenant_id, calls)

    return step


async def conversation_unreadable(conn: AsyncConnection, job: Job) -> None:
    """Reading a chat failed on every attempt (the model was down, say). The
    person still gets an answer, and the owner is told."""
    conversation_id = UUID(job.payload["conversation_id"])
    row = (
        await conn.execute(
            text(
                "SELECT p.id, p.language, p.role FROM conversations c JOIN people p "
                "ON p.id = c.person_id WHERE c.id = :c"
            ),
            {"c": conversation_id},
        )
    ).one()
    await lock_person(conn, row.id)
    if await gateway.held(conn, row.id):
        # The owner has the chat (rule 17): keep the messages for them, say nothing.
        await shift_monitor.hold_messages(conn, job.tenant_id, row.id, conversation_id)
        return
    unread = (
        await conn.execute(
            text(
                "UPDATE messages SET status = 'failed' WHERE conversation_id = :c "
                "AND direction = 'in' AND status = 'received' RETURNING id, body"
            ),
            {"c": conversation_id},
        )
    ).all()
    if not unread:
        return
    bodies = [m.body for m in sorted(unread, key=lambda m: m.id)]
    # An applicant is only ever sent one of the recruiter's own sentences.
    sentence = "recruit_received" if row.role == "applicant" else "coordinator_will_reply"
    await gateway.queue_reply(
        conn, job.tenant_id, conversation_id,
        render(sentence, row.language),
        reason="The message could not be read, so a person will reply",
        not_if_just_said=True,
    )
    await events.record(
        conn, job.tenant_id, "owner.notified", subject_type="conversation",
        subject_id=str(conversation_id),
        reason="A message could not be read after several attempts",
        data={"person_id": str(row.id), "messages": bodies},
    )
    case_id = await cases.note_chat(conn, job.tenant_id, row.id,
                                    "A message could not be read after several attempts", bodies)
    if row.role == "enquirer":
        await front_desk.unreadable(conn, job.tenant_id, row.id, case_id)


async def search_timer_failed(conn: AsyncConnection, job: Job) -> None:
    """A search timer kept failing. Do not leave the shift searching for ever."""
    await shift_monitor.escalate(
        conn, job.tenant_id, UUID(job.payload["shift_id"]),
        "A search timer failed, so the shift was handed to the owner",
    )


async def report_close(conn: AsyncConnection, job: Job) -> None:
    """A report's closing time (spec 010, section 3.2)."""
    await coordinator.close_report(conn, job.tenant_id, UUID(job.payload["report_id"]))


async def weekly_question(conn: AsyncConnection, job: Job) -> None:
    """A client's weekly timer (spec 011, section 3.3): ask the family how the
    care has been, or record why not, and set next week's timer."""
    await care_weekly.due(conn, job.tenant_id, UUID(job.payload["client_id"]),
                          int(job.payload["week"]), job.payload["due_at"])


async def weekly_close(conn: AsyncConnection, job: Job) -> None:
    """A weekly question's closing time: unanswered, it is closed."""
    await care_weekly.close(conn, job.tenant_id, UUID(job.payload["question_id"]))


async def care_family_line(conn: AsyncConnection, job: Job) -> None:
    """The owner's time to deal with a care case is up (spec 010, section 3.9)."""
    await care_family.line_due(conn, job.tenant_id, UUID(job.payload["case_id"]),
                               moved=bool(job.payload.get("moved")))


async def shift_timer(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.shift_timer(
        conn, job.tenant_id, job.kind, UUID(job.payload["shift_id"]),
        UUID(job.payload["caregiver_id"]),
        # Timers set before bookings were numbered belong to booking 0.
        job.payload.get("booking", 0),
    )


async def next_wave(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.wave_timer(
        conn, job.tenant_id, UUID(job.payload["shift_id"]), job.payload["round"]
    )


async def search_deadline(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.deadline_timer(
        conn, job.tenant_id, UUID(job.payload["shift_id"]), job.payload["round"]
    )


async def _said_a_moment_ago(conn: AsyncConnection, message_id: int) -> bool:
    """Has this chat already been sent the same words, within a minute of this
    message being queued? A reply a model reworded is compared by the fixed
    sentence it was worded from."""
    return (
        await conn.execute(
            text(
                """
                SELECT 1 FROM messages m
                JOIN messages o ON o.conversation_id = m.conversation_id AND o.id <> m.id
                    AND o.direction = 'out' AND o.status = 'sent'
                    AND COALESCE(o.brief->>'fixed', o.body) = COALESCE(m.brief->>'fixed', m.body)
                    AND o.occurred_at > m.occurred_at - interval '1 minute'
                    AND o.occurred_at < m.occurred_at + interval '1 minute'
                WHERE m.id = :id LIMIT 1
                """
            ),
            {"id": message_id},
        )
    ).first() is not None


# What the timeline says about a reply a writer was asked to word.
WORDED = "Worded by a language model, then checked."
NOT_WORDED = {
    "timeout": "The model did not answer in time. The fixed sentence went.",
    "error": "The model could not be reached. The fixed sentence went.",
    "limit": "The model's provider is taking no more calls for now. The fixed sentence went.",
}


async def _send(conn: AsyncConnection, job: Job, worded: Worded | None = None,
                spent: str | None = None) -> None:
    """Send one message from the outbox: the draft that passed the check if
    there is one, otherwise the words it was saved with.

    Takeover is checked here, at the last moment: if a person has taken the chat
    since the reply was queued, the reply is cancelled, not sent. The owner's
    own messages are the one thing that does go out to a held chat.

    The person is locked first. A takeover holds the same lock, so a send and
    a takeover of one chat happen one after the other, never at once: either
    the message is out before the owner has the chat, or the send sees the chat
    is held and cancels. Without the lock a reply could slip out in the moment
    between the takeover starting and being saved.

    A message marked "once" is also cancelled if the same words went to this
    chat within a minute of it. The decision that queued it looked for that
    too, but could not see a message that another decision was saving at the
    same moment. Here it can: this person's sends happen one after the other.

    The row stays locked while the channel is called, so two workers can never
    send the same message. If the worker dies after the channel accepted the
    message but before this transaction commits, the retry sends it again; that
    is rare and harmless, because no decision depends on exactly-once delivery.
    """
    person_id = (
        await conn.execute(
            text("SELECT c.person_id FROM messages m JOIN conversations c "
                 "ON c.id = m.conversation_id WHERE m.id = :id"),
            {"id": job.payload["message_id"]},
        )
    ).scalar_one_or_none()
    if person_id is None:
        return
    await lock_person(conn, person_id)
    row = (
        await conn.execute(
            text(
                """
                SELECT m.id, m.status, m.body, m.conversation_id, m.by_owner,
                       c.channel, c.external_id, c.human_control
                FROM messages m
                JOIN conversations c ON c.id = m.conversation_id
                WHERE m.id = :id
                FOR UPDATE OF m
                """
            ),
            {"id": job.payload["message_id"]},
        )
    ).first()
    if row is None or row.status != "queued":
        return

    if row.human_control and not row.by_owner:
        await conn.execute(
            text("UPDATE messages SET status = 'cancelled' WHERE id = :id"), {"id": row.id}
        )
        await events.record(
            conn,
            job.tenant_id,
            "message.cancelled",
            subject_type="message",
            subject_id=str(row.id),
            reason="A person has taken over this chat",
            data={"conversation_id": str(row.conversation_id)},
        )
        return

    if job.payload.get("once") and await _said_a_moment_ago(conn, row.id):
        await conn.execute(
            text("UPDATE messages SET status = 'cancelled' WHERE id = :id"), {"id": row.id}
        )
        await events.record(
            conn,
            job.tenant_id,
            "message.cancelled",
            subject_type="message",
            subject_id=str(row.id),
            reason="The same words went to this chat a moment ago",
            data={"conversation_id": str(row.conversation_id)},
        )
        return

    body = row.body
    about = {"conversation_id": str(row.conversation_id)}

    async def step(type: str, reason: str, **data: str) -> None:
        await events.record(conn, job.tenant_id, type, subject_type="message",
                            subject_id=str(row.id), reason=reason, data={**about, **data})

    if spent is not None:
        await spend.say_once(conn, job.tenant_id, spent)
    if worded is not None and worded.text is not None:
        body = worded.text
        await conn.execute(
            text("UPDATE messages SET body = :body, worded = true WHERE id = :id"),
            {"body": body, "id": row.id},
        )
        await step("message.worded", WORDED, body=body)
    elif worded is not None and worded.outcome == "refused":
        # The owner can see what the model tried to say, and why it did not go.
        # Past the limit a draft is refused whatever it says, so only its
        # start is kept: one runaway draft must not fill the timeline.
        draft = worded.draft or ""
        if len(draft) > drafts.MAX_LENGTH:
            draft = draft[:drafts.MAX_LENGTH] + "…"
        await step("message.draft_refused",
                   f"The model's draft was not sent: {worded.why}. The fixed sentence went.",
                   draft=draft, rule=worded.rule or "")
    elif worded is not None:
        await step("message.not_worded", NOT_WORDED[worded.outcome], outcome=worded.outcome)

    await channels.send(row.channel, row.external_id, body)
    await conn.execute(
        text(
            "UPDATE messages SET status = 'sent', sent_at = tenant_now(:t) WHERE id = :id"
        ),
        {"t": job.tenant_id, "id": row.id},
    )
    await events.record(
        conn,
        job.tenant_id,
        "message.sent",
        subject_type="message",
        subject_id=str(row.id),
        data={"conversation_id": str(row.conversation_id), "channel": row.channel},
    )


async def expire_sandbox(conn: AsyncConnection, job: Job) -> None:
    """Delete a visitor's private copy of the demo agency."""
    await conn.execute(
        text("DELETE FROM tenants WHERE id = :t AND kind = 'sandbox'"), {"t": job.tenant_id}
    )
