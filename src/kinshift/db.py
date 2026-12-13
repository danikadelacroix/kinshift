"""Database access.

Every read or write of an agency's data goes through `Database.transaction(tenant_id)`.
That sets the tenant for the transaction, and Postgres row-level security then
hides every other agency's rows. A transaction opened without a tenant can see
only the system tables (tenants, jobs).
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

# How many transactions the current task has open. A model call must never
# happen while this is above zero: it would hold locks for seconds.
_open_transactions: ContextVar[int] = ContextVar("open_transactions", default=0)


def in_transaction() -> bool:
    return _open_transactions.get() > 0


class Database:
    def __init__(self, url: str, *, pooled: bool = True) -> None:
        self.engine = (
            create_async_engine(url) if pooled else create_async_engine(url, poolclass=NullPool)
        )

    @asynccontextmanager
    async def transaction(self, tenant_id: UUID | None = None) -> AsyncIterator[AsyncConnection]:
        async with self.engine.begin() as conn:
            token = _open_transactions.set(_open_transactions.get() + 1)
            try:
                if tenant_id is not None:
                    await set_tenant(conn, tenant_id)
                yield conn
            finally:
                _open_transactions.reset(token)

    async def dispose(self) -> None:
        await self.engine.dispose()


async def set_tenant(conn: AsyncConnection, tenant_id: UUID) -> None:
    """Scope the rest of this transaction to one tenant."""
    await conn.execute(
        text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant_id)}
    )


def to_json(value: Any) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


def from_json(value: Any) -> Any:
    """jsonb usually arrives decoded; tolerate a driver that hands back text."""
    return json.loads(value) if isinstance(value, (str, bytes)) else value
