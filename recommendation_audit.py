"""
Quick audit helper for the recommendation engine.

Shows:
  - courses missing domain tags
  - students missing explicit interest domains

Run:
  python recommendation_audit.py
"""

from app import create_app
from app.extensions import db
from models import Course, CourseDomain, User, UserInterestDomain


def main():
    app = create_app()
    with app.app_context():
        print("=== Courses without domains ===")
        rows = (
            db.session.query(Course)
            .outerjoin(CourseDomain, CourseDomain.course_id == Course.id)
            .group_by(Course.id)
            .having(db.func.count(CourseDomain.id) == 0)
            .order_by(Course.id.asc())
            .all()
        )
        if not rows:
            print("OK: every course has at least one domain.")
        else:
            for c in rows:
                print(f"- #{c.id}: {c.title}")

        print("\n=== Students without interest domains ===")
        students = User.query.filter_by(role="student").order_by(User.id.asc()).all()
        missing = 0
        for u in students:
            has = (
                UserInterestDomain.query.filter_by(user_id=u.id, source="explicit").first()
                is not None
            )
            if not has:
                missing += 1
                print(f"- #{u.id}: {u.username} ({u.email})")
        if missing == 0:
            print("OK: every student has explicit interest domains.")


if __name__ == "__main__":
    main()

