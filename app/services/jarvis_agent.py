import json
import os
import re
import logging
import time
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import ProgrammingError
from app.extensions import db
from models import (
    Assignment,
    ChatMessage,
    ChatThread,
    Course,
    CourseDomain,
    Exam,
    Instructor,
    Enrollment,
    ExamAttempt,
    UserInterestDomain,
    User,
    UserVideoProgress,
    Video,
)
from app.services.openai_client import OpenAIClient
from app.services.rag import retrieve_chunks
from app.services.recommendation import recommend_feed_for_user, recommend_courses_for_user, set_user_interest_domains


logger = logging.getLogger(__name__)

SUPPORTED_ACTIONS_TEXT = (
    "Try one of these:\n"
    "- \"Show my courses\"\n"
    "- \"Show my assignments\"\n"
    "- \"Recommend courses\""
)


def _safe_text(value, fallback):
    try:
        if value is None:
            return fallback
        text = str(value).replace("\x00", "").strip()
        if not text:
            return fallback
        # Prevent accidental leakage of technical noise to the UI.
        # Avoid leaking internal errors to the UI, but do not block normal learning content
        # like "exceptions" (a common programming topic).
        blocked = [
            "traceback",
            "stack trace",
            "sqlalchemy",
            "operationalerror",
            "programmingerror",
            "runtimeerror",
            "openrouter http",
            "openai http",
        ]
        if any(b in text.lower() for b in blocked):
            return fallback
        if len(text) > 4000:
            text = text[:4000].rstrip() + "…"
        return text
    except Exception:
        return fallback


def _recovery_prefix(message):
    msg = (message or "").strip()
    if not msg:
        return ""
    options = [
        "Let me try that again…\n",
        "I'm having trouble understanding that request.\n",
        "",
    ]
    try:
        return options[len(msg) % len(options)]
    except Exception:
        return ""


def _looks_like_cheating(text):
    t = (text or "").lower()
    patterns = [
        r"\banswer\b",
        r"\bcorrect option\b",
        r"\bmcq\b",
        r"\bchoose (a|b|c|d)\b",
        r"\boption (a|b|c|d)\b",
        r"\bsolve this exam\b",
        r"\bstart exam\b",
    ]
    return any(re.search(p, t) for p in patterns)


def _student_context(user_id):
    enrollments = Enrollment.query.filter_by(student_id=user_id).all()
    course_ids = [e.course_id for e in enrollments]
    courses = Course.query.filter(Course.id.in_(course_ids)).all() if course_ids else []

    course_ctx = []
    for c in courses:
        total = Video.query.filter_by(course_id=c.id).count()
        watched = (
            UserVideoProgress.query.filter_by(user_id=user_id)
            .join(Video)
            .filter(Video.course_id == c.id, UserVideoProgress.watched == True)
            .count()
        )
        progress = int((watched / total) * 100) if total > 0 else 0
        course_ctx.append({"id": c.id, "title": c.title, "progress": progress})

    upcoming = Assignment.query.filter(Assignment.course_id.in_(course_ids), Assignment.due_date.isnot(None), Assignment.due_date > datetime.utcnow()).order_by(Assignment.due_date.asc()).limit(6).all() if course_ids else []
    assignments = [{"course_id": a.course_id, "title": a.title, "due_date": a.due_date.isoformat() if a.due_date else None} for a in upcoming]

    in_progress_attempt = ExamAttempt.query.filter_by(student_id=user_id, status="in_progress").order_by(ExamAttempt.started_at.desc()).first()
    exam_mode = bool(in_progress_attempt)

    return {
        "courses": course_ctx,
        "upcoming_assignments": assignments,
        "exam_mode": exam_mode,
        "in_progress_attempt_id": in_progress_attempt.id if in_progress_attempt else None,
    }


