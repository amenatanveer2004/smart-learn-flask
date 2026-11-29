import os
import uuid
from datetime import datetime
from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, send_from_directory, current_app
from werkzeug.utils import secure_filename
from werkzeug.security import check_password_hash, generate_password_hash
from sqlalchemy import inspect
from app.extensions import db
from models import (
    User, Course, Assignment, Instructor, Enrollment, Video, Submission, UserVideoProgress,
    Exam, ExamQuestion, ExamOption, ExamAttempt, ProctorEvent, ProctorSnapshot,
    WeeklyQuiz, WeeklyQuizQuestion, WeeklyQuizOption, DiscussionThread, DiscussionPost
)
from app.services.recommendation import set_course_domains

instructor_bp = Blueprint('instructor', __name__)

def _ensure_discussion_tables():
    """
    Safety net: if migrations weren't applied, create discussion tables.
    Does not drop/alter any existing tables.
    """
    try:
        if (os.environ.get("DISCUSSIONS_AUTO_CREATE_TABLES") or "1") != "1":
            return False
    except Exception:
        return False

    try:
        insp = inspect(db.engine)
        if not insp.has_table(DiscussionThread.__tablename__):
            DiscussionThread.__table__.create(db.engine, checkfirst=True)
        if not insp.has_table(DiscussionPost.__tablename__):
            DiscussionPost.__table__.create(db.engine, checkfirst=True)
        return True
    except Exception:
        return False

def _save_thumbnail(upload):
    """
    Save an uploaded thumbnail to `static/thumbnails/` with a unique, URL-safe filename.
    Returns the DB path like `thumbnails/<name>` or None.
    """
    if not upload or not getattr(upload, "filename", None):
        return None

    original = secure_filename(upload.filename)
    _, ext = os.path.splitext(original)
    ext = (ext or "").lower()
    if ext not in [".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"]:
        # Default to .png if extension is missing/unknown.
        ext = ".png"

    filename = f"{uuid.uuid4().hex}{ext}"
    # `current_app.static_folder` is an absolute path (configured in `create_app`).
    full_path = os.path.join(current_app.static_folder, "thumbnails", filename)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    upload.save(full_path)
    return f"thumbnails/{filename}"

def convert_to_embed_url(url):
    import re
    if not url:
        return ''
    if 'youtube.com/watch?v=' in url:
        video_id = re.search(r'v=([^&]+)', url).group(1)
        return f'https://www.youtube.com/embed/{video_id}'
    if 'youtu.be/' in url:
        video_id = re.search(r'youtu\.be/([^?]+)', url).group(1)
        return f'https://www.youtube.com/embed/{video_id}'
    return url

def _require_instructor():
    if 'user_id' not in session:
        return None, None, redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return None, None, redirect(url_for('auth.login'))
    if user.role != 'instructor':
        return None, None, redirect(url_for('student.dashboard'))
    instructor = Instructor.query.filter_by(user_id=user.id).first()
    if not instructor:
        flash('Instructor profile missing. Contact admin.', 'error')
        return None, None, redirect(url_for('auth.logout'))
    return user, instructor, None

def _parse_due_date(raw_value):
    if not raw_value:
        return None
    for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d'):
        try:
            return datetime.strptime(raw_value, fmt)
        except ValueError:
            continue
    return None

def _parse_week_of(raw_value):
    """
    Parse YYYY-MM-DD to a date. Expected to represent the week start (e.g., Monday).
    """
    if not raw_value:
        return None
    try:
        return datetime.strptime(raw_value, '%Y-%m-%d').date()
    except ValueError:
        return None

@instructor_bp.route('/instructor_dashboard')
def instructor_dashboard():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    num_courses = Course.query.filter_by(instructor_id=instructor.id).count()
    total_students = db.session.query(db.func.count(Enrollment.id)).join(Course, Enrollment.course_id == Course.id).filter(
        Course.instructor_id == instructor.id
    ).scalar()
    ungraded_assignments = db.session.query(Submission).select_from(Submission).join(
        Assignment, Submission.assignment_id == Assignment.id
    ).join(
        Course, Assignment.course_id == Course.id
    ).filter(
        Course.instructor_id == instructor.id, Submission.grade.is_(None)
    ).count()
    recent_submissions = db.session.query(
        Submission,
        User.fullname,
        Assignment.title,
        Course.title.label('course_title')
    ).select_from(Submission).join(
        Assignment, Submission.assignment_id == Assignment.id
    ).join(
        Course, Assignment.course_id == Course.id
    ).join(
        User, Submission.student_id == User.id
    ).filter(
        Course.instructor_id == instructor.id
    ).order_by(
        Submission.submission_date.desc()
    ).limit(5).all()
    return render_template('instructor_dashboard.html', user=user, num_courses=num_courses, total_students=total_students, ungraded_assignments=ungraded_assignments, recent_submissions=recent_submissions)


