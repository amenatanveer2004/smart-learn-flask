import json
import math
import os
import re

from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import ProgrammingError
from app.extensions import db
from models import CourseContentChunk, Enrollment


def _tokenize(text):
    text = (text or "").lower()
    return [t for t in re.split(r"[^a-z0-9_]+", text) if len(t) >= 3]


def _lexical_score(query_tokens, text):
    if not query_tokens or not text:
        return 0.0
    tl = (text or "").lower()
    score = 0.0
    for tok in query_tokens:
        if tok in tl:
            score += 1.0
    return score


def _cosine(a, b):
    if not a or not b:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for i in range(min(len(a), len(b))):
        dot += float(a[i]) * float(b[i])
        na += float(a[i]) * float(a[i])
        nb += float(b[i]) * float(b[i])
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def get_enrolled_course_ids(user_id):
    rows = Enrollment.query.filter_by(student_id=user_id).all()
    return [r.course_id for r in rows]

def ensure_course_content_table():
    """
    Safety net: if migrations weren't applied, create the single table needed for RAG.
    This does not drop/alter any existing tables.
    """
    try:
        if (os.environ.get("JARVIS_AUTO_CREATE_TABLES") or "1") != "1":
            return False
    except Exception:
        return False

    try:
        insp = inspect(db.engine)
        if insp.has_table(CourseContentChunk.__tablename__):
            return True
        CourseContentChunk.__table__.create(db.engine, checkfirst=True)
        return True
    except Exception:
        return False


def retrieve_chunks(user_id, query, limit=5, query_embedding=None):
    ensure_course_content_table()
    try:
        course_ids = get_enrolled_course_ids(user_id)
        if not course_ids:
            return []

        qtokens = _tokenize(query)
        chunks = CourseContentChunk.query.filter(CourseContentChunk.course_id.in_(course_ids)).all()
    except (OperationalError, ProgrammingError):
        ensure_course_content_table()
        return []

    scored = []
    for ch in chunks:
        text = (ch.title or "") + "\n" + (ch.content or "")
        s = _lexical_score(qtokens, text)
        emb = None
        if query_embedding and ch.embedding_json:
            try:
                emb = json.loads(ch.embedding_json)
            except Exception:
                emb = None
            if emb:
                s = max(s, 3.0 * _cosine(query_embedding, emb))
        if s > 0:
            scored.append((s, ch))

    scored.sort(key=lambda x: x[0], reverse=True)
    out = []
    for _, ch in scored[: max(1, int(limit))]:
        out.append(
            {
                "chunk_id": ch.id,
                "course_id": ch.course_id,
                "source_type": ch.source_type,
                "source_ref": ch.source_ref,
                "title": ch.title,
                "content": ch.content,
            }
        )
    return out


def upsert_chunk(course_id, source_type, source_ref, title, content, embedding=None, chunk_index=None):
    row = CourseContentChunk.query.filter_by(
        course_id=course_id,
        source_type=source_type,
        source_ref=source_ref,
        chunk_index=chunk_index,
    ).first()
    if row:
        row.title = title
        row.content = content
        row.chunk_index = chunk_index
        row.embedding_json = json.dumps(embedding) if embedding is not None else row.embedding_json
    else:
        row = CourseContentChunk(
            course_id=course_id,
            source_type=source_type,
            source_ref=source_ref,
            title=title,
            content=content,
            chunk_index=chunk_index,
            embedding_json=json.dumps(embedding) if embedding is not None else None,
        )
        db.session.add(row)
    return row
