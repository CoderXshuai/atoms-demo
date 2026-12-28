"""Retain user preference revisions separately from Git-backed project rules."""

import sqlalchemy as sa
from alembic import op

revision = "911a4c2bd681"
down_revision = "5c14036d02eb"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "preference_revisions",
        sa.Column("owner", sa.String(64), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("rules", sa.Text, nullable=False),
        sa.Column("created", sa.Float(53), nullable=False),
    )
    op.execute(
        "INSERT INTO preference_revisions (owner, revision, rules, created) SELECT owner, 1, rules, 0 FROM preferences"
    )


def downgrade():
    op.drop_table("preference_revisions")
