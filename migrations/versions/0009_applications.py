"""The recruiter: an applicant's application and its answers (spec 008).

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

POLICY = """
    CREATE POLICY tenant_isolation ON {table}
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
"""

UPGRADE = [
    # `people.role` has allowed 'applicant' since the first migration; nothing
    # made one until now.
    """
    CREATE TABLE applications (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        -- Only for listing applications in the order they were opened.
        seq bigserial NOT NULL,
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        person_id uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
        stage text NOT NULL DEFAULT 'interviewing' CHECK (stage IN (
            'interviewing', 'ready', 'shortlisted', 'closed')),
        -- The question that is open, and whether it has been asked twice
        -- (rule 44: never a third time).
        asked text CHECK (asked IN ('experience', 'skills', 'areas', 'shifts', 'pay',
                                    'situation_1', 'situation_2')),
        asked_twice boolean NOT NULL DEFAULT false,
        -- They have been told once not to send ID numbers (section 3.7).
        warned boolean NOT NULL DEFAULT false,
        opened_at timestamptz NOT NULL,
        -- When the last question was settled, if the interview got that far.
        finished_at timestamptz,
        -- When the owner shortlisted or closed it (rule 40).
        decided_at timestamptz,
        CHECK ((stage IN ('shortlisted', 'closed')) = (decided_at IS NOT NULL)),
        CHECK (stage <> 'ready' OR finished_at IS NOT NULL),
        -- A question is open only while the interview is.
        CHECK (stage = 'interviewing' OR asked IS NULL)
    )
    """,
    # Rule 45, kept by the database itself: one application for a person.
    "CREATE UNIQUE INDEX applications_one_per_person ON applications (person_id)",
    "CREATE INDEX applications_list ON applications (tenant_id, stage, seq)",
    "ALTER TABLE applications ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE applications FORCE ROW LEVEL SECURITY",
    POLICY.format(table="applications"),
    """
    CREATE TABLE application_answers (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
        application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
        question text NOT NULL CHECK (question IN (
            'experience', 'skills', 'areas', 'shifts', 'pay', 'situation_1', 'situation_2')),
        -- False: asked twice and still not answered (rule 44).
        answered boolean NOT NULL,
        -- A fact as code checked it. Empty for a situation: that answer is the
        -- person's own messages, and nothing is copied out of them.
        value jsonb,
        -- Rule 43: the messages the answer came from. An answer with no
        -- message behind it cannot be saved, and "not answered" has none.
        message_ids bigint[] NOT NULL DEFAULT '{}',
        saved_at timestamptz NOT NULL,
        CHECK (answered = (cardinality(message_ids) > 0)),
        CHECK (answered OR value IS NULL)
    )
    """,
    # One answer for a question, so two messages handled at the same moment
    # cannot save it twice.
    """
    CREATE UNIQUE INDEX application_answers_one_per_question
    ON application_answers (application_id, question)
    """,
    "ALTER TABLE application_answers ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE application_answers FORCE ROW LEVEL SECURITY",
    POLICY.format(table="application_answers"),
    # Rule 41: an identity number is taken out of an applicant's message before
    # it is saved. This says that one was, so they can be told once.
    "ALTER TABLE messages ADD COLUMN masked boolean NOT NULL DEFAULT false",
]

DOWNGRADE = [
    "ALTER TABLE messages DROP COLUMN masked",
    "DROP TABLE application_answers",
    "DROP TABLE applications",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
