"""Keep generated application cookies inside their own preview session."""

import sqlalchemy as sa
from alembic import op

revision = "b28750ad927a"
down_revision = "911a4c2bd681"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "preview_sessions",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("jar", sa.JSON(), nullable=False),
        sa.Column("expires", sa.Float(53), nullable=False),
    )
    op.create_index("ix_preview_sessions_expires", "preview_sessions", ["expires"])


def downgrade():
    op.drop_table("preview_sessions")
