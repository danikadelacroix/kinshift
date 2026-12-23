"""Asking again: an offer belongs to one search of a shift (spec 004, section 3.5).

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UPGRADE = [
    # Which search of the shift this offer was made in (shifts.search_round).
    # Offers made before this migration all count as the first search. They are
    # not filled in from the shift: row-level security is forced on this table,
    # so even the owner role running this migration can see no rows.
    "ALTER TABLE offers ADD COLUMN round integer NOT NULL DEFAULT 1",
    # Was: one offer per person per shift, ever. Now: one per person per search,
    # so someone who never got to answer can be asked again in a later search.
    "ALTER TABLE offers DROP CONSTRAINT offers_shift_id_caregiver_id_key",
    """
    ALTER TABLE offers ADD CONSTRAINT offers_once_per_search
        UNIQUE (shift_id, caregiver_id, round)
    """,
]

DOWNGRADE = [
    # The old rule allows one offer per person per shift, so only each person's
    # latest offer can be kept. Forcing is lifted for a moment so the owner role
    # can see the rows it has to remove.
    "ALTER TABLE offers NO FORCE ROW LEVEL SECURITY",
    """
    DELETE FROM offers a USING offers b
    WHERE a.shift_id = b.shift_id AND a.caregiver_id = b.caregiver_id AND a.round < b.round
    """,
    "ALTER TABLE offers FORCE ROW LEVEL SECURITY",
    "ALTER TABLE offers DROP CONSTRAINT offers_once_per_search",
    "ALTER TABLE offers ADD CONSTRAINT offers_shift_id_caregiver_id_key "
    "UNIQUE (shift_id, caregiver_id)",
    "ALTER TABLE offers DROP COLUMN round",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
