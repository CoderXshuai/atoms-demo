"""commerce"""
from alembic import op
import sqlalchemy as sa

revision = 'orders_v1'
down_revision = 'stock_v1'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('orders', sa.Column('id', sa.Integer(), nullable=False), sa.Column('user_id', sa.Integer(), nullable=False), sa.Column('request_id', sa.String(), nullable=False), sa.Column('fingerprint', sa.String(), nullable=False), sa.Column('status', sa.String(), nullable=False), sa.Column('amount', sa.BigInteger(), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False), sa.ForeignKeyConstraint(['user_id'], ['accounts.id']), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('user_id', 'request_id'))
    op.create_index(op.f('ix_orders_user_id'), 'orders', ['user_id'], unique=False)
    op.create_table('order_lines', sa.Column('order_id', sa.Integer(), nullable=False), sa.Column('product_id', sa.Integer(), nullable=False), sa.Column('title', sa.String(), nullable=False), sa.Column('quantity', sa.Integer(), nullable=False), sa.Column('price', sa.Integer(), nullable=False), sa.ForeignKeyConstraint(['order_id'], ['orders.id']), sa.ForeignKeyConstraint(['product_id'], ['products.id']), sa.PrimaryKeyConstraint('order_id', 'product_id'))

def downgrade():
    op.drop_table('order_lines')
    op.drop_index(op.f('ix_orders_user_id'), table_name='orders')
    op.drop_table('orders')
