from flask import Blueprint, render_template, session
from datetime import datetime
from sqlalchemy import func, desc
from sqlalchemy.orm import joinedload

from app.extensions import db
from models import User, Instructor, Course, Assignment, Enrollment

main_bp = Blueprint('main', __name__)

@main_bp.route('/')
def index():
    stats = {
        "courses": 0,
        "students": 0,
        "instructors": 0,
        "assignments": 0,
        "enrollments": 0,
    }
    featured_courses = []

    try:
        stats["courses"] = Course.query.count()
        stats["students"] = User.query.filter_by(role="student").count()
        # Instructors exist both as User.role and Instructor rows; prefer role count for dashboard-facing number.
        stats["instructors"] = User.query.filter_by(role="instructor").count()
        stats["assignments"] = Assignment.query.count()
        stats["enrollments"] = Enrollment.query.count()

        course_rows = (
            db.session.query(
                Course,
                func.count(Enrollment.id).label("enrollment_count"),
            )
            .outerjoin(Enrollment, Enrollment.course_id == Course.id)
            .options(joinedload(Course.instructor).joinedload(Instructor.user))
            .group_by(Course.id)
            .order_by(desc("enrollment_count"), Course.title.asc())
            .limit(6)
            .all()
        )
        for course, enrollment_count in course_rows:
            instructor_name = None
            if course.instructor and getattr(course.instructor, "user", None):
                instructor_name = course.instructor.user.fullname or course.instructor.user.username
            featured_courses.append(
                {
                    "id": course.id,
                    "title": course.title,
                    "description": course.description or "",
                    "thumbnail": course.thumbnail,
                    "instructor_name": instructor_name,
                    "enrollment_count": int(enrollment_count or 0),
                }
            )
    except Exception:
        # If DB is not reachable (e.g., during first setup), render a safe landing page.
        pass

    return render_template(
        "index.html",
        stats=stats,
        featured_courses=featured_courses,
        role=session.get("role"),
        current_year=datetime.utcnow().year,
    )

@main_bp.route('/about')
def about():
    return render_template('about.html')

@main_bp.route('/contact')
def contact():
    return render_template('contact.html')
