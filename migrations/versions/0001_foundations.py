"""Foundations: tenants and their clocks, people, shifts, chats, events, jobs.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Tables that hold one agency's data. Each gets row-level security, so a query
# can only ever see the rows of the tenant set for the current transaction.
TENANT_TABLES = ["people", "clients", "shifts", "conversations", "messages", "events"]

# asyncpg runs one statement per call, so every statement is its own string.
UPGRADE = [
    # --- system tables (no row-level security; only worker and API plumbing read them) ---
    """
    CREATE TABLE tenants (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name text NOT NULL,
        kind text NOT NULL CHECK (kind IN ('agency', 'sandbox', 'test')),
        timezone text NOT NULL DEFAULT 'Asia/Kolkata',
        clock_mode text NOT NULL DEFAULT 'real' CHECK (clock_mode IN ('real', 'scaled', 'manual')),
        clock_scale double precision NOT NULL DEFAULT 1 CHECK (clock_scale > 0),
        clock_epoch_real timestamptz NOT NULL DEFAULT now(),
        clock_epoch_virtual timestamptz NOT NULL DEFAULT now(),
        clock_manual_now timestamptz,
        settings jsonb NOT NULL DEFAULT '{}',
        access_token_hash text UNIQUE,
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz,
        CHECK (clock_mode <> 'manual' OR clock_manual_now IS NOT NULL)
    )
    """,
    # Every tenant has its own clock. Real agencies run on real time, a sandbox
    # runs fast, and tests set the time by hand.
    """
    CREATE FUNCTION tenant_now(t uuid) RETURNS timestamptz
    LANGUAGE sql STABLE AS $$
        SELECT CASE clock_mode
            WHEN 'real' THEN now()
            WHEN 'scaled' THEN clock_epoch_virtual + (now() - clock_epoch_real) * clock_scale
            ELSE clock_manual_now
        END
        FROM tenants WHERE id = t
    $$
    """,
    """
    CREATE TABLE jobs (
        id bigserial PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        kind text NOT NULL,
        payload jsonb NOT NULL DEFAULT '{}',
        status text NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued', 'running', 'done', 'failed')),
        run_at timestamptz,
        lock_key text,
        dedupe_key text,
        attempts integer NOT NULL DEFAULT 0,
        max_attempts integer NOT NULL DEFAULT 5,
        locked_until timestamptz,
        last_error text,
        created_at timestamptz NOT NULL DEFAULT now(),
        finished_at timestamptz
    )
    """,
    "CREATE INDEX jobs_claim ON jobs (status, id)",
    "CREATE INDEX jobs_lock_key ON jobs (tenant_id, lock_key) WHERE lock_key IS NOT NULL",
    """
    CREATE UNIQUE INDEX jobs_dedupe ON jobs (tenant_id, dedupe_key)
    WHERE status = 'queued' AND dedupe_key IS NOT NULL
    """,
    # --- tenant tables ---
    """
    CREATE TABLE people (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        role text NOT NULL CHECK (role IN ('caregiver', 'family', 'owner', 'applicant')),
        name text NOT NULL,
        phone text,
        language text NOT NULL DEFAULT 'hinglish',
        pincode text,
        attrs jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, phone)
    )
    """,
    """
    CREATE TABLE clients (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        name text NOT NULL,
        pincode text,
        family_id uuid REFERENCES people (id) ON DELETE SET NULL,
        prefs jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE shifts (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        client_id uuid NOT NULL REFERENCES clients (id) ON DELETE CASCADE,
        caregiver_id uuid REFERENCES people (id) ON DELETE SET NULL,
        starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL,
        status text NOT NULL DEFAULT 'scheduled' CHECK (status IN (
            'scheduled', 'open', 'searching', 'confirmed', 'checked_in',
            'completed', 'escalated', 'unfilled', 'cancelled')),
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK (ends_at > starts_at)
    )
    """,
    "CREATE INDEX shifts_tenant_start ON shifts (tenant_id, starts_at)",
    "CREATE INDEX shifts_caregiver ON shifts (caregiver_id, starts_at)",
    """
    CREATE TABLE conversations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        person_id uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
        channel text NOT NULL CHECK (channel IN ('web', 'sim', 'telegram', 'whatsapp')),
        external_id text NOT NULL,
        human_control boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, channel, external_id)
    )
    """,
    """
    CREATE TABLE messages (
        id bigserial PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        conversation_id uuid NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
        direction text NOT NULL CHECK (direction IN ('in', 'out')),
        kind text NOT NULL DEFAULT 'text' CHECK (kind IN ('text', 'voice')),
        body text NOT NULL,
        external_message_id text,
        status text NOT NULL CHECK (status IN (
            'received', 'processed', 'queued', 'sent', 'cancelled', 'failed')),
        occurred_at timestamptz NOT NULL,
        sent_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX messages_conversation ON messages (conversation_id, id)",
    # A channel may deliver the same message twice; this makes the second one a no-op.
    """
    CREATE UNIQUE INDEX messages_inbound_once ON messages (conversation_id, external_message_id)
    WHERE direction = 'in' AND external_message_id IS NOT NULL
    """,
    """
    CREATE TABLE events (
        id bigserial PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        type text NOT NULL,
        subject_type text,
        subject_id text,
        reason text,
        data jsonb NOT NULL DEFAULT '{}',
        occurred_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX events_tenant ON events (tenant_id, id)",
]

for _table in TENANT_TABLES:
    UPGRADE += [
        f"ALTER TABLE {_table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {_table} FORCE ROW LEVEL SECURITY",
        f"""
        CREATE POLICY tenant_isolation ON {_table}
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """,
    ]

# The app connects as kinshift_app: not a superuser, not the table owner, so it
# cannot bypass the policies above.
UPGRADE.append(
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kinshift_app') THEN
            GRANT USAGE ON SCHEMA public TO kinshift_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO kinshift_app;
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO kinshift_app;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO kinshift_app;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public
                GRANT USAGE, SELECT ON SEQUENCES TO kinshift_app;
            REVOKE ALL ON alembic_version FROM kinshift_app;
        ELSE
            RAISE EXCEPTION 'role kinshift_app does not exist; create it before migrating';
        END IF;
    END
    $$
    """
)

DOWNGRADE = [
    "DROP TABLE IF EXISTS events, messages, conversations, shifts, clients, people, jobs CASCADE",
    "DROP FUNCTION IF EXISTS tenant_now(uuid)",
    "DROP TABLE IF EXISTS tenants CASCADE",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
