"""Add recommendation domain models

Revision ID: 1d9c2b6a7e3f
Revises: f0c3a5b8d2e1
Create Date: 2026-04-02

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "1d9c2b6a7e3f"
down_revision = "f0c3a5b8d2e1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "course_domain",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("domain", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["course_id"], ["course.id"]),
        sa.UniqueConstraint("course_id", "domain", name="uq_course_domain_course_id_domain"),
    )
    op.create_index("ix_course_domain_domain", "course_domain", ["domain"])

    op.create_table(
        "user_interest_domain",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("domain", sa.String(length=80), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.UniqueConstraint("user_id", "domain", "source", name="uq_user_interest_domain_user_id_domain_source"),
    )
    op.create_index("ix_user_interest_domain_user_id", "user_interest_domain", ["user_id"])
    op.create_index("ix_user_interest_domain_domain", "user_interest_domain", ["domain"])


def downgrade():
    op.drop_index("ix_user_interest_domain_domain", table_name="user_interest_domain")
    op.drop_index("ix_user_interest_domain_user_id", table_name="user_interest_domain")
    op.drop_table("user_interest_domain")

    op.drop_index("ix_course_domain_domain", table_name="course_domain")
    op.drop_table("course_domain")

