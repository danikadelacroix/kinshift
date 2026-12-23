"""A model words the front desk's replies, and every model call is recorded (spec 006).

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

UPGRADE = [
    # What a writer is given to word this reply from (section 3.3). It is made
    # by code from checked values, so it holds nothing a person typed. NULL
    # means the fixed sentence in `body` is sent as it is.
    "ALTER TABLE messages ADD COLUMN brief jsonb",
    # True once a model's draft passed the check and replaced the fixed sentence.
    "ALTER TABLE messages ADD COLUMN worded boolean NOT NULL DEFAULT false",
    # One row for each call to a model. There is no column for what was sent or
    # received, and the three columns of words are kept to short labels by the
    # database itself (rule 33).
    """
    CREATE TABLE model_calls (
        id bigserial PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        kind text NOT NULL CHECK (kind IN ('reader', 'writer')),
        model text NOT NULL CHECK (char_length(model) <= 80),
        milliseconds integer NOT NULL,
        tokens_in integer,
        tokens_out integer,
        -- ok, timeout, error, limit (the provider refused for its rate limit),
        -- not json (the model wrote something that is not a form), or
        -- "refused: " and the rule that refused the draft.
        outcome text NOT NULL CHECK (char_length(outcome) <= 40),
        -- Real time, not the agency's clock: this is a record of real money.
        at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX model_calls_by_tenant ON model_calls (tenant_id, id)",
    "ALTER TABLE model_calls ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE model_calls FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY tenant_isolation ON model_calls
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    """,
]

DOWNGRADE = [
    "DROP TABLE model_calls",
    "ALTER TABLE messages DROP COLUMN worded",
    "ALTER TABLE messages DROP COLUMN brief",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