@instructor_bp.route('/instructor/quizzes')
def manage_weekly_quizzes():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    quiz_count_by_course_id = {}
    if courses:
        rows = (
            db.session.query(WeeklyQuiz.course_id, db.func.count(WeeklyQuiz.id))
            .filter(WeeklyQuiz.course_id.in_([c.id for c in courses]))
            .group_by(WeeklyQuiz.course_id)
            .all()
        )
        quiz_count_by_course_id = {int(course_id): int(count) for course_id, count in rows}

    return render_template(
        'instructor_quizzes.html',
        user=user,
        courses=courses,
        quiz_count_by_course_id=quiz_count_by_course_id,
        active_page='weekly_quizzes',
    )

@instructor_bp.route('/instructor/quizzes/<int:course_id>', methods=['GET', 'POST'])
def weekly_quiz_course(course_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_weekly_quizzes'))

    if request.method == 'POST':
        week_of = _parse_week_of((request.form.get('week_of') or '').strip())
        title = (request.form.get('title') or '').strip()
        if not week_of:
            flash('Week start date is required.', 'error')
            return redirect(url_for('instructor.weekly_quiz_course', course_id=course.id))
        if not title:
            title = f"Weekly Quiz ({week_of.isoformat()})"

        existing = WeeklyQuiz.query.filter_by(course_id=course.id, week_of=week_of).first()
        if existing:
            flash('A quiz for this week already exists. Edit it instead.', 'error')
            return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=existing.id))

        quiz = WeeklyQuiz(
            course_id=course.id,
            instructor_id=instructor.id,
            title=title,
            week_of=week_of,
            is_published=False,
        )
        db.session.add(quiz)
        db.session.commit()
        flash('Weekly quiz created (Draft).', 'success')
        return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

    quizzes = WeeklyQuiz.query.filter_by(course_id=course.id, instructor_id=instructor.id).order_by(WeeklyQuiz.week_of.desc()).all()
    q_counts = {}
    if quizzes:
        quiz_ids = [q.id for q in quizzes]
        rows = (
            db.session.query(WeeklyQuizQuestion.quiz_id, db.func.count(WeeklyQuizQuestion.id))
            .filter(WeeklyQuizQuestion.quiz_id.in_(quiz_ids))
            .group_by(WeeklyQuizQuestion.quiz_id)
            .all()
        )
        q_counts = {int(quiz_id): int(count) for quiz_id, count in rows}

    return render_template(
        'instructor_quizzes_course.html',
        user=user,
        course=course,
        quizzes=quizzes,
        question_count_by_quiz_id=q_counts,
        active_page='weekly_quizzes',
    )

@instructor_bp.route('/instructor/quizzes/<int:course_id>/<int:quiz_id>', methods=['GET', 'POST'])
def weekly_quiz_edit(course_id, quiz_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_weekly_quizzes'))

    quiz = WeeklyQuiz.query.filter_by(id=quiz_id, course_id=course.id, instructor_id=instructor.id).first()
    if not quiz:
        flash('Weekly quiz not found.', 'error')
        return redirect(url_for('instructor.weekly_quiz_course', course_id=course.id))

    if request.method == 'POST':
        action = request.form.get('action') or ''

        if action == 'save_settings':
            title = (request.form.get('title') or '').strip() or quiz.title
            instructions = (request.form.get('instructions') or '').strip() or None
            week_of = _parse_week_of((request.form.get('week_of') or '').strip()) or quiz.week_of
            is_published = (request.form.get('is_published') == 'on')

            if is_published and (not quiz.questions or len(quiz.questions) == 0):
                flash('Add at least one question before publishing.', 'error')
                is_published = False

            collision = WeeklyQuiz.query.filter(
                WeeklyQuiz.course_id == course.id,
                WeeklyQuiz.week_of == week_of,
                WeeklyQuiz.id != quiz.id
            ).first()
            if collision:
                flash('Another quiz already exists for that week.', 'error')
                return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

            quiz.title = title
            quiz.instructions = instructions
            quiz.week_of = week_of
            quiz.is_published = is_published
            db.session.commit()
            flash('Weekly quiz saved.', 'success')
            return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

        if action == 'add_question':
            prompt = (request.form.get('prompt') or '').strip()
            points = request.form.get('points', type=int) or 1
            option_a = (request.form.get('option_a') or '').strip()
            option_b = (request.form.get('option_b') or '').strip()
            option_c = (request.form.get('option_c') or '').strip()
            option_d = (request.form.get('option_d') or '').strip()
            correct = request.form.get('correct_option') or 'A'

            if not prompt or not option_a or not option_b:
                flash('Question prompt and at least options A and B are required.', 'error')
                return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

            next_order = (db.session.query(db.func.max(WeeklyQuizQuestion.order)).filter_by(quiz_id=quiz.id).scalar() or 0) + 1
            question = WeeklyQuizQuestion(quiz_id=quiz.id, prompt=prompt, points=max(1, points), order=next_order)
            db.session.add(question)
            db.session.flush()

            options = [
                ('A', option_a),
                ('B', option_b),
                ('C', option_c),
                ('D', option_d),
            ]
            for key, text in options:
                if not text:
                    continue
                db.session.add(WeeklyQuizOption(question_id=question.id, text=text, is_correct=(key == correct)))

            db.session.commit()
            flash('Question added.', 'success')
            return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

        if action == 'delete_question':
            question_id = request.form.get('question_id', type=int)
            question = WeeklyQuizQuestion.query.filter_by(id=question_id, quiz_id=quiz.id).first()
            if not question:
                flash('Question not found.', 'error')
                return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))
            db.session.delete(question)
            db.session.commit()
            flash('Question deleted.', 'success')
            return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

        if action == 'delete_quiz':
            db.session.delete(quiz)
            db.session.commit()
            flash('Weekly quiz deleted.', 'success')
            return redirect(url_for('instructor.weekly_quiz_course', course_id=course.id))

        flash('Unsupported action.', 'error')
        return redirect(url_for('instructor.weekly_quiz_edit', course_id=course.id, quiz_id=quiz.id))

    questions = WeeklyQuizQuestion.query.filter_by(quiz_id=quiz.id).order_by(WeeklyQuizQuestion.order.asc()).all()
    return render_template('instructor_quiz_edit.html', user=user, course=course, quiz=quiz, questions=questions, active_page='weekly_quizzes')

