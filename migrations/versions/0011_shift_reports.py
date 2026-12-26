"""The care coordinator: the report after a shift, and the care case (spec 010).

Revision ID: 0011
Revises: 0010

Only adds: two tables, one more kind of case, and two columns on `cases`.
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

POLICY = """
    CREATE POLICY tenant_isolation ON {table}
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
"""

UPGRADE = [
    """
    CREATE TABLE shift_reports (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        -- Only for listing reports in the order they were opened.
        seq bigserial NOT NULL,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        shift_id uuid NOT NULL REFERENCES shifts (id) ON DELETE CASCADE,
        -- Which booking of the shift this report is for (rule 59).
        booking integer NOT NULL,
        caregiver_id uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
        state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'finished', 'problem')),
        -- The question that is open, and whether it has been asked twice
        -- (rule 58: never a third time).
        asked text CHECK (asked IN ('usual', 'tasks', 'more')),
        asked_twice boolean NOT NULL DEFAULT false,
        opened_at timestamptz NOT NULL,
        -- When the coordinator last said something in this report: a question,
        -- or "the coordinator will call you". An offer sent after this is the
        -- newer question in the chat (section 3.3).
        said_at timestamptz NOT NULL,
        -- When it is finished whether or not anyone answered (rule 58).
        closes_at timestamptz NOT NULL,
        ended_at timestamptz,
        -- The case a problem in this report opened or added to.
        case_id uuid REFERENCES cases (id) ON DELETE SET NULL,
        CHECK ((state = 'open') = (ended_at IS NULL)),
        -- A question is open only while the report is.
        CHECK (state = 'open' OR asked IS NULL)
    )
    """,
    # Rule 59, kept by the database itself: one report for a booking. The
    # message and the timer completing one shift together cannot make two.
    "CREATE UNIQUE INDEX shift_reports_one_per_booking ON shift_reports (shift_id, booking)",
    # A caregiver answers one report at a time.
    """
    CREATE UNIQUE INDEX shift_reports_one_open_per_caregiver ON shift_reports (caregiver_id)
    WHERE state = 'open'
    """,
    "CREATE INDEX shift_reports_list ON shift_reports (tenant_id, seq)",
    "ALTER TABLE shift_reports ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE shift_reports FORCE ROW LEVEL SECURITY",
    POLICY.format(table="shift_reports"),
    """
    CREATE TABLE shift_report_answers (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        report_id uuid NOT NULL REFERENCES shift_reports (id) ON DELETE CASCADE,
        question text NOT NULL CHECK (question IN ('usual', 'tasks', 'more')),
        -- What was said: a plain yes, a plain no, their own words, or nothing
        -- after two askings or by closing time. The words themselves stay in
        -- the messages; nothing is copied out of them.
        answer text NOT NULL CHECK (answer IN ('yes', 'no', 'written', 'not_answered')),
        message_ids bigint[] NOT NULL DEFAULT '{}',
        saved_at timestamptz NOT NULL,
        -- An answer has a message behind it; "not answered" has none.
        CHECK ((answer = 'not_answered') = (cardinality(message_ids) = 0))
    )
    """,
    # One answer for a question, so a saved answer cannot be saved again.
    """
    CREATE UNIQUE INDEX shift_report_answers_one_per_question
    ON shift_report_answers (report_id, question)
    """,
    "ALTER TABLE shift_report_answers ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE shift_report_answers FORCE ROW LEVEL SECURITY",
    POLICY.format(table="shift_report_answers"),
    # A care case: a shift, the person who first raised it, and their words.
    "ALTER TABLE cases DROP CONSTRAINT cases_kind_check",
    """
    ALTER TABLE cases ADD CONSTRAINT cases_kind_check
    CHECK (kind IN ('uncovered_shift', 'condition', 'chat', 'care'))
    """,
    "ALTER TABLE cases DROP CONSTRAINT cases_check",
    """
    ALTER TABLE cases ADD CONSTRAINT cases_check
    CHECK ((kind = 'uncovered_shift' AND shift_id IS NOT NULL)
        OR (kind = 'condition' AND shift_id IS NOT NULL AND offer_id IS NOT NULL
            AND person_id IS NOT NULL)
        OR (kind = 'chat' AND person_id IS NOT NULL)
        OR (kind = 'care' AND shift_id IS NOT NULL AND person_id IS NOT NULL))
    """,
    """
    CREATE UNIQUE INDEX cases_one_open_care_per_shift ON cases (shift_id)
    WHERE status = 'open' AND kind = 'care'
    """,
    # The family's line (rule 61): when it is due, and when it went. "At most
    # once" is this column, set under the shift's and the case's locks.
    "ALTER TABLE cases ADD COLUMN family_line_due_at timestamptz",
    "ALTER TABLE cases ADD COLUMN family_told_at timestamptz",
]

DOWNGRADE = [
    "ALTER TABLE cases DROP COLUMN family_told_at",
    "ALTER TABLE cases DROP COLUMN family_line_due_at",
    "DROP INDEX cases_one_open_care_per_shift",
    "DELETE FROM cases WHERE kind = 'care'",
    "ALTER TABLE cases DROP CONSTRAINT cases_check",
    """
    ALTER TABLE cases ADD CONSTRAINT cases_check
    CHECK ((kind = 'uncovered_shift' AND shift_id IS NOT NULL)
        OR (kind = 'condition' AND shift_id IS NOT NULL AND offer_id IS NOT NULL
            AND person_id IS NOT NULL)
        OR (kind = 'chat' AND person_id IS NOT NULL))
    """,
    "ALTER TABLE cases DROP CONSTRAINT cases_kind_check",
    """
    ALTER TABLE cases ADD CONSTRAINT cases_kind_check
    CHECK (kind IN ('uncovered_shift', 'condition', 'chat'))
    """,
    "DROP TABLE shift_report_answers",
    "DROP TABLE shift_reports",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
