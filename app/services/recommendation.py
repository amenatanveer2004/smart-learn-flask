import random
import re
from collections import defaultdict
from datetime import datetime
from math import log

from sqlalchemy import case, desc
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import joinedload

from app.extensions import db
from models import (
    ActivityEvent,
    Course,
    CourseDomain,
    Enrollment,
    UserDomainWeight,
    UserInteraction,
    UserInterestDomain,
)


_DOMAIN_TOKEN_RE = re.compile(r"[^a-z0-9 +#._-]+")
_DECAY_BASE = 0.95
_NEGATIVE_EXCLUDE_THRESHOLD = -5.0

_ACTION_DELTAS = {
    # Spec actions
    "view": 1.0,
    "interested": 3.0,
    "enroll": 6.0,
    "not_interested": -5.0,
    # Back-compat mappings
    "recommend_like": 3.0,
    "recommend_dislike": -5.0,
    "view_course": 1.0,
}


def _normalize_domains(raw):
    if not raw:
        return []
    if isinstance(raw, (list, tuple, set)):
        parts = []
        for x in raw:
            parts.extend(str(x).split(","))
    else:
        parts = re.split(r"[,;\n\r]+", str(raw))
    out = []
    seen = set()
    for p in parts:
        p = (p or "").strip().lower()
        if not p:
            continue
        p = _DOMAIN_TOKEN_RE.sub(" ", p)
        p = re.sub(r"\s+", " ", p).strip()
        if not p:
            continue
        if len(p) > 80:
            p = p[:80].strip()
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def set_course_domains(course_id, domains):
    normalized = _normalize_domains(domains)
    CourseDomain.query.filter_by(course_id=course_id).delete()
    for d in normalized:
        db.session.add(CourseDomain(course_id=course_id, domain=d))
    return normalized


def set_user_interest_domains(user_id, domains, weight=1.0, source="explicit"):
    normalized = _normalize_domains(domains)
    UserInterestDomain.query.filter_by(user_id=user_id, source=source).delete()
    for d in normalized:
        db.session.add(UserInterestDomain(user_id=user_id, domain=d, weight=float(weight or 1.0), source=source))

    # Seed/strengthen the adaptive profile with explicit interests.
    # Use a floor (not additive) so repeated saves don't inflate weights.
    try:
        now = datetime.utcnow()
        for d in normalized:
            _ensure_user_domain_weight_floor(user_id, d, floor=_ACTION_DELTAS["interested"], now=now)
    except (OperationalError, ProgrammingError):
        pass
    return normalized


def _upsert_interest(user_id, domain, delta, source):
    domain = (domain or "").strip().lower()
    if not domain:
        return
    row = UserInterestDomain.query.filter_by(user_id=user_id, domain=domain, source=source).first()
    if not row:
        row = UserInterestDomain(user_id=user_id, domain=domain, weight=0.0, source=source)
        db.session.add(row)
    w = float(row.weight or 0.0) + float(delta or 0.0)
    row.weight = max(0.0, min(1.0, w))


def apply_course_feedback(user_id, course_id, action):
    """
    action:
      - like: boosts implicit interest weights for the course's domains
      - dislike: records negative domains to avoid in recommendations
    """
    domains = (
        CourseDomain.query.filter_by(course_id=course_id)
        .with_entities(CourseDomain.domain)
        .all()
    )
    course_domains = [r[0] for r in domains if r and r[0]]
    if not course_domains:
        return []

    # Keep legacy tables for compatibility, but also update the adaptive domain model.
    if action == "like":
        for d in course_domains:
            _upsert_interest(user_id, d, delta=0.2, source="implicit")
        try:
            track_user_interaction(user_id, course_id, event_type="interested")
        except Exception:
            pass
    elif action == "dislike":
        for d in course_domains:
            _upsert_interest(user_id, d, delta=1.0, source="explicit_negative")
        try:
            track_user_interaction(user_id, course_id, event_type="not_interested")
        except Exception:
            pass
    return course_domains


def get_user_course_feedback_map(user_id, course_ids=None):
    """
    Returns {course_id: "like"|"dislike"} based on the user's latest feedback
    events for each course.
    """
    q = ActivityEvent.query.filter(
        ActivityEvent.user_id == user_id,
        ActivityEvent.entity_type == "course",
        ActivityEvent.event_type.in_(["recommend_like", "recommend_dislike"]),
    )
    if course_ids:
        q = q.filter(ActivityEvent.entity_id.in_(list(course_ids)))

    rows = q.order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc()).limit(2000).all()
    out = {}
    for ev in rows:
        cid = ev.entity_id
        if not cid or cid in out:
            continue
        out[cid] = "like" if ev.event_type == "recommend_like" else "dislike"
    return out


