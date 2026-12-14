"""users.consent_at / consent_version: acceptance of the privacy notice and terms

Revision ID: 0012
"""

import sqlalchemy as sa

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    op.add_column("users", sa.Column("consent_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("consent_version", sa.String(20)))


def downgrade() -> None:
    op.drop_column("users", "consent_version")
    op.drop_column("users", "consent_at")
