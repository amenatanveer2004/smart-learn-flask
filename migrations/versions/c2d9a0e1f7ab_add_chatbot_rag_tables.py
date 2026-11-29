"""add chatbot rag tables

Revision ID: c2d9a0e1f7ab
Revises: b1a7d3c2e8f9
Create Date: 2026-02-28
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "c2d9a0e1f7ab"
down_revision = "b1a7d3c2e8f9"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = inspect(bind)

    if not insp.has_table("course_content_chunk"):
        op.create_table(
            "course_content_chunk",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("course_id", sa.Integer(), sa.ForeignKey("course.id"), nullable=False),
            sa.Column("source_type", sa.String(length=30), nullable=True),
            sa.Column("source_ref", sa.String(length=120), nullable=True),
            sa.Column("title", sa.String(length=255), nullable=True),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("embedding_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
    if insp.has_table("course_content_chunk"):
        existing = [ix.get("name") for ix in insp.get_indexes("course_content_chunk")]
        if "ix_course_content_chunk_course_id" not in existing:
            op.create_index("ix_course_content_chunk_course_id", "course_content_chunk", ["course_id"])

    if not insp.has_table("chat_thread"):
        op.create_table(
            "chat_thread",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("title", sa.String(length=160), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
    if insp.has_table("chat_thread"):
        existing = [ix.get("name") for ix in insp.get_indexes("chat_thread")]
        if "ix_chat_thread_user_id" not in existing:
            op.create_index("ix_chat_thread_user_id", "chat_thread", ["user_id"])

    if not insp.has_table("chat_message"):
        op.create_table(
            "chat_message",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("thread_id", sa.Integer(), sa.ForeignKey("chat_thread.id"), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("meta_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
    if insp.has_table("chat_message"):
        existing = [ix.get("name") for ix in insp.get_indexes("chat_message")]
        if "ix_chat_message_thread_id" not in existing:
            op.create_index("ix_chat_message_thread_id", "chat_message", ["thread_id"])


def downgrade():
    op.drop_index("ix_chat_message_thread_id", table_name="chat_message")
    op.drop_table("chat_message")

    op.drop_index("ix_chat_thread_user_id", table_name="chat_thread")
    op.drop_table("chat_thread")

    op.drop_index("ix_course_content_chunk_course_id", table_name="course_content_chunk")
    op.drop_table("course_content_chunk")
