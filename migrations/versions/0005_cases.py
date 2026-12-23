"""Cases for the owner, and the owner's own messages (spec 004).

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UPGRADE = [
    # One thing waiting for the owner. The timeline says what happened; this
    # table says what is still waiting, and how each thing ended.
    """
    CREATE TABLE cases (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        -- Only for listing cases in the order they were opened: two cases can
        -- be opened in the same transaction, at the same tenant time.
        seq bigserial NOT NULL,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        kind text NOT NULL CHECK (kind IN ('uncovered_shift', 'condition', 'chat')),
        status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
        shift_id uuid REFERENCES shifts (id) ON DELETE CASCADE,
        offer_id uuid REFERENCES offers (id) ON DELETE CASCADE,
        person_id uuid REFERENCES people (id) ON DELETE CASCADE,
        reason text NOT NULL,
        -- Each moment added to the case: [{"at", "reason", "messages"}, ...]
        notes jsonb NOT NULL DEFAULT '[]',
        outcome text,
        opened_at timestamptz NOT NULL,
        closed_at timestamptz,
        CHECK ((kind = 'uncovered_shift' AND shift_id IS NOT NULL)
            OR (kind = 'condition' AND shift_id IS NOT NULL AND offer_id IS NOT NULL
                AND person_id IS NOT NULL)
            OR (kind = 'chat' AND person_id IS NOT NULL)),
        CHECK ((status = 'closed') = (closed_at IS NOT NULL))
    )
    """,
    # At most one open case per shift, per offer and per chat, kept by the
    # database itself, like the one-accepted-offer rule.
    """
    CREATE UNIQUE INDEX cases_one_open_per_shift ON cases (shift_id)
    WHERE status = 'open' AND kind = 'uncovered_shift'
    """,
    """
    CREATE UNIQUE INDEX cases_one_open_per_offer ON cases (offer_id)
    WHERE status = 'open' AND kind = 'condition'
    """,
    """
    CREATE UNIQUE INDEX cases_one_open_per_chat ON cases (person_id)
    WHERE status = 'open' AND kind = 'chat'
    """,
    "CREATE INDEX cases_inbox ON cases (tenant_id, status, seq)",
    "ALTER TABLE cases ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE cases FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY tenant_isolation ON cases
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    """,
    # The owner's own words. Everything else that goes out is a fixed template.
    "ALTER TABLE messages ADD COLUMN by_owner boolean NOT NULL DEFAULT false",
    # The console makes up an id for each message it sends, so a retry is saved once.
    """
    CREATE UNIQUE INDEX messages_owner_once ON messages (conversation_id, external_message_id)
    WHERE direction = 'out' AND external_message_id IS NOT NULL
    """,
    # 'held': it arrived while the owner held the chat, so the agent never reads it.
    "ALTER TABLE messages DROP CONSTRAINT messages_status_check",
    """
    ALTER TABLE messages ADD CONSTRAINT messages_status_check CHECK (status IN (
        'received', 'processed', 'held', 'queued', 'sent', 'cancelled', 'failed'))
    """,
]

DOWNGRADE = [
    # Forcing is lifted for a moment so the owner role can see the rows it has
    # to change before the old rule goes back.
    "ALTER TABLE messages NO FORCE ROW LEVEL SECURITY",
    "UPDATE messages SET status = 'processed' WHERE status = 'held'",
    "ALTER TABLE messages FORCE ROW LEVEL SECURITY",
    "ALTER TABLE messages DROP CONSTRAINT messages_status_check",
    """
    ALTER TABLE messages ADD CONSTRAINT messages_status_check CHECK (status IN (
        'received', 'processed', 'queued', 'sent', 'cancelled', 'failed'))
    """,
    "DROP INDEX messages_owner_once",
    "ALTER TABLE messages DROP COLUMN by_owner",
    "DROP TABLE cases",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
