"""Add exam settings and attempt expiry fields

Revision ID: 9a4e2c7d1f3b
Revises: 7b2c1d9a0f11
Create Date: 2026-02-28

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '9a4e2c7d1f3b'
down_revision = '7b2c1d9a0f11'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('exam', schema=None) as batch_op:
        batch_op.add_column(sa.Column('max_attempts', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('require_camera', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('require_fullscreen', sa.Boolean(), nullable=True))

    with op.batch_alter_table('exam_attempt', schema=None) as batch_op:
        batch_op.add_column(sa.Column('expires_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('total_points', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('exam_attempt', schema=None) as batch_op:
        batch_op.drop_column('total_points')
        batch_op.drop_column('expires_at')

    with op.batch_alter_table('exam', schema=None) as batch_op:
        batch_op.drop_column('require_fullscreen')
        batch_op.drop_column('require_camera')
        batch_op.drop_column('max_attempts')

