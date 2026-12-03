"""comments, plus the project-wide and per-member switches

Revision ID: 0009
"""

import sqlalchemy as sa

from alembic import op

revision = "0009"
down_revision = "0008"

_FLAGS = (("projects", "comments_enabled"), ("project_grants", "can_comment"), ("project_invites", "can_comment"))


def upgrade() -> None:
    for table, name in _FLAGS:  # existing rows: allowed
        op.add_column(table, sa.Column(name, sa.Boolean, server_default=sa.true(), nullable=False))
    op.create_table(
        "comments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("author_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("floor_id", sa.String(100)),
        sa.Column("floor_name", sa.String(100)),
        sa.Column("generation_id", sa.String(32)),
        sa.Column("element_id", sa.String(200)),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("comments")
    for table, name in _FLAGS:
        op.drop_column(table, name)