def _days_since(dt, now):
    try:
        return max(0.0, (now - dt).total_seconds() / 86400.0)
    except Exception:
        return 0.0


def _decayed_weight(weight, last_updated, now):
    w = float(weight or 0.0)
    if not last_updated:
        return w
    days = _days_since(last_updated, now)
    return w * (_DECAY_BASE**days)


def _ensure_user_domain_weight_floor(user_id, domain, floor, now=None):
    now = now or datetime.utcnow()
    domain = (domain or "").strip().lower()
    if not domain:
        return
    row = UserDomainWeight.query.filter_by(user_id=user_id, domain=domain).first()
    if not row:
        db.session.add(UserDomainWeight(user_id=user_id, domain=domain, weight=float(floor), last_updated=now))
        return
    current = _decayed_weight(row.weight, row.last_updated, now)
    if current < float(floor):
        row.weight = float(floor)
    else:
        row.weight = float(current)
    row.last_updated = now


def _upsert_user_domain_weight(user_id, domain, delta, now=None):
    now = now or datetime.utcnow()
    domain = (domain or "").strip().lower()
    if not domain:
        return
    row = UserDomainWeight.query.filter_by(user_id=user_id, domain=domain).first()
    if not row:
        db.session.add(UserDomainWeight(user_id=user_id, domain=domain, weight=float(delta), last_updated=now))
        return
    current = _decayed_weight(row.weight, row.last_updated, now)
    row.weight = float(current + float(delta or 0.0))
    row.last_updated = now


def track_user_interaction(user_id, course_id, event_type, meta=None):
    """
    Stores interaction and updates adaptive user-domain weights.

    event_type: view | interested | enroll | not_interested
    """
    if not user_id or not course_id:
        return False
    et = (event_type or "").strip().lower()
    if not et:
        return False

    delta = _ACTION_DELTAS.get(et)
    if delta is None:
        return False

    now = datetime.utcnow()
    db.session.add(UserInteraction(user_id=int(user_id), course_id=int(course_id), event_type=et[:50], meta_json=(meta or None), created_at=now))

    domains = (
        CourseDomain.query.filter_by(course_id=course_id)
        .with_entities(CourseDomain.domain)
        .all()
    )
    course_domains = [r[0] for r in domains if r and r[0]]
    for d in course_domains:
        _upsert_user_domain_weight(user_id, d, delta=delta, now=now)
    return True


def _get_user_profile_decayed(user_id, now=None, max_domains=200):
    now = now or datetime.utcnow()
    rows = (
        UserDomainWeight.query.filter_by(user_id=user_id)
        .order_by(UserDomainWeight.last_updated.desc())
        .limit(max(1, int(max_domains or 0)))
        .all()
    )
    weights = {}
    for r in rows:
        if not r or not r.domain:
            continue
        weights[r.domain] = float(_decayed_weight(r.weight, r.last_updated, now))
    return weights


