"""course content chunk chunk_index

Revision ID: d7f0f1a2b3c4
Revises: c2d9a0e1f7ab
Create Date: 2026-02-28
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "d7f0f1a2b3c4"
down_revision = "c2d9a0e1f7ab"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    if not insp.has_table("course_content_chunk"):
        return

    cols = {c.get("name") for c in insp.get_columns("course_content_chunk")}
    src = next((c for c in insp.get_columns("course_content_chunk") if c.get("name") == "source_type"), None)
    src_type = src.get("type") if src else None
    src_len = getattr(src_type, "length", None) if src_type is not None else None

    needs_chunk = "chunk_index" not in cols
    needs_len = (src_len is not None and int(src_len) < 50)

    if needs_chunk or needs_len:
        with op.batch_alter_table("course_content_chunk") as batch_op:
            if needs_chunk:
                batch_op.add_column(sa.Column("chunk_index", sa.Integer(), nullable=True))
            if needs_len:
                batch_op.alter_column("source_type", existing_type=sa.String(length=int(src_len)), type_=sa.String(length=50), existing_nullable=True)

    existing_indexes = [ix.get("name") for ix in insp.get_indexes("course_content_chunk")]
    if "ix_course_content_chunk_course_id_chunk_index" not in existing_indexes:
        op.create_index(
            "ix_course_content_chunk_course_id_chunk_index",
            "course_content_chunk",
            ["course_id", "chunk_index"],
        )


def downgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    if not insp.has_table("course_content_chunk"):
        return

    existing_indexes = [ix.get("name") for ix in insp.get_indexes("course_content_chunk")]
    if "ix_course_content_chunk_course_id_chunk_index" in existing_indexes:
        op.drop_index("ix_course_content_chunk_course_id_chunk_index", table_name="course_content_chunk")

    cols = {c.get("name") for c in insp.get_columns("course_content_chunk")}
    if "chunk_index" in cols:
        with op.batch_alter_table("course_content_chunk") as batch_op:
            batch_op.drop_column("chunk_index")
