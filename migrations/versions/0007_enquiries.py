"""The front desk: a new kind of person, and their enquiries (spec 005).

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

UPGRADE = [
    # An enquirer is someone who is not yet a client: a family looking for care.
    "ALTER TABLE people DROP CONSTRAINT people_role_check",
    """
    ALTER TABLE people ADD CONSTRAINT people_role_check CHECK (role IN (
        'caregiver', 'family', 'owner', 'applicant', 'enquirer'))
    """,
    """
    CREATE TABLE enquiries (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        -- Only for listing enquiries in the order they were opened.
        seq bigserial NOT NULL,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        person_id uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
        stage text NOT NULL DEFAULT 'collecting' CHECK (stage IN (
            'collecting', 'choosing', 'booked', 'handed_over', 'closed')),
        -- What is known so far: hours, area, start, who, preference.
        details jsonb NOT NULL DEFAULT '{}',
        -- What the front desk last asked (a detail, or 'time'), so the next
        -- reply can be read as its answer; and whether it has asked it twice.
        asked text,
        asked_twice boolean NOT NULL DEFAULT false,
        preference_asked boolean NOT NULL DEFAULT false,
        -- The price last told, and the hours it was for (rule 21).
        price_told integer,
        price_hours text,
        -- The two callback times on offer, while the person is choosing.
        offered jsonb NOT NULL DEFAULT '[]',
        callback_at timestamptz,
        handed_over_because text,
        outcome text CHECK (outcome IN ('won', 'lost', 'not_served')),
        opened_at timestamptz NOT NULL,
        closed_at timestamptz,
        CHECK ((stage = 'closed') = (closed_at IS NOT NULL)),
        CHECK ((stage = 'closed') = (outcome IS NOT NULL)),
        CHECK (stage <> 'booked' OR callback_at IS NOT NULL)
    )
    """,
    # Rule 25, kept by the database itself: one open enquiry for a person, and
    # one enquiry at a callback time.
    """
    CREATE UNIQUE INDEX enquiries_one_open_per_person ON enquiries (person_id)
    WHERE stage <> 'closed'
    """,
    """
    CREATE UNIQUE INDEX enquiries_one_per_callback ON enquiries (tenant_id, callback_at)
    WHERE callback_at IS NOT NULL AND stage <> 'closed'
    """,
    "CREATE INDEX enquiries_list ON enquiries (tenant_id, stage, seq)",
    "ALTER TABLE enquiries ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE enquiries FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY tenant_isolation ON enquiries
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    """,
]

DOWNGRADE = [
    "DROP TABLE enquiries",
    # Forcing is lifted for a moment so the owner role can see the rows it has
    # to remove before the old rule goes back. Their chats go with them.
    "ALTER TABLE people NO FORCE ROW LEVEL SECURITY",
    "DELETE FROM people WHERE role = 'enquirer'",
    "ALTER TABLE people FORCE ROW LEVEL SECURITY",
    "ALTER TABLE people DROP CONSTRAINT people_role_check",
    """
    ALTER TABLE people ADD CONSTRAINT people_role_check CHECK (role IN (
        'caregiver', 'family', 'owner', 'applicant'))
    """,
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
