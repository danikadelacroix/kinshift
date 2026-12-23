"""Number each booking of a shift (spec 004, a bug the simulated owner found).

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UPGRADE = [
    # A timer used to ask only "is this shift still this person's?". Once an
    # owner can give a shift back to someone who held it before, that is not
    # enough: their timers from the first time are still waiting. Each time a
    # shift is given to someone the number goes up, and a timer set for an
    # earlier booking does nothing. Timers already waiting carry no number and
    # count as booking 0, which is what every existing shift has.
    "ALTER TABLE shifts ADD COLUMN booking integer NOT NULL DEFAULT 0",
]

DOWNGRADE = [
    "ALTER TABLE shifts DROP COLUMN booking",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
