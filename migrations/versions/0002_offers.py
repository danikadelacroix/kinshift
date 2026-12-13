"""Offers, and the search state on a shift.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE offers (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        shift_id uuid NOT NULL REFERENCES shifts (id) ON DELETE CASCADE,
        caregiver_id uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
        wave integer NOT NULL,
        status text NOT NULL DEFAULT 'sent' CHECK (status IN (
            'sent', 'accepted', 'declined', 'conditional', 'withdrawn', 'expired')),
        score double precision NOT NULL,
        reason text NOT NULL,
        created_at timestamptz NOT NULL,
        closed_at timestamptz,
        UNIQUE (shift_id, caregiver_id)
    )
    """,
    # Rule 1, enforced by the database itself: however the code behaves, a
    # second accepted offer for the same shift cannot be saved.
    "CREATE UNIQUE INDEX offers_one_accepted ON offers (shift_id) WHERE status = 'accepted'",
    "CREATE INDEX offers_caregiver ON offers (caregiver_id, status)",
    "ALTER TABLE offers ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE offers FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY tenant_isolation ON offers
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    """,
    """
    ALTER TABLE shifts
        ADD COLUMN search_deadline timestamptz,
        ADD COLUMN search_wave integer NOT NULL DEFAULT 0,
        ADD COLUMN cancelled_by uuid REFERENCES people (id) ON DELETE SET NULL,
        ADD COLUMN escalation_reason text
    """,
    # How many times in a row this person's reply could not be understood.
    "ALTER TABLE conversations ADD COLUMN unclear_count integer NOT NULL DEFAULT 0",
    # Model calls made so far, to cap what a sandbox visitor can spend.
    "ALTER TABLE tenants ADD COLUMN model_calls integer NOT NULL DEFAULT 0",
]

DOWNGRADE = [
    "ALTER TABLE tenants DROP COLUMN model_calls",
    "ALTER TABLE conversations DROP COLUMN unclear_count",
    """
    ALTER TABLE shifts
        DROP COLUMN search_deadline, DROP COLUMN search_wave,
        DROP COLUMN cancelled_by, DROP COLUMN escalation_reason
    """,
    "DROP TABLE offers",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
