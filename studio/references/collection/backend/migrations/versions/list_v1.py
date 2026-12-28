from alembic import op
import sqlalchemy as sa

revision="list_v1"
down_revision=None

def upgrade():
    op.create_table("entries",sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("title",sa.String(),nullable=False),
        sa.Column("done",sa.Boolean(),nullable=False),sa.Column("notes",sa.String(),nullable=False))

def downgrade():
    op.drop_table("entries")
