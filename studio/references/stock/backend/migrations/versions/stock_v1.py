"""commerce"""
from alembic import op
import sqlalchemy as sa

revision = 'stock_v1'
down_revision = 'identity_v1'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('products', sa.Column('id', sa.Integer(), nullable=False), sa.Column('sku', sa.String(), nullable=False), sa.Column('title', sa.String(), nullable=False), sa.Column('price', sa.Integer(), nullable=False), sa.Column('active', sa.Boolean(), nullable=False), sa.CheckConstraint('price>0'), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('sku'))
    op.create_table('inventory', sa.Column('product_id', sa.Integer(), nullable=False), sa.Column('units', sa.Integer(), nullable=False), sa.Column('revision', sa.Integer(), nullable=False), sa.CheckConstraint('units>=0'), sa.ForeignKeyConstraint(['product_id'], ['products.id']), sa.PrimaryKeyConstraint('product_id'))

def downgrade():
    op.drop_table('inventory')
    op.drop_table('products')
