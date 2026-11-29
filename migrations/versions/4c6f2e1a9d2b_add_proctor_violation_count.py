"""Add proctor violation count

Revision ID: 4c6f2e1a9d2b
Revises: 9a4e2c7d1f3b
Create Date: 2026-02-28

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '4c6f2e1a9d2b'
down_revision = '9a4e2c7d1f3b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('exam_attempt', schema=None) as batch_op:
        batch_op.add_column(sa.Column('proctor_violation_count', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('exam_attempt', schema=None) as batch_op:
        batch_op.drop_column('proctor_violation_count')

