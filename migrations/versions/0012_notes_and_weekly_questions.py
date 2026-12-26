"""The care coordinator's second half: the note after a visit and the weekly
question (spec 011).

Revision ID: 0012
Revises: 0011

Only adds: two tables and one column on `shifts`.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

POLICY = """
    CREATE POLICY tenant_isolation ON {table}
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
"""

UPGRADE = [
    # How a completed visit ended: its caregiver said she was leaving, or its
    # end time passed. `checked_out_at` is set either way, so the note could
    # not tell a time somebody gave from a time nobody did (section 3.2).
    # A visit completed before this column existed has neither.
    "ALTER TABLE shifts ADD COLUMN left_by text CHECK (left_by IN ('caregiver', 'end_time'))",
    """
    CREATE TABLE visit_notes (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        -- Only for listing notes in the order they were first decided on.
        seq bigserial NOT NULL,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        shift_id uuid NOT NULL REFERENCES shifts (id) ON DELETE CASCADE,
        -- Which booking of the shift this note is for (rule 65).
        booking integer NOT NULL,
        report_id uuid REFERENCES shift_reports (id) ON DELETE SET NULL,
        family_id uuid REFERENCES people (id) ON DELETE SET NULL,
        -- Held: nothing is decided yet. Sent and not sent are final.
        state text NOT NULL CHECK (state IN ('held', 'sent', 'not_sent')),
        -- What a held note waits for: the owner to close a care case the
        -- family will hear about, or six in the morning. Each is said on the
        -- timeline once, and this column is how "once" is known.
        waiting_for text CHECK (waiting_for IN ('case', 'six')),
        -- Why it was not sent, in a word: no_family, chat_held, owner_spoke.
        why text,
        -- Whether "told us the visit went as usual" was in it (rule 66).
        told_us boolean NOT NULL DEFAULT false,
        message_id bigint REFERENCES messages (id) ON DELETE SET NULL,
        first_at timestamptz NOT NULL,
        decided_at timestamptz,
        CHECK ((state = 'held') = (decided_at IS NULL)),
        CHECK ((state = 'held') = (waiting_for IS NOT NULL)),
        CHECK ((state = 'not_sent') = (why IS NOT NULL)),
        CHECK (state = 'sent' OR NOT told_us)
    )
    """,
    # Rule 65, kept by the database itself: one note for a booking. The
    # report finishing and the thirty minute timer cannot make two.
    "CREATE UNIQUE INDEX visit_notes_one_per_booking ON visit_notes (shift_id, booking)",
    "CREATE INDEX visit_notes_list ON visit_notes (tenant_id, seq)",
    "ALTER TABLE visit_notes ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE visit_notes FORCE ROW LEVEL SECURITY",
    POLICY.format(table="visit_notes"),
    """
    CREATE TABLE weekly_questions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        seq bigserial NOT NULL,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        client_id uuid NOT NULL REFERENCES clients (id) ON DELETE CASCADE,
        family_id uuid REFERENCES people (id) ON DELETE SET NULL,
        -- Which week of the agency's this row is for, counted from one.
        week integer NOT NULL,
        -- Open while an answer is waited for. Not asked is a row too, so a
        -- timer that runs twice finds its week already dealt with.
        state text NOT NULL CHECK (state IN ('open', 'fine', 'words', 'problem',
                                             'not_answered', 'not_asked')),
        -- Why it was not asked, in a word.
        why text,
        asked_twice boolean NOT NULL DEFAULT false,
        due_at timestamptz NOT NULL,
        asked_at timestamptz,
        -- The message that asked, the latest one if it was asked twice. "The
        -- last thing said in this chat" is decided by this id, not by a time.
        message_id bigint REFERENCES messages (id) ON DELETE SET NULL,
        closes_at timestamptz,
        ended_at timestamptz,
        -- The messages the saved answer was read from.
        answer_message_ids bigint[] NOT NULL DEFAULT '{}',
        case_id uuid REFERENCES cases (id) ON DELETE SET NULL,
        CHECK ((state = 'open') = (ended_at IS NULL)),
        CHECK ((state = 'not_asked') = (why IS NOT NULL)),
        CHECK ((state = 'not_asked') = (asked_at IS NULL))
    )
    """,
    # Rule 68, kept by the database: one question a week for a client, and a
    # family answers one at a time.
    "CREATE UNIQUE INDEX weekly_questions_one_a_week ON weekly_questions (client_id, week)",
    """
    CREATE UNIQUE INDEX weekly_questions_one_open_per_family ON weekly_questions (family_id)
    WHERE state = 'open'
    """,
    "CREATE INDEX weekly_questions_list ON weekly_questions (tenant_id, seq)",
    "ALTER TABLE weekly_questions ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE weekly_questions FORCE ROW LEVEL SECURITY",
    POLICY.format(table="weekly_questions"),
]

DOWNGRADE = [
    "DROP TABLE weekly_questions",
    "DROP TABLE visit_notes",
    "ALTER TABLE shifts DROP COLUMN left_by",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
