"""The recruiter's second half: marks against the checklist (spec 009).

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE application_marks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
        question text NOT NULL CHECK (question IN ('situation_1', 'situation_2')),
        -- The item's key on the agency's checklist.
        item text NOT NULL CHECK (char_length(item) BETWEEN 1 AND 60),
        mark text NOT NULL CHECK (mark IN ('found', 'not_found', 'no_answer')),
        -- Rule 48: a found mark carries the applicant's own words, cut from
        -- one of their messages, and where in it they start and end. Any
        -- other mark carries nothing.
        quote text,
        message_id bigint REFERENCES messages (id) ON DELETE CASCADE,
        starts integer,
        ends integer,
        CHECK ((mark = 'found') = (quote IS NOT NULL)),
        CHECK ((mark = 'found') = (message_id IS NOT NULL)),
        CHECK ((mark = 'found') = (starts IS NOT NULL)),
        CHECK ((mark = 'found') = (ends IS NOT NULL)),
        CHECK (starts >= 0 AND ends > starts)
    )
    """,
    # One mark for an item, so two markings at the same moment cannot leave two.
    """
    CREATE UNIQUE INDEX application_marks_one_per_item
    ON application_marks (application_id, question, item)
    """,
    "ALTER TABLE application_marks ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE application_marks FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY tenant_isolation ON application_marks
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    """,
    # Who marked an application and when: a model, keyword matching, or nobody
    # (there was no answer to look in). `mark_failed_at` says a marking gave
    # up; the owner can ask again.
    """
    ALTER TABLE applications
        ADD COLUMN marked_by text CHECK (marked_by IN ('model', 'keywords', 'nobody')),
        ADD COLUMN marked_at timestamptz,
        ADD COLUMN mark_failed_at timestamptz,
        ADD CONSTRAINT applications_marked_check
            CHECK ((marked_by IS NULL) = (marked_at IS NULL)),
        ADD CONSTRAINT applications_marked_when_finished_check
            CHECK (marked_by IS NULL OR finished_at IS NOT NULL)
    """,
    # A model call may now be a marking.
    "ALTER TABLE model_calls DROP CONSTRAINT model_calls_kind_check",
    """
    ALTER TABLE model_calls ADD CONSTRAINT model_calls_kind_check
        CHECK (kind IN ('reader', 'writer', 'marker'))
    """,
]

DOWNGRADE = [
    "DELETE FROM model_calls WHERE kind = 'marker'",
    "ALTER TABLE model_calls DROP CONSTRAINT model_calls_kind_check",
    """
    ALTER TABLE model_calls ADD CONSTRAINT model_calls_kind_check
        CHECK (kind IN ('reader', 'writer'))
    """,
    """
    ALTER TABLE applications
        DROP CONSTRAINT applications_marked_when_finished_check,
        DROP CONSTRAINT applications_marked_check,
        DROP COLUMN mark_failed_at, DROP COLUMN marked_at, DROP COLUMN marked_by
    """,
    "DROP TABLE application_marks",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
