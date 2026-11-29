"""Add accurate video progress fields

Revision ID: b1a7d3c2e8f9
Revises: 4c6f2e1a9d2b
Create Date: 2026-02-28

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b1a7d3c2e8f9'
down_revision = '4c6f2e1a9d2b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('user_video_progress', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duration_seconds', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('last_position_seconds', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('buckets_json', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('user_video_progress', schema=None) as batch_op:
        batch_op.drop_column('buckets_json')
        batch_op.drop_column('last_position_seconds')
        batch_op.drop_column('duration_seconds')