def recommend_feed_for_user(user_id, limit=10, exploration_ratio=0.15, exclude_course_ids=None):
    """
    Returns:
      {
        recommended: list[{course, score, reasons}],
        exploration: list[{course, score, reasons}],
      }
    """
    limit = max(0, int(limit or 0))
    if limit == 0:
        return {"recommended": [], "exploration": []}

    exclude_course_ids = set(exclude_course_ids or [])

    now = datetime.utcnow()
    weights = _get_user_profile_decayed(int(user_id), now=now, max_domains=250)

    blocked_domains = {d for d, w in (weights or {}).items() if w < _NEGATIVE_EXCLUDE_THRESHOLD}

    # Dominant positive domains for "exploration" filtering.
    dominant = [d for d, w in sorted((weights or {}).items(), key=lambda x: x[1], reverse=True) if w > 0][:3]
    dominant_set = set(dominant)

    enrolled_ids = [r[0] for r in db.session.query(Enrollment.course_id).filter(Enrollment.student_id == user_id).all()]
    enrolled_set = set(enrolled_ids)

    pop_sq = (
        db.session.query(Enrollment.course_id.label("course_id"), db.func.count(Enrollment.id).label("pop"))
        .group_by(Enrollment.course_id)
        .subquery()
    )

    # Candidate pool: take a bounded set for performance.
    candidate_pool = max(120, limit * 40)

    base_q = (
        db.session.query(Course.id.label("course_id"), db.func.coalesce(pop_sq.c.pop, 0).label("pop"))
        .outerjoin(pop_sq, pop_sq.c.course_id == Course.id)
    )
    if enrolled_set:
        base_q = base_q.filter(~Course.id.in_(enrolled_set))
    if exclude_course_ids:
        base_q = base_q.filter(~Course.id.in_(exclude_course_ids))

    if blocked_domains:
        blocked_course_ids = (
            db.session.query(CourseDomain.course_id)
            .filter(CourseDomain.domain.in_(list(blocked_domains)))
            .distinct()
        )
        base_q = base_q.filter(~Course.id.in_(blocked_course_ids))

    # Use the user's most relevant domains to shortlist candidates; fallback to popularity.
    top_for_query = [d for d, _ in sorted((weights or {}).items(), key=lambda x: abs(x[1]), reverse=True)[:30] if d]
    if top_for_query:
        whens = [(CourseDomain.domain == d, float(weights.get(d, 0.0))) for d in top_for_query]
        domain_sum = db.func.sum(case(*whens, else_=0.0))
        q = base_q.join(CourseDomain, CourseDomain.course_id == Course.id).filter(CourseDomain.domain.in_(top_for_query))
        rows = (
            q.group_by(Course.id, pop_sq.c.pop)
            .order_by(desc(domain_sum), desc(db.func.coalesce(pop_sq.c.pop, 0)), desc(Course.id))
            .limit(candidate_pool)
            .all()
        )
    else:
        rows = (
            base_q.order_by(desc(db.func.coalesce(pop_sq.c.pop, 0)), desc(Course.id))
            .limit(candidate_pool)
            .all()
        )

    candidate_ids = [int(r.course_id) for r in (rows or []) if r and r.course_id]
    candidate_pop = {int(r.course_id): int(r.pop or 0) for r in (rows or []) if r and r.course_id}

    if not candidate_ids:
        return {"recommended": [], "exploration": []}

    courses = (
        Course.query.options(joinedload(Course.domains))
        .filter(Course.id.in_(candidate_ids))
        .all()
    )
    by_id = {c.id: c for c in courses if c and c.id}
    ordered_courses = [by_id.get(cid) for cid in candidate_ids if cid in by_id]

    scored = []
    for c in ordered_courses:
        domains = [cd.domain for cd in (getattr(c, "domains", None) or []) if cd and cd.domain]
        domain_score = 0.0
        matched = []
        for d in domains:
            if d in weights:
                domain_score += float(weights.get(d, 0.0))
                matched.append(d)
        pop = int(candidate_pop.get(c.id, 0))
        score = float(domain_score + (0.2 * float(pop)))

        reasons = []
        if matched:
            best = sorted(set(matched), key=lambda x: weights.get(x, 0.0), reverse=True)[:1]
            if best:
                reasons.append(f"Based on your interest in {best[0]}")
        if not matched:
            reasons.append("Popular among learners" if pop > 0 else "Explore new domains")

        scored.append(
            {
                "course": c,
                "score": score,
                "popularity": pop,
                "matched": matched,
                "domains": domains,
                "reasons": reasons,
            }
        )

    scored.sort(key=lambda r: (r["score"], r["popularity"], r["course"].id), reverse=True)

    exploration_ratio = float(exploration_ratio or 0.0)
    exploration_ratio = max(0.0, min(0.2, exploration_ratio))
    explore_n = int(round(limit * exploration_ratio))
    if explore_n <= 0 and limit >= 8:
        explore_n = 1
    primary_n = max(0, limit - explore_n)

    primary = []
    exploration = []

    # Pick exploration from courses outside dominant domains where possible.
    explore_pool = [r for r in scored if dominant_set and not (set(r["domains"]) & dominant_set)]
    if not explore_pool:
        explore_pool = [r for r in scored if not r["matched"]]

    # Deterministic-ish daily shuffle to keep UX stable.
    day_seed = int(now.strftime("%Y%m%d"))
    rng = random.Random(int(user_id) * 1000003 + day_seed)
    rng.shuffle(explore_pool)
    exploration = explore_pool[:explore_n]

    used_ids = {r["course"].id for r in exploration}
    for r in scored:
        if r["course"].id in used_ids:
            continue
        primary.append(r)
        if len(primary) >= primary_n:
            break

    return {
        "recommended": [{"course": r["course"], "score": r["score"], "reasons": r["reasons"]} for r in primary[:primary_n]],
        "exploration": [{"course": r["course"], "score": r["score"], "reasons": (r["reasons"] or ["Explore"]) } for r in exploration],
    }


def recommend_courses_for_user(user_id, limit=5, exclude_course_ids=None):
    # Backward-compatible wrapper: returns the ranked list (recommended + exploration).
    feed = recommend_feed_for_user(user_id, limit=limit, exploration_ratio=0.15, exclude_course_ids=exclude_course_ids)
    return (feed.get("recommended") or []) + (feed.get("exploration") or [])
