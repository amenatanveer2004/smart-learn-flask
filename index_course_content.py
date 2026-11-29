import os
import re

from app import create_app
from app.extensions import db
from app.services.openai_client import OpenAIClient
from app.services.rag import upsert_chunk
from models import Assignment, Course, Video


def _chunk_text(text, max_chars=1800):
    text = (text or "").strip()
    if not text:
        return []
    parts = []
    buf = ""
    for para in re.split(r"\n{2,}", text):
        para = para.strip()
        if not para:
            continue
        if len(buf) + len(para) + 2 <= max_chars:
            buf = (buf + "\n\n" + para).strip()
        else:
            if buf:
                parts.append(buf)
            buf = para
    if buf:
        parts.append(buf)
    return parts


def build_course_text(course):
    lines = [f"Course: {course.title}"]
    if course.description:
        lines.append("Description:")
        lines.append(course.description)

    videos = Video.query.filter_by(course_id=course.id).order_by(Video.order.asc()).all()
    if videos:
        lines.append("Videos:")
        for v in videos:
            lines.append(f"- {v.title}")

    assigns = Assignment.query.filter_by(course_id=course.id).order_by(Assignment.due_date.asc()).all()
    if assigns:
        lines.append("Assignments:")
        for a in assigns:
            dd = a.due_date.isoformat() if a.due_date else "N/A"
            lines.append(f"- {a.title} (due: {dd})")
            if a.description:
                lines.append(a.description)
    return "\n".join(lines).strip()


def main():
    app = create_app()
    with app.app_context():
        client = OpenAIClient()
        use_embeddings = client.is_configured() and os.environ.get("JARVIS_NO_EMBEDDINGS") != "1"

        courses = Course.query.all()
        total_chunks = 0
        for c in courses:
            text = build_course_text(c)
            chunks = _chunk_text(text)
            embeddings = None
            if use_embeddings and chunks:
                try:
                    embeddings = client.embed(chunks)
                except Exception:
                    embeddings = None

            for i, content in enumerate(chunks):
                emb = embeddings[i] if embeddings and i < len(embeddings) else None
                upsert_chunk(
                    course_id=c.id,
                    source_type="course",
                    source_ref="summary",
                    title=f"{c.title} (overview)",
                    content=content,
                    embedding=emb,
                    chunk_index=i,
                )
                total_chunks += 1
            db.session.commit()

        print(f"Indexed {len(courses)} course(s), upserted {total_chunks} chunk(s).")
        if not client.is_configured():
            print("Note: OPENAI_API_KEY not set; indexed without embeddings (lexical search fallback).")


if __name__ == "__main__":
    main()
