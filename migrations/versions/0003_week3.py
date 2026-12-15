"""Week 3: fixes from the week 2 review, and columns for reminders and check-in.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UPGRADE = [
    # A replacement who later cancels: their accepted offer is closed as 'cancelled',
    # so the one-accepted-offer-per-shift rule lets the next person be confirmed.
    "ALTER TABLE offers DROP CONSTRAINT offers_status_check",
    """
    ALTER TABLE offers ADD CONSTRAINT offers_status_check CHECK (status IN (
        'sent', 'accepted', 'declined', 'conditional', 'withdrawn', 'expired', 'cancelled'))
    """,
    """
    ALTER TABLE shifts
        -- Goes up by one each time a search starts. Timers carry the number they
        -- were set in, so a timer left over from an earlier search does nothing.
        ADD COLUMN search_round integer NOT NULL DEFAULT 0,
        -- Everyone who has given this shift up, so none of them is asked to cover it.
        ADD COLUMN gave_up_ids uuid[] NOT NULL DEFAULT '{}',
        -- Why the shift was opened: 'cancelled', 'no_confirmation' or 'no_show'.
        ADD COLUMN opened_because text,
        ADD COLUMN reminded_at timestamptz,
        ADD COLUMN confirmed_at timestamptz,
        ADD COLUMN checked_in_at timestamptz,
        ADD COLUMN checked_out_at timestamptz
    """,
    # Only set on messages sent by the simulator: what the simulated person meant.
    "ALTER TABLE messages ADD COLUMN sim jsonb",
]

DOWNGRADE = [
    "ALTER TABLE messages DROP COLUMN sim",
    """
    ALTER TABLE shifts
        DROP COLUMN search_round, DROP COLUMN gave_up_ids, DROP COLUMN opened_because,
        DROP COLUMN reminded_at, DROP COLUMN confirmed_at, DROP COLUMN checked_in_at,
        DROP COLUMN checked_out_at
    """,
    "UPDATE offers SET status = 'withdrawn' WHERE status = 'cancelled'",
    "ALTER TABLE offers DROP CONSTRAINT offers_status_check",
    """
    ALTER TABLE offers ADD CONSTRAINT offers_status_check CHECK (status IN (
        'sent', 'accepted', 'declined', 'conditional', 'withdrawn', 'expired'))
    """,
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
