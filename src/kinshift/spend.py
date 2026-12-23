"""What model calls may cost, and what is kept about each one (spec 006,
sections 3.6 and 3.7).

Two caps are counted here. A third, the one that bounds money for certain, is
set by the owner at the provider and is not in this code at all.
"""

from collections.abc import Callable, Sequence
from datetime import date
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, tenants
from kinshift.llm import Call

# What `Budget.take` answers: the call was counted, or which cap is spent.
OK, SANDBOX, SITE = "ok", "sandbox", "site"
# Not one of ours: the provider refused a call for its own rate limit.
PROVIDER = "provider"

SPENT = {
    SANDBOX: "This sandbox has used its model calls. From here, keywords read and fixed "
             "sentences are sent.",
    SITE: "The site has used its model calls for today. Until tomorrow, keywords read and "
          "fixed sentences are sent.",
    PROVIDER: "The model's provider is taking no more calls for now, so keywords read this "
              "message. It is asked again at the next one.",
}


class Budget:
    """The caps on model calls (rule 32).

    Each sandbox has its own, kept on its row in the database. The whole site
    has one for each day, kept here in memory like the other limits on
    strangers: it is right only while there is one process, and it starts again
    when the app restarts. The provider's own limit is the real ceiling.
    """

    def __init__(self, daily_cap: int | None = None,
                 today: Callable[[], date] = date.today) -> None:
        self.daily_cap = daily_cap
        # The real date, not an agency's clock: this guards real money.
        self._today = today
        self._day: date | None = None
        self._used = 0

    async def take(self, conn: AsyncConnection, tenant_id: UUID) -> str:
        """Count one call against both caps. If either is spent, nothing is
        counted and its name is returned."""
        day = self._today()
        if day != self._day:
            self._day, self._used = day, 0
        if self.daily_cap is not None and self._used >= self.daily_cap:
            return SITE
        if not await tenants.take_model_call(conn, tenant_id):
            return SANDBOX
        self._used += 1
        return OK


async def say_once(conn: AsyncConnection, tenant_id: UUID, cap: str) -> None:
    """Put on the timeline that a cap is spent, the first time it matters to
    this agency. Later turns are quieter: the step of each reply says enough."""
    said = (
        await conn.execute(
            text("SELECT 1 FROM events WHERE type = 'model.limit_reached' "
                 "AND data ->> 'cap' = :cap LIMIT 1"), {"cap": cap})
    ).first()
    if said is None:
        await events.record(conn, tenant_id, "model.limit_reached", subject_type="tenant",
                            subject_id=str(tenant_id), reason=SPENT[cap], data={"cap": cap})


async def record(conn: AsyncConnection, tenant_id: UUID, calls: Sequence[Call]) -> None:
    """Keep what each call cost. Never its text: there is no column for it."""
    if not calls:
        return
    await conn.execute(
        text("INSERT INTO model_calls (tenant_id, kind, model, milliseconds, tokens_in, "
             "tokens_out, outcome) VALUES (:t, :kind, :model, :ms, :tokens_in, :tokens_out, "
             ":outcome)"),
        [{"t": tenant_id, "kind": call.kind, "model": call.model[:80], "ms": call.milliseconds,
          "tokens_in": call.tokens_in, "tokens_out": call.tokens_out,
          "outcome": call.outcome[:40]} for call in calls],
    )
