"""commerce"""
from alembic import op
import sqlalchemy as sa

revision = 'identity_v1'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('accounts', sa.Column('id', sa.Integer(), nullable=False), sa.Column('name', sa.String(length=32), nullable=False), sa.Column('password_hash', sa.String(), nullable=False), sa.Column('role', sa.String(), nullable=False), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('name'))
    op.create_table('sessions', sa.Column('digest', sa.String(length=64), nullable=False), sa.Column('user_id', sa.Integer(), nullable=False), sa.Column('expires', sa.Integer(), nullable=False), sa.ForeignKeyConstraint(['user_id'], ['accounts.id']), sa.PrimaryKeyConstraint('digest'))

def downgrade():
    op.drop_table('sessions')
    op.drop_table('accounts')
