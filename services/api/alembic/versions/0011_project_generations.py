"""project_generations: which generations each project has ever used

Revision ID: 0011
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    op.create_table(
        "project_generations",
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("generation_id", sa.String(32), sa.ForeignKey("generations.id"), primary_key=True),
    )
    op.create_index("ix_project_generations_generation_id", "project_generations", ["generation_id"])
    op.execute(
        """
        INSERT INTO project_generations (project_id, generation_id)
        SELECT DISTINCT v.project_id, g.id
        FROM project_versions v
        CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(v.snapshot->'generation_ids', '[]'::jsonb)) AS e(gid)
        JOIN generations g ON g.id = e.gid
        """
    )


def downgrade() -> None:
    op.drop_index("ix_project_generations_generation_id", table_name="project_generations")
    op.drop_table("project_generations")
