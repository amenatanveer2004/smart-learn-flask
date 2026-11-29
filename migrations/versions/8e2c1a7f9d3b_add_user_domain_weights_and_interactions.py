"""Add user domain weights and interactions tables

Revision ID: 8e2c1a7f9d3b
Revises: 6a4c2f1b8d0e
Create Date: 2026-04-04

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "8e2c1a7f9d3b"
down_revision = "6a4c2f1b8d0e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "user_domain_weight",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("domain", sa.String(length=80), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("last_updated", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.UniqueConstraint("user_id", "domain", name="uq_user_domain_weight_user_id_domain"),
    )
    op.create_index("ix_user_domain_weight_user_id", "user_domain_weight", ["user_id"])
    op.create_index("ix_user_domain_weight_domain", "user_domain_weight", ["domain"])
    op.create_index("ix_user_domain_weight_last_updated", "user_domain_weight", ["last_updated"])

    op.create_table(
        "user_interaction",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("meta_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["course_id"], ["course.id"]),
    )
    op.create_index("ix_user_interaction_user_id", "user_interaction", ["user_id"])
    op.create_index("ix_user_interaction_course_id", "user_interaction", ["course_id"])
    op.create_index("ix_user_interaction_event_type", "user_interaction", ["event_type"])
    op.create_index("ix_user_interaction_created_at", "user_interaction", ["created_at"])
    op.create_index("ix_user_interaction_user_id_created_at", "user_interaction", ["user_id", "created_at"])


def downgrade():
    op.drop_index("ix_user_interaction_user_id_created_at", table_name="user_interaction")
    op.drop_index("ix_user_interaction_created_at", table_name="user_interaction")
    op.drop_index("ix_user_interaction_event_type", table_name="user_interaction")
    op.drop_index("ix_user_interaction_course_id", table_name="user_interaction")
    op.drop_index("ix_user_interaction_user_id", table_name="user_interaction")
    op.drop_table("user_interaction")

    op.drop_index("ix_user_domain_weight_last_updated", table_name="user_domain_weight")
    op.drop_index("ix_user_domain_weight_domain", table_name="user_domain_weight")
    op.drop_index("ix_user_domain_weight_user_id", table_name="user_domain_weight")
    op.drop_table("user_domain_weight")

