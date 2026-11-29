"""Add activity event table

Revision ID: 6a4c2f1b8d0e
Revises: 1d9c2b6a7e3f
Create Date: 2026-04-02

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "6a4c2f1b8d0e"
down_revision = "1d9c2b6a7e3f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "activity_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=True),
        sa.Column("entity_id", sa.Integer(), nullable=True),
        sa.Column("meta_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
    )
    op.create_index("ix_activity_event_user_id", "activity_event", ["user_id"])
    op.create_index("ix_activity_event_event_type", "activity_event", ["event_type"])
    op.create_index("ix_activity_event_created_at", "activity_event", ["created_at"])


def downgrade():
    op.drop_index("ix_activity_event_created_at", table_name="activity_event")
    op.drop_index("ix_activity_event_event_type", table_name="activity_event")
    op.drop_index("ix_activity_event_user_id", table_name="activity_event")
    op.drop_table("activity_event")