@instructor_bp.route('/manage_courses_instructor', methods=['GET', 'POST'])
def manage_courses_instructor():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    if request.method == 'POST':
        title = (request.form.get('title') or '').strip()
        description = request.form.get('description')
        domains_raw = request.form.get('domains')
        thumbnail = request.files.get('thumbnail')
        if not title:
            flash('Course title is required.', 'error')
            return redirect(url_for('instructor.manage_courses_instructor', action='add'))
        thumbnail_path = _save_thumbnail(thumbnail)
        course = Course(title=title, description=description, instructor_id=instructor.id, thumbnail=thumbnail_path)
        db.session.add(course)
        db.session.commit()
        try:
            set_course_domains(course.id, domains_raw)
            db.session.commit()
        except Exception:
            db.session.rollback()
        flash('Course created successfully.', 'success')
        return redirect(url_for('instructor.manage_courses_instructor'))
    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    show_create_form = request.args.get('action') == 'add'
    return render_template('manage_courses_instructor.html', user=user, courses=courses, show_create_form=show_create_form)

@instructor_bp.route('/manage_videos/<int:course_id>')
def manage_videos(course_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized course access.', 'error')
        return redirect(url_for('instructor.manage_courses_instructor'))
    videos = Video.query.filter_by(course_id=course_id).order_by(Video.order).all()
    return render_template('manage_videos.html', user=user, course=course, videos=videos)

@instructor_bp.route('/add_video/<int:course_id>', methods=['POST'])
def add_video(course_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_courses_instructor'))

    title = (request.form.get('title') or '').strip()
    url = convert_to_embed_url(request.form.get('url'))
    try:
        order = int(request.form.get('order') or 1)
    except ValueError:
        order = 1
    if not title or not url:
        flash('Video title and URL are required.', 'error')
        return redirect(url_for('instructor.manage_videos', course_id=course_id))

    video = Video(title=title, url=url, course_id=course_id, order=order)
    db.session.add(video)
    db.session.commit()
    flash('Video added successfully.', 'success')
    return redirect(url_for('instructor.manage_videos', course_id=course_id))


@instructor_bp.route('/edit_video/<int:video_id>', methods=['GET', 'POST'])
def edit_video(video_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    video = Video.query.get_or_404(video_id)
    course = Course.query.get(video.course_id)
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_courses_instructor'))

    if request.method == 'POST':
        video.title = (request.form.get('title') or '').strip()
        video.url = convert_to_embed_url(request.form.get('url'))
        try:
            video.order = int(request.form.get('order') or 1)
        except ValueError:
            video.order = 1
        db.session.commit()
        flash('Video updated successfully.', 'success')
        return redirect(url_for('instructor.manage_videos', course_id=video.course_id))
    return render_template('edit_video.html', user=user, video=video)


@instructor_bp.route('/delete_video/<int:video_id>', methods=['POST'])
def delete_video(video_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    video = Video.query.get_or_404(video_id)
    course = Course.query.get(video.course_id)
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_courses_instructor'))

    UserVideoProgress.query.filter_by(video_id=video_id).delete()
    course_id = video.course_id
    db.session.delete(video)
    db.session.commit()
    flash('Video deleted successfully.', 'success')
    return redirect(url_for('instructor.manage_videos', course_id=course_id))


@instructor_bp.route('/instructor_assignments')
def instructor_assignments():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    selected_course_id = request.args.get('course_id', type=int)
    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    assignments_query = db.session.query(Assignment).join(Course, Assignment.course_id == Course.id).filter(
        Course.instructor_id == instructor.id
    )
    if selected_course_id:
        assignments_query = assignments_query.filter(Assignment.course_id == selected_course_id)
    assignments = assignments_query.order_by(Assignment.due_date.asc()).all()
    return render_template('instructor_assignments.html', user=user, courses=courses, assignments=assignments, selected_course_id=selected_course_id)


@instructor_bp.route('/instructor/exams')
def manage_exams():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    exam_by_course_id = {}
    attempt_count_by_exam_id = {}
    if courses:
        exams = Exam.query.filter(Exam.course_id.in_([c.id for c in courses])).all()
        exam_by_course_id = {e.course_id: e for e in exams}
        exam_ids = [e.id for e in exams]
        if exam_ids:
            rows = (
                db.session.query(ExamAttempt.exam_id, db.func.count(ExamAttempt.id))
                .filter(ExamAttempt.exam_id.in_(exam_ids))
                .group_by(ExamAttempt.exam_id)
                .all()
            )
            attempt_count_by_exam_id = {int(exam_id): int(count) for exam_id, count in rows}

    return render_template(
        'instructor_exams.html',
        user=user,
        courses=courses,
        exam_by_course_id=exam_by_course_id,
        attempt_count_by_exam_id=attempt_count_by_exam_id,
    )


@instructor_bp.route('/instructor/exams/<int:course_id>/reset', methods=['POST'])
def reset_exam(course_id):
    """
    "Re-conduct" an exam by deleting all attempts (and their answers/proctoring events)
    so students can take it again. Leaves questions/settings intact and sets the exam to Draft.
    """
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_exams'))

    exam = Exam.query.filter_by(course_id=course.id, instructor_id=instructor.id).first()
    if not exam:
        flash('Exam not found.', 'error')
        return redirect(url_for('instructor.manage_exams'))

    attempts = ExamAttempt.query.filter_by(exam_id=exam.id).all()
    deleted = 0
    for a in attempts:
        db.session.delete(a)
        deleted += 1

    exam.is_published = False
    db.session.commit()
    flash(f'Exam reset: deleted {deleted} attempt(s). Exam is now Draft—publish when ready.', 'success')
    return redirect(url_for('instructor.manage_exams'))


@instructor_bp.route('/instructor/exams/<int:course_id>/delete', methods=['POST'])
def delete_exam(course_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_exams'))

    exam = Exam.query.filter_by(course_id=course.id, instructor_id=instructor.id).first()
    if not exam:
        flash('Exam not found.', 'error')
        return redirect(url_for('instructor.manage_exams'))

    # Remove attempts first to avoid FK constraints; deleting attempts cascades answers + proctoring rows.
    attempts = ExamAttempt.query.filter_by(exam_id=exam.id).all()
    for a in attempts:
        db.session.delete(a)

    db.session.delete(exam)
    db.session.commit()
    flash('Exam deleted. You can create a new exam anytime.', 'success')
    return redirect(url_for('instructor.manage_exams'))


@instructor_bp.route('/instructor/exams/<int:course_id>', methods=['GET', 'POST'])
def edit_exam(course_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.manage_exams'))

    exam = Exam.query.filter_by(course_id=course.id).first()
    if not exam:
        exam = Exam(course_id=course.id, instructor_id=instructor.id, title=f"{course.title} Exam", duration_minutes=30, is_published=False)
        db.session.add(exam)
        db.session.commit()

    if request.method == 'POST':
        action = request.form.get('action') or 'save_exam'

        if action == 'save_exam':
            title = (request.form.get('title') or '').strip()
            instructions = request.form.get('instructions')
            duration_minutes = request.form.get('duration_minutes', type=int) or 30
            max_attempts = request.form.get('max_attempts', type=int) or 1
            require_camera = request.form.get('require_camera') == 'on'
            require_fullscreen = request.form.get('require_fullscreen') == 'on'
            is_published = request.form.get('is_published') == 'on'

            if not title:
                flash('Exam title is required.', 'error')
                return redirect(url_for('instructor.edit_exam', course_id=course.id))

            # Only allow publish if at least one question exists.
            if is_published and (not exam.questions or len(exam.questions) == 0):
                flash('Add at least one question before publishing.', 'error')
                is_published = False

            exam.title = title
            exam.instructions = instructions
            exam.duration_minutes = max(5, min(300, duration_minutes))
            exam.max_attempts = max(1, min(20, max_attempts))
            exam.require_camera = require_camera
            exam.require_fullscreen = require_fullscreen
            exam.is_published = is_published
            db.session.commit()
            flash('Exam settings saved.', 'success')
            return redirect(url_for('instructor.edit_exam', course_id=course.id))

        if action == 'add_question':
            prompt = (request.form.get('prompt') or '').strip()
            points = request.form.get('points', type=int) or 1
            option_a = (request.form.get('option_a') or '').strip()
            option_b = (request.form.get('option_b') or '').strip()
            option_c = (request.form.get('option_c') or '').strip()
            option_d = (request.form.get('option_d') or '').strip()
            correct = request.form.get('correct_option') or 'A'

            if not prompt or not option_a or not option_b:
                flash('Question prompt and at least options A and B are required.', 'error')
                return redirect(url_for('instructor.edit_exam', course_id=course.id))

            next_order = (db.session.query(db.func.max(ExamQuestion.order)).filter_by(exam_id=exam.id).scalar() or 0) + 1
            question = ExamQuestion(exam_id=exam.id, prompt=prompt, points=max(1, points), order=next_order)
            db.session.add(question)
            db.session.flush()

            options = [
                ('A', option_a),
                ('B', option_b),
                ('C', option_c),
                ('D', option_d),
            ]
            for key, text in options:
                if not text:
                    continue
                db.session.add(ExamOption(question_id=question.id, text=text, is_correct=(key == correct)))
            db.session.commit()
            flash('Question added.', 'success')
            return redirect(url_for('instructor.edit_exam', course_id=course.id))

        if action == 'delete_question':
            question_id = request.form.get('question_id', type=int)
            question = ExamQuestion.query.filter_by(id=question_id, exam_id=exam.id).first()
            if not question:
                flash('Question not found.', 'error')
                return redirect(url_for('instructor.edit_exam', course_id=course.id))
            db.session.delete(question)
            db.session.commit()
            flash('Question deleted.', 'success')
            return redirect(url_for('instructor.edit_exam', course_id=course.id))

        flash('Unsupported action.', 'error')
        return redirect(url_for('instructor.edit_exam', course_id=course.id))

    exam = Exam.query.filter_by(id=exam.id).first()
    questions = ExamQuestion.query.filter_by(exam_id=exam.id).order_by(ExamQuestion.order.asc()).all()
    return render_template('instructor_exam_edit.html', user=user, course=course, exam=exam, questions=questions)


@instructor_bp.route('/instructor/proctoring')
def proctoring_review():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    # Aggregate counts without double-join multiplication.
    snap_counts = (
        db.session.query(ProctorSnapshot.attempt_id, db.func.count(ProctorSnapshot.id).label('snap_count'))
        .group_by(ProctorSnapshot.attempt_id)
        .subquery()
    )
    event_counts = (
        db.session.query(ProctorEvent.attempt_id, db.func.count(ProctorEvent.id).label('event_count'))
        .group_by(ProctorEvent.attempt_id)
        .subquery()
    )

    rows = (
        db.session.query(
            ExamAttempt,
            Course.title.label('course_title'),
            Exam.title.label('exam_title'),
            User.fullname.label('student_name'),
            db.func.coalesce(snap_counts.c.snap_count, 0).label('snap_count'),
            db.func.coalesce(event_counts.c.event_count, 0).label('event_count'),
        )
        .join(Exam, ExamAttempt.exam_id == Exam.id)
        .join(Course, Exam.course_id == Course.id)
        .join(User, ExamAttempt.student_id == User.id)
        .outerjoin(snap_counts, snap_counts.c.attempt_id == ExamAttempt.id)
        .outerjoin(event_counts, event_counts.c.attempt_id == ExamAttempt.id)
        .filter(Course.instructor_id == instructor.id)
        .order_by(ExamAttempt.started_at.desc())
        .limit(200)
        .all()
    )
    return render_template('instructor_proctoring_review.html', user=user, rows=rows)


@instructor_bp.route('/instructor/proctoring/<int:attempt_id>', methods=['GET', 'POST'])
def proctoring_attempt_detail(attempt_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    attempt = (
        db.session.query(ExamAttempt)
        .join(Exam, ExamAttempt.exam_id == Exam.id)
        .join(Course, Exam.course_id == Course.id)
        .filter(ExamAttempt.id == attempt_id, Course.instructor_id == instructor.id)
        .first()
    )
    if not attempt:
        flash('Attempt not found.', 'error')
        return redirect(url_for('instructor.proctoring_review'))

    if request.method == 'POST':
        action = request.form.get('action') or ''
        if action == 'disqualify':
            reason = (request.form.get('reason') or '').strip()
            if not reason:
                flash('Disqualification reason is required.', 'error')
            else:
                attempt.status = 'disqualified'
                attempt.disqualified_reason = reason
                db.session.commit()
                flash('Attempt disqualified.', 'success')
        elif action == 'mark_clean':
            # Keep status as submitted/in_progress but reset risk and reason
            attempt.risk_score = 0.0
            attempt.disqualified_reason = None
            db.session.commit()
            flash('Marked clean.', 'success')
        return redirect(url_for('instructor.proctoring_attempt_detail', attempt_id=attempt.id))

    events = ProctorEvent.query.filter_by(attempt_id=attempt.id).order_by(ProctorEvent.created_at.desc()).limit(300).all()
    snaps = ProctorSnapshot.query.filter_by(attempt_id=attempt.id).order_by(ProctorSnapshot.created_at.desc()).limit(60).all()
    return render_template('instructor_proctoring_attempt.html', user=user, attempt=attempt, events=events, snaps=snaps)


@instructor_bp.route('/instructor/proctoring/snapshot/<int:snap_id>')
def proctoring_snapshot(snap_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    snap = ProctorSnapshot.query.get_or_404(snap_id)
    attempt = ExamAttempt.query.get(snap.attempt_id)
    if not attempt:
        flash('Attempt not found.', 'error')
        return redirect(url_for('instructor.proctoring_review'))

    # Ensure this attempt belongs to this instructor.
    owned = (
        db.session.query(ExamAttempt.id)
        .join(Exam, ExamAttempt.exam_id == Exam.id)
        .join(Course, Exam.course_id == Course.id)
        .filter(ExamAttempt.id == attempt.id, Course.instructor_id == instructor.id)
        .first()
    )
    if not owned:
        flash('Unauthorized action.', 'error')
        return redirect(url_for('instructor.proctoring_review'))

    upload_root = os.path.join(current_app.root_path, '..', current_app.config.get('UPLOAD_FOLDER', 'uploads'))
    return send_from_directory(upload_root, snap.file_path, as_attachment=False)


@instructor_bp.route('/instructor_submissions')
def instructor_submissions():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    selected_course_id = request.args.get('course_id', type=int)
    submissions_query = db.session.query(
        Submission,
        User.fullname,
        Assignment.title,
        Course.title.label('course_title')
    ).select_from(Submission).join(
        Assignment, Submission.assignment_id == Assignment.id
    ).join(
        Course, Assignment.course_id == Course.id
    ).join(
        User, Submission.student_id == User.id
    ).filter(
        Course.instructor_id == instructor.id
    )
    if selected_course_id:
        submissions_query = submissions_query.filter(Course.id == selected_course_id)
    submissions = submissions_query.order_by(Submission.submission_date.desc()).all()
    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    return render_template('instructor_submissions.html', user=user, submissions=submissions, courses=courses, selected_course_id=selected_course_id)


@instructor_bp.route('/instructor_gradebook')
def instructor_gradebook():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    selected_course_id = request.args.get('course_id', type=int)
    submissions_query = db.session.query(
        Submission,
        User.fullname,
        Assignment.title,
        Course.title.label('course_title')
    ).select_from(Submission).join(
        Assignment, Submission.assignment_id == Assignment.id
    ).join(
        Course, Assignment.course_id == Course.id
    ).join(
        User, Submission.student_id == User.id
    ).filter(
        Course.instructor_id == instructor.id
    )
    if selected_course_id:
        submissions_query = submissions_query.filter(Course.id == selected_course_id)
    submissions = submissions_query.order_by(Submission.submission_date.desc()).all()
    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    return render_template('instructor_gradebook.html', user=user, submissions=submissions, courses=courses, selected_course_id=selected_course_id)


@instructor_bp.route('/instructor/download_submission/<int:submission_id>')
def download_submission(submission_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    submission = Submission.query.get_or_404(submission_id)
    assignment = Assignment.query.get(submission.assignment_id)
    course = Course.query.get(assignment.course_id) if assignment else None
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized submission access.', 'error')
        return redirect(url_for('instructor.instructor_submissions'))
    return send_from_directory(current_app.config['UPLOAD_FOLDER'], os.path.basename(submission.file_path), as_attachment=True)


@instructor_bp.route('/grade_submission/<int:submission_id>', methods=['POST'])
def grade_submission(submission_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    submission = Submission.query.get_or_404(submission_id)
    assignment = Assignment.query.get(submission.assignment_id)
    course = Course.query.get(assignment.course_id) if assignment else None
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized grading access.', 'error')
        return redirect(url_for('instructor.instructor_submissions'))

    raw_grade = (request.form.get('grade') or '').strip()
    if raw_grade == '':
        submission.grade = None
    else:
        try:
            grade_value = float(raw_grade)
        except ValueError:
            flash('Invalid grade value.', 'error')
            return redirect(url_for('instructor.instructor_submissions'))
        if grade_value < 0 or grade_value > 100:
            flash('Grade must be between 0 and 100.', 'error')
            return redirect(url_for('instructor.instructor_submissions'))
        submission.grade = grade_value
    db.session.commit()
    flash('Grade saved successfully', 'success')
    return redirect(url_for('instructor.instructor_submissions'))


@instructor_bp.route('/analytics_instructor')
def analytics_instructor():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    selected_course_id = request.args.get('course_id', type=int)
    if selected_course_id:
        course_filter = (Course.id == selected_course_id) & (Course.instructor_id == instructor.id)
    else:
        course_filter = (Course.instructor_id == instructor.id)
    submissions = db.session.query(Submission).select_from(Submission).join(Assignment, Submission.assignment_id == Assignment.id).join(Course, Assignment.course_id == Course.id).filter(course_filter).all()
    graded = []
    for s in submissions:
        if s.grade is None:
            continue
        try:
            graded.append(float(s.grade))
        except (TypeError, ValueError):
            continue
    average_score = round(sum(graded) / len(graded), 2) if graded else 0
    completion_rate = round((len(graded) / len(submissions)) * 100, 2) if submissions else 0
    at_risk_students = len([g for g in graded if g < 40])
    grade_counts = {'A': 0, 'B': 0, 'C': 0, 'D': 0, 'F': 0}
    for grade in graded:
        if grade >= 90:
            grade_counts['A'] += 1
        elif grade >= 75:
            grade_counts['B'] += 1
        elif grade >= 60:
            grade_counts['C'] += 1
        elif grade >= 40:
            grade_counts['D'] += 1
        else:
            grade_counts['F'] += 1
    return render_template(
        'analytics_instructor.html',
        user=user,
        courses=courses,
        selected_course_id=selected_course_id,
        average_score=average_score,
        completion_rate=completion_rate,
        at_risk_students=at_risk_students,
        grade_counts=grade_counts
    )

@instructor_bp.route('/instructor/profile', methods=['GET', 'POST'])
def profile():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    if request.method == 'POST':
        user.fullname = request.form.get('fullname')
        user.email = request.form.get('email')
        instructor.department = request.form.get('department')

        current_password = request.form.get('current-password')
        new_password = request.form.get('new-password')
        confirm_new_password = request.form.get('confirm-new-password')
        if new_password:
            if not current_password or not check_password_hash(user.password_hash, current_password):
                flash('Current password is incorrect.', 'error')
                return render_template('profile.html', user=user, instructor=instructor)
            if new_password != confirm_new_password:
                flash('New password and confirm password do not match.', 'error')
                return render_template('profile.html', user=user, instructor=instructor)
            user.password_hash = generate_password_hash(new_password)

        db.session.commit()
        flash('Profile updated successfully', 'success')
    return render_template('profile.html', user=user, instructor=instructor)

@instructor_bp.route('/instructor/edit_course/<int:course_id>', methods=['GET', 'POST'])
def edit_course(course_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        return redirect(url_for('instructor.manage_courses_instructor'))
    if request.method == 'POST':
        title = (request.form.get('title') or '').strip()
        if not title:
            return render_template('edit_course.html', user=user, course=course, error='Course title is required')
        course.title = title
        course.description = request.form.get('description')
        thumbnail = request.files.get('thumbnail')
        if thumbnail and thumbnail.filename:
            old_path = course.thumbnail
            new_path = _save_thumbnail(thumbnail)
            if new_path:
                course.thumbnail = new_path
                db.session.commit()

                # Best-effort cleanup: only delete if this old file isn't referenced by any other course.
                try:
                    if old_path and old_path.startswith("thumbnails/"):
                        if Course.query.filter_by(thumbnail=old_path).count() == 0:
                            old_abs = os.path.join(current_app.static_folder, *old_path.split("/"))
                            if os.path.exists(old_abs):
                                os.remove(old_abs)
                except Exception:
                    pass

                flash('Course updated successfully', 'success')
                return redirect(url_for('instructor.manage_courses_instructor'))
        db.session.commit()
        flash('Course updated successfully', 'success')
        return redirect(url_for('instructor.manage_courses_instructor'))
    return render_template('edit_course.html', user=user, course=course)

@instructor_bp.route('/instructor/delete_course/<int:course_id>', methods=['POST'])
def delete_course(course_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    course = Course.query.get_or_404(course_id)
    if course.instructor_id != instructor.id:
        return redirect(url_for('instructor.manage_courses_instructor'))
    assignment_ids = [a.id for a in Assignment.query.filter_by(course_id=course_id).all()]
    if assignment_ids:
        Submission.query.filter(Submission.assignment_id.in_(assignment_ids)).delete(synchronize_session=False)
    Enrollment.query.filter_by(course_id=course_id).delete()
    Video.query.filter_by(course_id=course_id).delete()
    Assignment.query.filter_by(course_id=course_id).delete()
    db.session.delete(course)
    db.session.commit()
    flash('Course deleted successfully', 'success')
    return redirect(url_for('instructor.manage_courses_instructor'))

@instructor_bp.route('/create_assignment', methods=['GET', 'POST'])
def create_assignment():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.id.desc()).all()
    if request.method == 'POST':
        title = (request.form.get('title') or '').strip()
        description = request.form.get('description')
        due_date = _parse_due_date(request.form.get('due_date'))
        course_id = request.form.get('course_id', type=int)
        if not title or not due_date or not course_id:
            flash('Title, due date, and course are required.', 'error')
            return render_template('create_assignment.html', user=user, courses=courses)
        course = Course.query.get(course_id)
        if not course or course.instructor_id != instructor.id:
            flash('Invalid course selected.', 'error')
            return render_template('create_assignment.html', user=user, courses=courses)
        assignment = Assignment(
            title=title,
            description=description,
            due_date=due_date,
            course_id=course_id
        )
        db.session.add(assignment)
        db.session.commit()
        flash('Assignment created successfully', 'success')
        return redirect(url_for('instructor.instructor_assignments'))
    return render_template('create_assignment.html', user=user, courses=courses)


@instructor_bp.route('/edit_assignment/<int:assignment_id>', methods=['GET', 'POST'])
def edit_assignment(assignment_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    assignment = Assignment.query.get_or_404(assignment_id)
    course = Course.query.get(assignment.course_id)
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized assignment access.', 'error')
        return redirect(url_for('instructor.instructor_assignments'))
    if request.method == 'POST':
        due_date = _parse_due_date(request.form.get('due_date'))
        if not due_date:
            flash('Invalid due date format.', 'error')
            return render_template('edit_assignment.html', user=user, assignment=assignment)
        assignment.title = (request.form.get('title') or '').strip()
        assignment.description = request.form.get('description')
        assignment.due_date = due_date
        db.session.commit()
        flash('Assignment updated successfully', 'success')
        return redirect(url_for('instructor.instructor_assignments'))
    return render_template('edit_assignment.html', user=user, assignment=assignment)


@instructor_bp.route('/delete_assignment/<int:assignment_id>', methods=['POST'])
def delete_assignment(assignment_id):
    _, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response
    assignment = Assignment.query.get_or_404(assignment_id)
    course = Course.query.get(assignment.course_id)
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized assignment access.', 'error')
        return redirect(url_for('instructor.instructor_assignments'))
    Submission.query.filter_by(assignment_id=assignment_id).delete()
    db.session.delete(assignment)
    db.session.commit()
    flash('Assignment deleted successfully', 'success')
    return redirect(url_for('instructor.instructor_assignments'))


@instructor_bp.route('/instructor_discussions', methods=['GET', 'POST'])
def discussions():
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    _ensure_discussion_tables()

    courses = Course.query.filter_by(instructor_id=instructor.id).order_by(Course.title.asc()).all()
    course_ids = [c.id for c in courses if c and c.id]

    if request.method == 'POST':
        course_id = request.form.get('course_id', type=int)
        title = (request.form.get('title') or '').strip()
        content = (request.form.get('content') or '').strip()

        if not course_id or not title or not content:
            flash('Course, title, and message are required.', 'error')
            return redirect(url_for('instructor.discussions'))

        course = Course.query.get(course_id)
        if not course or course.instructor_id != instructor.id:
            flash('Unauthorized course selection.', 'error')
            return redirect(url_for('instructor.discussions'))

        try:
            thread = DiscussionThread(course_id=course_id, title=title, created_by_user_id=user.id)
            db.session.add(thread)
            db.session.flush()
            db.session.add(DiscussionPost(thread_id=thread.id, user_id=user.id, content=content))
            db.session.commit()
            flash('Discussion created.', 'success')
            return redirect(url_for('instructor.discussion_thread', thread_id=thread.id))
        except Exception:
            db.session.rollback()
            flash('Could not create discussion.', 'error')
            return redirect(url_for('instructor.discussions'))

    threads = []
    try:
        if course_ids:
            threads = (
                DiscussionThread.query.filter(DiscussionThread.course_id.in_(course_ids))
                .order_by(DiscussionThread.updated_at.desc())
                .limit(80)
                .all()
            )
    except Exception:
        threads = []

    return render_template(
        'discussions_instructor.html',
        user=user,
        instructor=instructor,
        courses=courses,
        threads=threads,
        active_page='discussions',
    )


@instructor_bp.route('/instructor_discussions/<int:thread_id>', methods=['GET', 'POST'])
def discussion_thread(thread_id):
    user, instructor, redirect_response = _require_instructor()
    if redirect_response:
        return redirect_response

    _ensure_discussion_tables()

    thread = DiscussionThread.query.get_or_404(thread_id)
    course = Course.query.get(thread.course_id)
    if not course or course.instructor_id != instructor.id:
        flash('Unauthorized discussion access.', 'error')
        return redirect(url_for('instructor.discussions'))

    if request.method == 'POST':
        action = (request.form.get('action') or '').strip().lower()

        if action in ('lock', 'unlock'):
            try:
                thread.is_locked = action == 'lock'
                thread.updated_at = datetime.utcnow()
                db.session.commit()
                flash('Discussion updated.', 'success')
            except Exception:
                db.session.rollback()
                flash('Could not update discussion.', 'error')
            return redirect(url_for('instructor.discussion_thread', thread_id=thread.id))

        content = (request.form.get('content') or '').strip()
        if not content:
            flash('Message cannot be empty.', 'error')
            return redirect(url_for('instructor.discussion_thread', thread_id=thread.id))
        if thread.is_locked:
            flash('This discussion is locked.', 'error')
            return redirect(url_for('instructor.discussion_thread', thread_id=thread.id))

        try:
            db.session.add(DiscussionPost(thread_id=thread.id, user_id=user.id, content=content))
            thread.updated_at = datetime.utcnow()
            db.session.commit()
            return redirect(url_for('instructor.discussion_thread', thread_id=thread.id))
        except Exception:
            db.session.rollback()
            flash('Could not post reply.', 'error')
            return redirect(url_for('instructor.discussion_thread', thread_id=thread.id))

    posts = DiscussionPost.query.filter_by(thread_id=thread.id).order_by(DiscussionPost.created_at.asc()).all()

    return render_template(
        'discussion_thread_instructor.html',
        user=user,
        instructor=instructor,
        thread=thread,
        course=course,
        posts=posts,
        active_page='discussions',
    )
