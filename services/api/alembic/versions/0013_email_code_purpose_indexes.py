"""email_codes.purpose + send counters (SA-06); owner/status indexes (AD-11)

Revision ID: 0013
"""

import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"

INDEXES = [
    ("ix_projects_owner_created", "projects", ["owner_id", "created_at"], None),
    ("ix_generations_owner_created", "generations", ["owner_id", "created_at"], None),
    ("ix_uploads_owner_id", "uploads", ["owner_id"], None),
    ("ix_jobs_status", "jobs", ["status"], None),
    ("ix_jobs_project_id", "jobs", ["project_id"], None),
    ("ix_jobs_owner_active", "jobs", ["owner_id"], sa.text("status IN ('queued','running')")),
    ("ix_comments_author_id", "comments", ["author_id"], None),
]


def upgrade() -> None:
    op.add_column("email_codes", sa.Column("purpose", sa.String(10), nullable=False, server_default="verify"))
    op.add_column("email_codes", sa.Column("send_count", sa.Integer, nullable=False, server_default="0"))
    op.add_column("email_codes", sa.Column("send_window_start", sa.DateTime(timezone=True)))
    op.execute("UPDATE email_codes SET send_count = 1, send_window_start = sent_at")
    op.drop_constraint("email_codes_pkey", "email_codes", type_="primary")
    op.create_primary_key("email_codes_pkey", "email_codes", ["email", "purpose"])
    # CONCURRENTLY cannot run in a transaction: commit the column work, then build without locking writes
    with op.get_context().autocommit_block():
        for name, table, cols, where in INDEXES:
            op.create_index(name, table, cols, postgresql_where=where, postgresql_concurrently=True, if_not_exists=True)
        op.drop_index("ix_project_versions_project_id", table_name="project_versions", postgresql_concurrently=True, if_exists=True)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index("ix_project_versions_project_id", "project_versions", ["project_id"],
                        postgresql_concurrently=True, if_not_exists=True)
        for name, table, _, _ in reversed(INDEXES):
            op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
    op.execute("DELETE FROM email_codes WHERE purpose <> 'verify'")
    op.drop_constraint("email_codes_pkey", "email_codes", type_="primary")
    op.create_primary_key("email_codes_pkey", "email_codes", ["email"])
    op.drop_column("email_codes", "send_window_start")
    op.drop_column("email_codes", "send_count")
    op.drop_column("email_codes", "purpose")
