"""Row locks, and the one order they are taken in.

The person, then the shift, then the case. Every path that needs more than one
of them takes them in that order, so two transactions can never each hold what
the other is waiting for.

- The person's lock makes everything about one person happen one step at a
  time: their replies, an owner assigning them, an owner taking over their chat.
- The shift's lock (`shift_monitor.lock_shift`) does the same for one shift.
- A shift's cases are only touched while that shift is locked, and a chat case
  only while its person is locked (`cases.must_be_open` locks the case row last).
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def lock_person(conn: AsyncConnection, person_id: UUID) -> None:
    """Wait for anything else being done about this person, then hold them.

    FOR NO KEY UPDATE, not FOR UPDATE: two callers still wait for each other,
    but a transaction that only adds a row pointing at this person (an offer, a
    message, a case) is not made to wait. With FOR UPDATE that insert would
    queue behind this lock from inside a transaction already holding a shift,
    which is a lock taken in the wrong order by accident.
    """
    await conn.execute(text("SELECT 1 FROM people WHERE id = :p FOR NO KEY UPDATE"),
                       {"p": person_id})