def _student_context_light(user_id):
    """
    Faster context used for AI/RAG routing (no video progress counts).
    """
    try:
        enrollments = Enrollment.query.filter_by(student_id=user_id).all()
        course_ids = [e.course_id for e in enrollments if getattr(e, "course_id", None) is not None]
        if not course_ids:
            return {"courses": []}
        rows = Course.query.filter(Course.id.in_(course_ids)).with_entities(Course.id, Course.title).all()
        return {"courses": [{"id": r[0], "title": r[1]} for r in rows if r and r[1]]}
    except Exception:
        return {"courses": []}


def _norm_text(text):
    t = (text or "").lower()
    t = re.sub(r"[^a-z0-9\s]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _tokens(text):
    return [p for p in _norm_text(text).split(" ") if p]


def _ratio(a, b):
    try:
        return SequenceMatcher(None, a, b).ratio()
    except Exception:
        return 0.0


def _best_intent(message):
    """
    Lightweight fuzzy intent detector (non‑LLM):
      - tolerant to typos/inexact phrasing
      - prefers returning a best guess instead of ambiguity

    Returns: (intent, confidence: 0..1)
    """
    text = _norm_text(message)
    toks = set(_tokens(message))

    intents = {
        "greeting": {
            "phrases": ["hi", "hello", "hey", "good morning", "good afternoon", "good evening", "how are you"],
            "keywords": ["hi", "hello", "hey", "morning", "afternoon", "evening"],
        },
        "farewell": {
            "phrases": ["bye", "goodbye", "see you", "later"],
            "keywords": ["bye", "goodbye"],
        },
        "thanks": {
            "phrases": ["thanks", "thank you", "thx"],
            "keywords": ["thanks", "thank"],
        },
        "help": {
            "phrases": ["help", "what can you do", "commands", "options", "menu"],
            "keywords": ["help", "commands", "options"],
        },
        "courses": {
            "phrases": ["my courses", "list courses", "enrolled courses", "show courses"],
            "keywords": ["course", "courses", "enrolled", "list", "show"],
        },
        "assignments": {
            "phrases": ["my assignments", "show assignments", "assignments due", "upcoming assignments"],
            "keywords": ["assignment", "assignments", "due", "upcoming"],
        },
        "next_assignment": {
            "phrases": ["next assignment", "nearest assignment", "upcoming assignment"],
            "keywords": ["next", "assignment"],
        },
        "progress": {
            "phrases": ["my progress", "progress summary", "how am i doing", "completion"],
            "keywords": ["progress", "complete", "completion", "performance"],
        },
        "recommend": {
            "phrases": ["recommend courses", "suggest courses", "recommended courses", "recommendation"],
            "keywords": ["recommend", "recommended", "suggest", "recommendation"],
        },
        "instructors": {
            "phrases": ["list instructors", "my instructors", "course instructors"],
            "keywords": ["instructor", "instructors", "teacher", "faculty"],
        },
        "study_next": {
            "phrases": ["what should i study next", "what to study next", "next topic", "next course"],
            "keywords": ["study", "next", "learn", "plan"],
        },
        "deadlines": {
            "phrases": ["deadlines", "due dates", "what is due", "upcoming deadlines"],
            "keywords": ["deadline", "deadlines", "due", "dates", "schedule"],
        },
        "resume": {
            "phrases": ["resume", "continue", "where did i stop", "last watched"],
            "keywords": ["resume", "continue", "last", "watched"],
        },
        "exam_status": {
            "phrases": ["exam status", "attempts left", "exams", "camera required", "fullscreen required"],
            "keywords": ["exam", "exams", "attempt", "attempts", "camera", "fullscreen"],
        },
        "show_interests": {
            "phrases": ["my interests", "show interests", "interested domains"],
            "keywords": ["interest", "interests", "domain", "domains"],
        },
        "set_interests": {
            "phrases": ["set my interests", "update interests", "my interests are"],
            "keywords": ["set", "update", "interests", "domains"],
        },
    }

    scored = []
    for name, spec in intents.items():
        phrase_score = 0.0
        for p in spec.get("phrases") or []:
            phrase_score = max(phrase_score, _ratio(text, _norm_text(p)))

        kw = spec.get("keywords") or []
        kw_hits = 0
        for k in kw:
            nk = _norm_text(k)
            if nk in toks:
                kw_hits += 1
                continue
            for t in toks:
                if len(t) < 4:
                    continue
                if _ratio(t, nk) >= 0.86:
                    kw_hits += 1
                    break

        score = (phrase_score * 4.0) + (0.5 * float(kw_hits))
        scored.append((name, score, phrase_score, kw_hits))

    scored.sort(key=lambda x: x[1], reverse=True)
    best = scored[0] if scored else ("help", 0.0, 0.0, 0)
    second = scored[1] if len(scored) > 1 else ("", 0.0, 0.0, 0)

    sep = max(0.0, float(best[1] - second[1]))
    conf = min(1.0, max(float(best[2]), sep / 4.0))

    # Reduce false positives: require either a real keyword hit or strong phrase match.
    best_name, best_score, best_phrase, best_kw_hits = best
    if best_name in ("courses", "assignments", "recommend") and best_kw_hits == 0 and best_phrase < 0.55:
        return ("unknown", 0.25)

    # Always return a best guess; if very low confidence, default to help.
    if best_score < 1.3:
        return ("help", 0.25)
    return (best[0], float(conf))


def _looks_like_general_question(message):
    t = (message or "").strip().lower()
    if not t:
        return False
    starters = ("what", "why", "how", "when", "where", "who", "explain", "define")
    if t.startswith(starters):
        return True
    patterns = [
        "what is",
        "explain",
        "define",
        "meaning of",
        "basics",
        "fundamentals",
        "concept",
        "difference between",
        "example",
    ]
    return any(p in t for p in patterns)


def _direct_lms_answer(user_id, message):
    intent, _conf = _best_intent(message)
    low = (message or "").lower()

    # If the student is asking a general learning question (e.g., "What is Java?"),
    # don't force a help/LMS action response—let the AI answer.
    if _looks_like_general_question(message):
        lms_triggers = ("show ", "list ", "recommend", "assignment", "course", "enroll", "deadline", "due")
        if not any(t in low for t in lms_triggers):
            return None

    # Always handle basic conversation in a friendly, controlled way.
    if intent == "greeting":
        return (
            "Hi! I'm JARVIS - your learning assistant.\n"
            + SUPPORTED_ACTIONS_TEXT
        )
    if intent == "farewell":
        return "Goodbye! If you need anything, just message me anytime."
    if intent == "thanks":
        return "You're welcome! " + SUPPORTED_ACTIONS_TEXT
    if intent == "help":
        return SUPPORTED_ACTIONS_TEXT

    # Controlled chatbot behavior: only allow a small, reliable set of actions.
    if intent == "next_assignment":
        intent = "assignments"
    if intent not in ("courses", "assignments", "recommend"):
        return None

    def _fmt_due(iso):
        try:
            if not iso:
                return "N/A"
            # isoformat like "2026-04-02T10:30:00" (no tz)
            return str(iso).replace("T", " ")[:16]
        except Exception:
            return "N/A"

    if intent == "assignments":
        try:
            ctx = _student_context(user_id)
            items = ctx.get("upcoming_assignments") or []
            if not items:
                return "You have no upcoming assignments right now."
            lines = ["Here are your upcoming assignments:"]
            for a in items:
                due = _fmt_due(a.get("due_date"))
                lines.append(f"- {a.get('title')} (due: {due})")
            return "\n".join(lines)
        except (OperationalError, ProgrammingError):
            return "I can't load assignments right now. Please try again in a moment."
        except Exception:
            logger.exception("JARVIS assignments intent failed")
            return "Something went wrong while loading assignments. Please try again."

    if intent == "courses":
        try:
            ctx = _student_context(user_id)
            items = ctx.get("courses") or []
            if not items:
                return "You are not enrolled in any courses yet."
            lines = ["Your enrolled courses:"]
            for c in items:
                lines.append(f"- {c.get('title')} ({c.get('progress')}% complete)")
            return "\n".join(lines)
        except (OperationalError, ProgrammingError):
            return "I can't load your courses right now. Please try again in a moment."
        except Exception:
            logger.exception("JARVIS courses intent failed")
            return "Something went wrong while loading your courses. Please try again."

    return None


def _ai_enabled():
    return (os.environ.get("JARVIS_AI_MODE") or "0") == "1"


def _should_use_rag_for_message(message, ctx):
    text = (message or "").lower()
    keywords = [
        "course",
        "courses",
        "assignment",
        "assignments",
        "syllabus",
        "module",
        "lesson",
        "chapter",
        "week",
        "quiz",
        "exam",
        "deadline",
        "due",
        "lecture",
        "video",
    ]
    if any(k in text for k in keywords):
        return True

    try:
        for c in (ctx or {}).get("courses") or []:
            title = (c.get("title") or "").lower().strip()
            if title and title in text:
                return True
    except Exception:
        pass
    return False


def _ai_answer(user_id, message, ctx):
    start = time.time()
    timeout_s = int(os.environ.get("JARVIS_AI_TIMEOUT_S") or 18)
    client = OpenAIClient(timeout_s=timeout_s)
    if not client.is_configured():
        return None

    rag_enabled = (os.environ.get("JARVIS_RAG_MODE") or "1") == "1"
    use_rag = bool(rag_enabled and _should_use_rag_for_message(message, ctx))

    retrieved = []
    if use_rag:
        try:
            rag_limit = int(os.environ.get("JARVIS_RAG_LIMIT") or 3)
            # Speed: skip embeddings (extra network call). Lexical retrieval is usually enough.
            retrieved = retrieve_chunks(user_id=user_id, query=message, limit=rag_limit, query_embedding=None)
        except (OperationalError, ProgrammingError):
            retrieved = []
        except Exception:
            retrieved = []

    sources = []
    for r in retrieved or []:
        try:
            sources.append(
                f"- [{r.get('source_type')}] {r.get('title') or 'Untitled'}\n{(r.get('content') or '')[:600]}"
            )
        except Exception:
            continue

    system = (
        "You are JARVIS, a helpful learning assistant inside a professional LMS.\n"
        "Rules:\n"
        "- Be friendly and concise.\n"
        "- If the question is not related to learning or LMS usage, gently redirect the student.\n"
        "- Do NOT provide exam/quiz answers or help the student cheat.\n"
        "- Never claim you performed an LMS action (like enrolling). Instead, explain what the student can do next.\n"
        "- If you're unsure, ask a short clarifying question.\n"
        "\n"
        "Output format (very important):\n"
        "- Use a ChatGPT-like style with Markdown.\n"
        "- Prefer short sections, bullet lists, and numbered lists.\n"
        "- Use **bold** for key terms.\n"
        "- Use inline `code` and fenced code blocks when relevant.\n"
        "- Keep it scannable and end with a simple next step question.\n"
    )

    user_prompt = (
        "Student LMS context (JSON):\n"
        + json.dumps(ctx or {}, ensure_ascii=False)
        + "\n\nRetrieved course materials:\n"
        + ("\n\n".join(sources) if sources else "(none)")
        + "\n\nStudent message:\n"
        + (message or "")
        + "\n\nIf this is outside scope, respond with: "
        + SUPPORTED_ACTIONS_TEXT
    )

    thread = None
    try:
        thread = get_or_create_thread(user_id)
        add_message(thread.id if thread else None, "user", message, meta={"ai_mode": True, "exam_mode": bool(ctx.get("exam_mode"))})
    except Exception:
        thread = None

    try:
        reply = client.chat(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
            temperature=float(os.environ.get("JARVIS_TEMPERATURE") or 0.2),
            max_tokens=int(os.environ.get("JARVIS_MAX_TOKENS") or 450),
        )
    except Exception as e:
        msg = str(e or "").lower()
        if "openrouter.ai/settings/privacy" in msg or "guardrail restrictions" in msg:
            # Controlled, actionable message (no raw stack traces or payloads).
            return (
                "AI replies are currently blocked by your OpenRouter privacy/guardrail settings.\n"
                "Fix:\n"
                "- Open OpenRouter account settings → Privacy\n"
                "- Choose a policy that allows API requests\n"
                "- Restart the Flask server"
            )
        logger.exception("JARVIS AI chat failed")
        return None

    try:
        elapsed_ms = int((time.time() - start) * 1000)
        logger.info("JARVIS AI latency=%sms rag=%s retrieved=%s", elapsed_ms, bool(use_rag), len(retrieved or []))
    except Exception:
        pass

    try:
        add_message(
            thread.id if thread else None,
            "assistant",
            reply,
            meta={"retrieved_chunks": [r.get("chunk_id") for r in (retrieved or []) if r.get("chunk_id") is not None]},
        )
    except Exception:
        pass

    return reply

    if intent == "progress":
        ctx = _student_context(user_id)
        items = ctx.get("courses") or []
        if not items:
            return "You are not enrolled in any courses yet."
        avg = round(sum(int(c.get("progress") or 0) for c in items) / max(1, len(items)))
        top = sorted(items, key=lambda x: int(x.get("progress") or 0), reverse=True)[:3]
        lines = [f"Your progress summary: average completion is {avg}% across {len(items)} course(s)."]
        lines.append("Top courses:")
        for c in top:
            lines.append(f"- {c.get('title')} ({c.get('progress')}%)")
        return "\n".join(lines)

    if intent in ("recommend", "study_next"):
        try:
            feed = recommend_feed_for_user(user_id, limit=6, exploration_ratio=0.15)
            recs = (feed.get("recommended") or []) + (feed.get("exploration") or [])
        except Exception:
            logger.exception("JARVIS recommendations failed")
            recs = []

        if not recs:
            return (
                "I couldn't generate recommendations right now.\n"
                "Please try again in a moment."
            )

        if intent == "study_next":
            ctx = _student_context(user_id)
            courses = ctx.get("courses") or []
            upcoming = ctx.get("upcoming_assignments") or []
            lines = ["Here's what to focus on next:"]
            if upcoming:
                a = upcoming[0]
                lines.append(f"- Priority: {a.get('title')} (due: {_fmt_due(a.get('due_date'))})")
            if courses:
                low = sorted(courses, key=lambda x: int(x.get('progress') or 0))[:1]
                if low:
                    lines.append(f"- Continue: {low[0].get('title')} (currently {low[0].get('progress')}% complete)")
            lines.append("")
            lines.append("Suggested courses (personalized):")
        else:
            lines = ["Recommended courses for you:"]

        for r in recs:
            c = r.get("course")
            if not c:
                continue
            reason = ""
            reasons = r.get("reasons") or []
            if reasons:
                reason = f" — {reasons[0]}"
            lines.append(f"- {c.title}{reason}")
        lines.append('You can enroll from your dashboard under "Recommended Courses".')
        return "\n".join(lines)

    if intent == "instructors":
        ctx = _student_context(user_id)
        course_ids = [c.get("id") for c in (ctx.get("courses") or []) if c.get("id") is not None]
        if not course_ids:
            return "You don't have any enrolled courses yet, so I can't list your instructors."

        courses = Course.query.filter(Course.id.in_(course_ids)).all()
        instructor_ids = sorted({c.instructor_id for c in courses if getattr(c, "instructor_id", None)})
        if not instructor_ids:
            return "No instructors were found for your enrolled courses."

        instructors = Instructor.query.filter(Instructor.id.in_(instructor_ids)).all()
        lines = []
        for inst in instructors:
            if inst.user and getattr(inst.user, "fullname", None):
                dept = inst.department or "No department"
                lines.append(f"- {inst.user.fullname} ({dept})")

        if not lines:
            return "No instructor profile details were found."
        return "Your instructors:\n" + "\n".join(lines)

    if intent == "deadlines":
        ctx = _student_context(user_id)
        course_ids = [c.get("id") for c in (ctx.get("courses") or []) if c.get("id") is not None]
        if not course_ids:
            return "You don't have any enrolled courses yet, so there are no course deadlines to show."

        days = 7
        m = re.search(r"\b(\d{1,2})\s*(day|days|week|weeks)\b", (message or "").lower())
        if m:
            n = int(m.group(1))
            unit = m.group(2)
            days = n * (7 if "week" in unit else 1)
        days = max(1, min(30, days))

        now = datetime.utcnow()
        until_dt = now + timedelta(days=days)

        rows = (
            Assignment.query.filter(
                Assignment.course_id.in_(course_ids),
                Assignment.due_date.isnot(None),
                Assignment.due_date >= now,
                Assignment.due_date <= until_dt,
            )
            .order_by(Assignment.due_date.asc())
            .limit(12)
            .all()
        )
        if not rows:
            return f"No assignment deadlines in the next {days} day(s)."
        lines = [f"Deadlines in the next {days} day(s):"]
        for a in rows:
            due = a.due_date.isoformat() if a.due_date else None
            lines.append(f"- {a.title} (due: {_fmt_due(due)})")
        return "\n".join(lines)

    if intent == "resume":
        try:
            last = (
                UserVideoProgress.query.filter_by(user_id=user_id)
                .order_by(UserVideoProgress.last_watched_at.desc())
                .first()
            )
            if not last or not last.video:
                return "I couldn't find a recent video to resume. Open a course playlist and start watching a video."
            course = Course.query.get(last.video.course_id) if last.video and last.video.course_id else None
            course_title = course.title if course else "your course"
            vid_title = last.video.title or "a video"
            pos = int(last.last_position_seconds or 0)
            return f"Resume suggestion: continue {course_title} → video {vid_title} (last position ~{pos}s)."
        except Exception:
            return "I couldn't fetch your resume point right now. Try again in a moment."

    if intent == "exam_status":
        try:
            ctx = _student_context(user_id)
            if ctx.get("exam_mode"):
                attempt = ExamAttempt.query.get(ctx.get("in_progress_attempt_id"))
                if attempt and attempt.exam:
                    e = attempt.exam
                    return (
                        f"You currently have an exam in progress: {e.title}.\n"
                        f"- Camera required: {'Yes' if e.require_camera else 'No'}\n"
                        f"- Fullscreen required: {'Yes' if e.require_fullscreen else 'No'}"
                    )
                return "You currently have an exam attempt in progress."

            course_ids = [c.get("id") for c in (ctx.get("courses") or []) if c.get("id") is not None]
            if not course_ids:
                return "You are not enrolled in any courses yet, so there are no exams to check."

            exams = (
                Exam.query.filter(Exam.course_id.in_(course_ids), Exam.is_published == True)
                .order_by(Exam.id.desc())
                .limit(20)
                .all()
            )
            if not exams:
                return "No published exams found for your enrolled courses."

            lines = ["Exam status (attempts left):"]
            for e in exams:
                used = ExamAttempt.query.filter(
                    ExamAttempt.exam_id == e.id,
                    ExamAttempt.student_id == user_id,
                    ExamAttempt.status.in_(["in_progress", "submitted", "disqualified"]),
                ).count()
                max_attempts = int(e.max_attempts or 1)
                left = max(0, max_attempts - used)
                lines.append(
                    f"- {e.title}: {left} left (camera={'Yes' if e.require_camera else 'No'}, fullscreen={'Yes' if e.require_fullscreen else 'No'})"
                )
            return "\n".join(lines)
        except (OperationalError, ProgrammingError):
            return "Exam status is unavailable right now (database not migrated yet)."

    if intent == "show_interests":
        try:
            rows = (
                UserInterestDomain.query.filter_by(user_id=user_id, source="explicit")
                .order_by(UserInterestDomain.domain.asc())
                .with_entities(UserInterestDomain.domain)
                .all()
            )
            domains = [r[0] for r in rows if r and r[0]]
            if not domains:
                return "You haven't set any interest domains yet. Try: \"Set my interests: java, dsa\""
            return "Your interest domains: " + ", ".join(domains)
        except Exception:
            return "I couldn't load your interests right now."

    if intent == "set_interests":
        raw = None
        m = re.search(r"(set my interests|update interests|my interests are)\s*[:\\-]?\\s*(.+)$", message or "", flags=re.I)
        if m:
            raw = m.group(2)
        else:
            m2 = re.search(r"interests?\\s*[:\\-]?\\s*(.+)$", message or "", flags=re.I)
            raw = m2.group(1) if m2 else None

        if not raw:
            return "Tell me your interests like: \"Set my interests: java, dsa, python\""

        try:
            set_user_interest_domains(user_id, raw, weight=1.0, source="explicit")
            db.session.commit()
            return "Saved your interests. Recommendations will improve as you interact more."
        except Exception:
            db.session.rollback()
            return "I couldn't save your interests right now. Please try again."

    return None


def _auto_create_table(table):
    try:
        if (os.environ.get("JARVIS_AUTO_CREATE_TABLES") or "1") != "1":
            return False
        insp = inspect(db.engine)
        if insp.has_table(table.name):
            return True
        table.create(db.engine, checkfirst=True)
        return True
    except Exception:
        return False


def ensure_chat_tables():
    ok = True
    ok = _auto_create_table(ChatThread.__table__) and ok
    ok = _auto_create_table(ChatMessage.__table__) and ok
    return ok


def get_or_create_thread(user_id):
    try:
        ensure_chat_tables()
        thread = ChatThread.query.filter_by(user_id=user_id).order_by(ChatThread.updated_at.desc()).first()
        if not thread:
            thread = ChatThread(user_id=user_id, title="JARVIS Chat")
            db.session.add(thread)
            db.session.commit()
        return thread
    except (OperationalError, ProgrammingError):
        ensure_chat_tables()
        return None


def add_message(thread_id, role, content, meta=None):
    if not thread_id:
        return None
    try:
        ensure_chat_tables()
        msg = ChatMessage(thread_id=thread_id, role=role, content=content, meta_json=json.dumps(meta) if meta else None)
        db.session.add(msg)
        db.session.commit()
        return msg
    except (OperationalError, ProgrammingError):
        ensure_chat_tables()
        return None


def agent_answer(user_id, message):
    # Be defensive: this function is called from a Flask route that already checks
    # auth/role, but we avoid leaking technical errors to the UI if the DB is not ready.
    user = None
    try:
        user = User.query.get(user_id)
    except (OperationalError, ProgrammingError):
        user = None
    except Exception:
        user = None

    if user and user.role != "student":
        return "JARVIS is available only for students."

    msg = (message or "").strip()
    if not msg:
        return "Please type a question. " + SUPPORTED_ACTIONS_TEXT

    if _looks_like_cheating(msg):
        return "I can't help with answers to exams or quizzes. I can explain concepts or help you revise instead."

    # Avoid expensive context loading unless needed; keep the chatbot responsive.

    try:
        direct = _direct_lms_answer(user_id, msg)
    except Exception:
        logger.exception("JARVIS direct answer failed")
        return "Something went wrong. Please try again."

    if direct:
        return _safe_text(direct, "Something went wrong. Please try again.")

    # If enabled and configured, use AI to answer normal conversation/learning questions.
    if _ai_enabled():
        ctx_light = {"courses": []}
        try:
            ctx_light = _student_context_light(user_id)
        except Exception:
            ctx_light = {"courses": []}

        ai_reply = _ai_answer(user_id, msg, ctx_light)
        if ai_reply:
            return _safe_text(ai_reply, "Something went wrong. Please try again.")
        return _safe_text(
            "I couldn't reach the AI right now. Please try again in a moment.\n" + SUPPORTED_ACTIONS_TEXT,
            "Something went wrong. Please try again.",
        )

    # Final controlled fallback.
    return _safe_text(
        _recovery_prefix(msg) + "I didn't understand that. " + SUPPORTED_ACTIONS_TEXT,
        "I didn't understand that. " + SUPPORTED_ACTIONS_TEXT,
    )
