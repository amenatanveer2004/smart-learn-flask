import re
import os
import base64
import json
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from flask import Blueprint,render_template,request,redirect,url_for,session,jsonify,current_app,flash,send_from_directory
from werkzeug.utils import secure_filename
from werkzeug.security import check_password_hash,generate_password_hash
from sqlalchemy import and_
from sqlalchemy import inspect
from sqlalchemy.orm import joinedload
from sqlalchemy.exc import OperationalError, ProgrammingError
from app.extensions import db
from models import (
    User,Course,Assignment,Enrollment,Submission,Video,UserVideoProgress,Instructor,
    Exam,ExamQuestion,ExamOption,ExamAttempt,ExamAnswer,ProctorEvent,ProctorSnapshot,
    WeeklyQuiz, WeeklyQuizQuestion, WeeklyQuizOption, WeeklyQuizAttempt, WeeklyQuizAnswer,
    UserInterestDomain, ActivityEvent, DiscussionThread, DiscussionPost
)
from chatbot import chatbot
from app.services.jarvis_agent import agent_answer
from app.services.recommendation import (
    apply_course_feedback,
    get_user_course_feedback_map,
    recommend_feed_for_user,
    recommend_courses_for_user,
    track_user_interaction,
    set_user_interest_domains,
)

student_bp=Blueprint('student',__name__)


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

def _format_seconds_short(total_seconds):
    try:
        total_seconds = int(total_seconds or 0)
    except Exception:
        total_seconds = 0
    total_seconds = max(0, total_seconds)

    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60

    if hours > 0 and minutes > 0:
        return f"{hours}h {minutes}m"
    if hours > 0:
        return f"{hours}h"
    return f"{minutes}m"

def _dt_to_epoch_ms(value):
    if not value:
        return None
    if getattr(value, "tzinfo", None) is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)

def _dt_to_iso_z(value):
    if not value:
        return None
    if getattr(value, "tzinfo", None) is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat().replace("+00:00", "Z")

def convert_to_embed_url(url):
    if 'youtube.com/watch?v=' in url:
        video_id=re.search(r'v=([^&]+)',url).group(1)
        return f'https://www.youtube.com/embed/{video_id}'
    elif 'youtu.be/' in url:
        video_id=re.search(r'youtu\.be/([^?]+)',url).group(1)
        return f'https://www.youtube.com/embed/{video_id}'
    return url


def _effective_final_attempt_count(exam, student_id):
    """
    Returns the number of finalized attempts that count toward the attempt limit,
    mirroring the enforcement logic used by `/api/exams/<id>/attempt/start`.
    """
    if not exam or not student_id:
        return 0

    count = ExamAttempt.query.filter(
        ExamAttempt.exam_id == exam.id,
        ExamAttempt.student_id == student_id,
        ExamAttempt.status.in_(['submitted', 'disqualified'])
    ).count()

    # Mirror the "fast-submit with zero answers" discount so the UI matches enforcement.
    try:
        if exam.max_attempts and count >= exam.max_attempts:
            last_final = ExamAttempt.query.filter(
                ExamAttempt.exam_id == exam.id,
                ExamAttempt.student_id == student_id,
                ExamAttempt.status.in_(['submitted', 'disqualified'])
            ).order_by(ExamAttempt.started_at.desc()).first()
            if last_final and last_final.started_at and last_final.submitted_at:
                elapsed = (last_final.submitted_at - last_final.started_at).total_seconds()
                if elapsed is not None and elapsed < 8:
                    answered = ExamAnswer.query.filter_by(attempt_id=last_final.id).count()
                    if answered == 0:
                        count = max(0, count - 1)
    except Exception:
        pass

    return int(count or 0)

@student_bp.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user=User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role!='student':
        if user.role=='instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))
    enrollments=Enrollment.query.filter_by(student_id=user.id).options(joinedload(Enrollment.course)).all()
    enrolled_count=len(enrollments)
    enrolled_course_ids=[e.course_id for e in enrollments if getattr(e, "course_id", None) is not None]
    try:
        has_interest_domains = (
            UserInterestDomain.query.filter_by(user_id=user.id, source="explicit").first() is not None
        )
    except (OperationalError, ProgrammingError):
        has_interest_domains = False
    total_submissions=Submission.query.filter_by(student_id=user.id).count()
    graded_submissions=Submission.query.filter_by(student_id=user.id).filter(Submission.grade.isnot(None)).count()
    progress_percentage=int((graded_submissions/total_submissions)*100) if total_submissions>0 else 0
    assignments_due_count = 0
    if enrolled_course_ids:
        assignments_due_count = Assignment.query.filter(
            Assignment.course_id.in_(enrolled_course_ids),
            Assignment.due_date > datetime.utcnow()
        ).count()
    recent_submissions=Submission.query.filter_by(student_id=user.id).options(joinedload(Submission.assignment).joinedload(Assignment.course)).order_by(Submission.submission_date.desc()).limit(5).all()
    recommended_reason_map = {}
    exploration_reason_map = {}
    try:
        feedback_map = get_user_course_feedback_map(user.id)
        disliked_ids = {cid for cid, v in (feedback_map or {}).items() if v == "dislike"}
        feed = recommend_feed_for_user(user.id, limit=6, exploration_ratio=0.15, exclude_course_ids=disliked_ids)
        recs = feed.get("recommended") or []
        exps = feed.get("exploration") or []
        recommended_courses = [r["course"] for r in recs]
        exploration_courses = [r["course"] for r in exps]
        recommended_reason_map = {r["course"].id: (r.get("reasons") or []) for r in recs}
        exploration_reason_map = {r["course"].id: (r.get("reasons") or []) for r in exps}
    except (OperationalError, ProgrammingError, Exception):
        recommended_courses = Course.query.filter(~Course.id.in_(enrolled_course_ids)).limit(5).all()
        exploration_courses = []
    recent_progress_data = {}
    if enrolled_course_ids:
        totals = dict(
            db.session.query(Video.course_id, db.func.count(Video.id))
            .filter(Video.course_id.in_(enrolled_course_ids))
            .group_by(Video.course_id)
            .all()
        )
        watched = dict(
            db.session.query(Video.course_id, db.func.count(UserVideoProgress.id))
            .join(Video, Video.id == UserVideoProgress.video_id)
            .filter(
                UserVideoProgress.user_id == user.id,
                UserVideoProgress.watched == True,
                Video.course_id.in_(enrolled_course_ids),
            )
            .group_by(Video.course_id)
            .all()
        )
        for e in enrollments:
            course = getattr(e, "course", None)
            if not course or not getattr(course, "id", None):
                continue
            total_videos = int(totals.get(course.id) or 0)
            watched_videos = int(watched.get(course.id) or 0)
            percent = int((watched_videos / total_videos) * 100) if total_videos > 0 else 0
            recent_progress_data[course.id] = {"progress": percent}
    return render_template(
        'dashboard.html',
        user=user,
        enrolled_count=enrolled_count,
        enrolled_courses=enrollments,
        assignments_due_count=assignments_due_count,
        recent_submissions=recent_submissions,
        recommended_courses=recommended_courses,
        recommended_reason_map=recommended_reason_map,
        exploration_courses=exploration_courses,
        exploration_reason_map=exploration_reason_map,
        has_interest_domains=has_interest_domains,
        recent_progress_data=recent_progress_data
    )
@student_bp.route('/courses')
def courses():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user=User.query.get(session['user_id'])
    enrollments=Enrollment.query.filter_by(student_id=user.id).all()
    enrolled_ids=[e.course_id for e in enrollments]

    progress_data={}
    enrolled_courses=[]
    if enrolled_ids:
        enrolled_courses = Course.query.filter(Course.id.in_(set(enrolled_ids))).order_by(Course.id.desc()).all()
        course_ids = [c.id for c in enrolled_courses if c and getattr(c, "id", None) is not None]

        totals = {}
        watched = {}
        if course_ids:
            totals = dict(
                db.session.query(Video.course_id, db.func.count(Video.id))
                .filter(Video.course_id.in_(course_ids))
                .group_by(Video.course_id)
                .all()
            )
            watched = dict(
                db.session.query(Video.course_id, db.func.count(UserVideoProgress.id))
                .join(Video, Video.id == UserVideoProgress.video_id)
                .filter(
                    UserVideoProgress.user_id == user.id,
                    UserVideoProgress.watched == True,
                    Video.course_id.in_(course_ids),
                )
                .group_by(Video.course_id)
                .all()
            )

        for course in enrolled_courses:
            total = int(totals.get(course.id) or 0)
            watched_n = int(watched.get(course.id) or 0)
            percent = int((watched_n / total) * 100) if total > 0 else 0
            progress_data[course.id]={"total_videos":total,"watched_videos":watched_n,"progress":percent}

    # Personalized available courses (recommendation-driven), with safe fallbacks.
    feedback_map = {}
    recommended_reason_map = {}
    exploration_reason_map = {}
    recommended_available_courses = []
    exploration_available_courses = []
    other_available_courses = []
    try:
        feedback_map = get_user_course_feedback_map(user.id)
        disliked_ids = {cid for cid, v in (feedback_map or {}).items() if v == "dislike"}
        feed = recommend_feed_for_user(user.id, limit=12, exploration_ratio=0.15, exclude_course_ids=disliked_ids)
        recs = feed.get("recommended") or []
        exps = feed.get("exploration") or []
        recommended_available_courses = [r["course"] for r in recs]
        exploration_available_courses = [r["course"] for r in exps]
        recommended_reason_map = {r["course"].id: (r.get("reasons") or []) for r in recs}
        exploration_reason_map = {r["course"].id: (r.get("reasons") or []) for r in exps}

        recommended_ids = {c.id for c in (recommended_available_courses or []) if c and c.id}
        exploration_ids = {c.id for c in (exploration_available_courses or []) if c and c.id}
        combined_ids = set(recommended_ids) | set(exploration_ids)
        q = Course.query.options(joinedload(Course.domains))
        if enrolled_ids:
            q = q.filter(~Course.id.in_(set(enrolled_ids)))
        if combined_ids:
            q = q.filter(~Course.id.in_(combined_ids))
        other_available_courses = q.order_by(Course.id.desc()).all()
    except (OperationalError, ProgrammingError, Exception):
        # Database not migrated yet: keep the original behavior.
        all_courses = Course.query.all()
        for course in all_courses:
            total=Video.query.filter_by(course_id=course.id).count()
            watched=UserVideoProgress.query.filter_by(user_id=user.id).join(Video).filter(Video.course_id==course.id,UserVideoProgress.watched==True).count()
            percent=int((watched/total)*100) if total>0 else 0
            progress_data[course.id]={"total_videos":total,"watched_videos":watched,"progress":percent}
        return render_template('courses.html',user=user,courses=all_courses,enrolled_course_ids=enrolled_ids,progress_data=progress_data)

    return render_template(
        'courses.html',
        user=user,
        enrolled_courses=enrolled_courses,
        enrolled_course_ids=enrolled_ids,
        progress_data=progress_data,
        recommended_available_courses=recommended_available_courses,
        recommended_reason_map=recommended_reason_map,
        exploration_available_courses=exploration_available_courses,
        exploration_reason_map=exploration_reason_map,
        other_available_courses=other_available_courses,
        feedback_map=feedback_map,
    )

@student_bp.route('/enroll/<int:course_id>',methods=['POST'])
def enroll_course(course_id):
    user=User.query.get(session['user_id'])
    exists=Enrollment.query.filter_by(student_id=user.id,course_id=course_id).first()
    if not exists:
        db.session.add(Enrollment(student_id=user.id,course_id=course_id))
        db.session.commit()
        try:
            db.session.add(ActivityEvent(user_id=user.id, event_type="enroll", entity_type="course", entity_id=course_id))
            track_user_interaction(user.id, course_id, event_type="enroll")
            db.session.commit()
        except Exception:
            db.session.rollback()
    return redirect(url_for('student.courses'))

@student_bp.route('/course/<int:course_id>')
def course_playlist(course_id):
    user=User.query.get(session['user_id'])
    course=Course.query.get_or_404(course_id)
    enrollment=Enrollment.query.filter_by(student_id=user.id,course_id=course_id).first()
    if not enrollment:
        return redirect(url_for('student.courses'))
    try:
        db.session.add(ActivityEvent(user_id=user.id, event_type="view_course", entity_type="course", entity_id=course_id))
        track_user_interaction(user.id, course_id, event_type="view")
        db.session.commit()
    except Exception:
        db.session.rollback()
    videos=Video.query.filter_by(course_id=course_id).order_by(Video.order).all()
    for v in videos:
        v.url=convert_to_embed_url(v.url)
    watched=UserVideoProgress.query.filter_by(user_id=user.id).all()
    watched_ids=[p.video_id for p in watched if p.watched]
    return render_template('course_playlist.html',course=course,videos=videos,watched_video_ids=watched_ids,user=user)


@student_bp.route('/recommendations/feedback', methods=['POST'])
def recommendation_feedback():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    course_id = request.form.get('course_id', type=int)
    action = (request.form.get('action') or '').strip().lower()  # like | dislike
    if not course_id or action not in ["like", "dislike"]:
        flash('Invalid feedback.', 'error')
        return redirect(url_for('student.dashboard'))

    next_url = (request.form.get('next') or '').strip()
    if next_url and (not next_url.startswith('/') or next_url.startswith('//')):
        next_url = ''

    try:
        touched_domains = apply_course_feedback(user.id, course_id, action=action)
        db.session.add(ActivityEvent(
            user_id=user.id,
            event_type="recommend_like" if action == "like" else "recommend_dislike",
            entity_type="course",
            entity_id=course_id,
            meta_json=json.dumps({"domains": touched_domains}),
        ))
        db.session.commit()
        flash('Thanks! Recommendations updated.', 'success')
    except (OperationalError, ProgrammingError):
        flash('Feedback could not be saved (database not migrated yet).', 'error')
    except Exception:
        db.session.rollback()
        flash('Feedback could not be saved.', 'error')

    return redirect(next_url or url_for('student.dashboard'))

@student_bp.route('/course/<int:course_id>/video/<int:video_id>')
def get_video(course_id,video_id):
    video=Video.query.filter_by(id=video_id,course_id=course_id).first()
    if not video:
        return jsonify({'error':'Video not found'}),404
    return jsonify({'title':video.title,'url':video.url})

@student_bp.route('/course/<int:course_id>/video/<int:video_id>/watched',methods=['POST'])
def mark_video_watched(course_id,video_id):
    user=User.query.get(session['user_id'])
    progress=UserVideoProgress.query.filter_by(user_id=user.id,video_id=video_id).first()
    if not progress:
        progress=UserVideoProgress(user_id=user.id,video_id=video_id,watched=True)
        db.session.add(progress)
    else:
        progress.watched=True
        progress.watched_at=db.func.current_timestamp()
    db.session.commit()
    return jsonify({'success':True})

@student_bp.route('/course/<int:course_id>/video/<int:video_id>/progress',methods=['POST'])
def update_video_progress(course_id,video_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({'error': 'Forbidden'}), 403

    enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course_id).first()
    if not enrollment:
        return jsonify({'error': 'Not enrolled'}), 403

    video = Video.query.filter_by(id=video_id, course_id=course_id).first()
    if not video:
        return jsonify({'error': 'Video not found'}), 404

    data = request.get_json(silent=True) or {}
    bucket_size = int(data.get('bucket_size') or 5)
    duration_seconds = int(data.get('duration_seconds') or 0)
    last_position_seconds = int(data.get('last_position_seconds') or 0)
    seen_buckets = data.get('seen_buckets') or []

    if bucket_size < 1 or bucket_size > 30:
        bucket_size = 5
    if duration_seconds < 0:
        duration_seconds = 0
    if last_position_seconds < 0:
        last_position_seconds = 0

    progress = UserVideoProgress.query.filter_by(user_id=user.id, video_id=video_id).first()
    if not progress:
        progress = UserVideoProgress(user_id=user.id, video_id=video_id)
        db.session.add(progress)

    existing = set()
    if progress.buckets_json:
        try:
            existing = set(json.loads(progress.buckets_json) or [])
        except Exception:
            existing = set()

    incoming = set()
    try:
        for b in seen_buckets:
            incoming.add(int(b))
    except Exception:
        incoming = set()

    merged = existing | incoming
    merged = {b for b in merged if b >= 0}

    progress.duration_seconds = max(progress.duration_seconds or 0, duration_seconds)
    progress.last_position_seconds = max(0, min(last_position_seconds, progress.duration_seconds or last_position_seconds))
    progress.buckets_json = json.dumps(sorted(merged))[:20000]

    # Approximate watched seconds from unique buckets.
    watched_seconds = len(merged) * bucket_size
    if progress.duration_seconds:
        watched_seconds = min(watched_seconds, progress.duration_seconds)
    progress.watch_duration = watched_seconds
    progress.last_watched_at = datetime.utcnow()

    percent = 0.0
    if progress.duration_seconds > 0:
        percent = watched_seconds / float(progress.duration_seconds)
    if percent >= 0.90:
        progress.watched = True
        progress.watched_at = datetime.utcnow()

    db.session.commit()
    return jsonify({'success': True, 'watched': bool(progress.watched), 'percent': round(percent * 100, 1)})


@student_bp.route('/course/<int:course_id>/progress', methods=['GET'])
def get_course_video_progress(course_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({'error': 'Forbidden'}), 403
    enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course_id).first()
    if not enrollment:
        return jsonify({'error': 'Not enrolled'}), 403

    videos = Video.query.filter_by(course_id=course_id).all()
    video_ids = [v.id for v in videos]
    progress_rows = UserVideoProgress.query.filter(UserVideoProgress.user_id == user.id, UserVideoProgress.video_id.in_(video_ids)).all()
    progress_by_vid = {p.video_id: p for p in progress_rows}

    out = {}
    for v in videos:
        p = progress_by_vid.get(v.id)
        out[str(v.id)] = {
            "watched": bool(p.watched) if p else False,
            "duration_seconds": int(p.duration_seconds) if p and p.duration_seconds else 0,
            "last_position_seconds": int(p.last_position_seconds) if p and p.last_position_seconds else 0,
        }
    return jsonify(out)

@student_bp.route('/assignments')
def assignments():
    user=User.query.get(session['user_id'])
    enrolled_ids=[e.course_id for e in Enrollment.query.filter_by(student_id=user.id)]
    assignments=Assignment.query.filter(Assignment.course_id.in_(enrolled_ids)).all()
    data=[]
    for a in assignments:
        sub=Submission.query.filter_by(student_id=user.id,assignment_id=a.id).first()
        data.append({"assignment":a,"submitted":sub is not None,"grade":sub.grade if sub else None})
    return render_template('assignments.html',user=user,assignments_data=data)

@student_bp.route('/submit_assignment/<int:assignment_id>',methods=['GET','POST'])
def submit_assignment(assignment_id):
    user=User.query.get(session['user_id'])
    assignment=Assignment.query.get_or_404(assignment_id)
    submission=Submission.query.filter_by(student_id=user.id,assignment_id=assignment_id).first()
    if request.method=='POST':
        file=request.files.get('file')
        if file and file.filename.endswith('.pdf'):
            filename=secure_filename(file.filename)
            path=os.path.join(current_app.config['UPLOAD_FOLDER'],filename)
            file.save(path)
            if submission:
                submission.file_path=path
                submission.submission_date=db.func.current_timestamp()
            else:
                db.session.add(Submission(student_id=user.id,assignment_id=assignment_id,file_path=path))
            db.session.commit()
            flash('Submitted successfully','success')
            return redirect(url_for('student.assignments'))
    return render_template('submit_assignment.html',assignment=assignment,submitted=submission is not None)

@student_bp.route('/download_submission/<int:submission_id>')
def download_submission(submission_id):
    submission=Submission.query.get_or_404(submission_id)
    return send_from_directory(current_app.config['UPLOAD_FOLDER'],os.path.basename(submission.file_path),as_attachment=True)

@student_bp.route('/quiz')
def quiz():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    selected_course_id = request.args.get('course_id', type=int)

    enrollments = Enrollment.query.filter_by(student_id=user.id).options(joinedload(Enrollment.course)).all()
    courses = [e.course for e in enrollments if e.course]
    course_ids = [c.id for c in courses]

    quizzes = []
    if course_ids:
        q = WeeklyQuiz.query.filter(WeeklyQuiz.course_id.in_(course_ids), WeeklyQuiz.is_published == True)
        if selected_course_id:
            q = q.filter(WeeklyQuiz.course_id == selected_course_id)
        quizzes = q.order_by(WeeklyQuiz.week_of.desc()).limit(200).all()

    attempts = {}
    if quizzes:
        quiz_ids = [qz.id for qz in quizzes]
        rows = (
            WeeklyQuizAttempt.query.filter(
                WeeklyQuizAttempt.quiz_id.in_(quiz_ids),
                WeeklyQuizAttempt.student_id == user.id
            )
            .order_by(WeeklyQuizAttempt.submitted_at.desc())
            .all()
        )
        for a in rows:
            # Keep latest attempt per quiz
            if int(a.quiz_id) not in attempts:
                attempts[int(a.quiz_id)] = a

    return render_template(
        'quiz.html',
        user=user,
        courses=courses,
        selected_course_id=selected_course_id,
        quizzes=quizzes,
        attempts_by_quiz_id=attempts,
        active_page='quiz'
    )


@student_bp.route('/quiz/take/<int:quiz_id>', methods=['GET', 'POST'])
def take_weekly_quiz(quiz_id):
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    quiz = WeeklyQuiz.query.get_or_404(quiz_id)
    if not quiz.is_published:
        flash('This quiz is not published yet.', 'error')
        return redirect(url_for('student.quiz'))

    enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=quiz.course_id).first()
    if not enrollment:
        flash('You are not enrolled in this course.', 'error')
        return redirect(url_for('student.courses'))

    questions = WeeklyQuizQuestion.query.filter_by(quiz_id=quiz.id).order_by(WeeklyQuizQuestion.order.asc()).all()
    options_by_qid = {}
    if questions:
        qids = [q.id for q in questions]
        options = WeeklyQuizOption.query.filter(WeeklyQuizOption.question_id.in_(qids)).order_by(WeeklyQuizOption.id.asc()).all()
        for opt in options:
            options_by_qid.setdefault(opt.question_id, []).append(opt)

    latest_attempt = (
        WeeklyQuizAttempt.query.filter_by(quiz_id=quiz.id, student_id=user.id)
        .order_by(WeeklyQuizAttempt.submitted_at.desc())
        .first()
    )

    if request.method == 'POST':
        if not questions:
            flash('Quiz has no questions.', 'error')
            return redirect(url_for('student.quiz'))

        attempt = WeeklyQuizAttempt(
            quiz_id=quiz.id,
            student_id=user.id,
            status='submitted',
            started_at=datetime.utcnow(),
            submitted_at=datetime.utcnow(),
        )
        db.session.add(attempt)
        db.session.flush()

        total_points = 0
        score = 0
        for q in questions:
            total_points += int(q.points or 1)
            selected = request.form.get(f"q{q.id}", type=int)
            if not selected:
                continue
            db.session.add(WeeklyQuizAnswer(attempt_id=attempt.id, question_id=q.id, option_id=int(selected)))

            correct = None
            for opt in options_by_qid.get(q.id, []):
                if opt.is_correct:
                    correct = opt
                    break
            if correct and int(selected) == int(correct.id):
                score += int(q.points or 1)

        attempt.score = int(score)
        attempt.total_points = int(total_points)
        db.session.commit()
        flash('Quiz submitted.', 'success')
        return redirect(url_for('student.take_weekly_quiz', quiz_id=quiz.id))

    # GET view
    show_result = bool(latest_attempt)
    return render_template(
        'quiz_take.html',
        user=user,
        quiz=quiz,
        questions=questions,
        options_by_qid=options_by_qid,
        latest_attempt=latest_attempt,
        show_result=show_result,
        active_page='quiz'
    )

@student_bp.route('/exams')
def exams():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    enrollments = Enrollment.query.filter_by(student_id=user.id).options(joinedload(Enrollment.course)).all()
    exams_data = []
    for enrollment in enrollments:
        course = enrollment.course
        if not course:
            continue
        exam = Exam.query.filter_by(course_id=course.id).first()
        total_videos = Video.query.filter_by(course_id=course.id).count()
        watched_videos = (
            UserVideoProgress.query.filter_by(user_id=user.id)
            .join(Video)
            .filter(Video.course_id == course.id, UserVideoProgress.watched == True)
            .count()
        )
        progress = int((watched_videos / total_videos) * 100) if total_videos > 0 else 0
        unlocked = progress == 100

        in_progress_attempt = None
        attempts_used = 0
        attempts_left = None
        can_start = False

        if exam and exam.is_published:
            in_progress_attempt = ExamAttempt.query.filter_by(
                exam_id=exam.id,
                student_id=user.id,
                status='in_progress'
            ).order_by(ExamAttempt.started_at.desc()).first()
            if in_progress_attempt and in_progress_attempt.expires_at and datetime.utcnow() > in_progress_attempt.expires_at:
                in_progress_attempt = None

            attempts_used = _effective_final_attempt_count(exam, user.id)
            if exam.max_attempts:
                attempts_left = max(0, int(exam.max_attempts) - int(attempts_used))
            else:
                attempts_left = None

            if unlocked:
                can_start = bool(in_progress_attempt) or (attempts_left is None or attempts_left > 0)

        exams_data.append(
            {
                "course": course,
                "progress": progress,
                "unlocked": unlocked,
                "exam": exam,
                "in_progress_attempt": in_progress_attempt,
                "attempts_used": attempts_used,
                "attempts_left": attempts_left,
                "can_start": can_start,
            }
        )

    return render_template('exams.html', user=user, exams_data=exams_data, active_page='exams')


@student_bp.route('/exam/take/<int:exam_id>')
def take_exam(exam_id):
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    exam = Exam.query.get_or_404(exam_id)
    if not exam.is_published:
        flash('This exam is not published yet.', 'error')
        return redirect(url_for('student.exams'))

    enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=exam.course_id).first()
    if not enrollment:
        flash('You must enroll in this course to take the exam.', 'error')
        return redirect(url_for('student.courses'))

    total_videos = Video.query.filter_by(course_id=exam.course_id).count()
    watched_videos = (
        UserVideoProgress.query.filter_by(user_id=user.id)
        .join(Video)
        .filter(Video.course_id == exam.course_id, UserVideoProgress.watched == True)
        .count()
    )
    progress = int((watched_videos / total_videos) * 100) if total_videos > 0 else 0
    if progress < 100:
        flash('Complete the course to unlock this exam.', 'error')
        return redirect(url_for('student.exams'))

    existing_in_progress = ExamAttempt.query.filter_by(exam_id=exam.id, student_id=user.id, status='in_progress').order_by(ExamAttempt.started_at.desc()).first()
    if existing_in_progress and existing_in_progress.expires_at and datetime.utcnow() > existing_in_progress.expires_at:
        existing_in_progress = None

    used = _effective_final_attempt_count(exam, user.id)
    left = None
    if exam.max_attempts:
        left = max(0, int(exam.max_attempts) - int(used))
    if not existing_in_progress and left is not None and left <= 0:
        flash(f'No attempts left for this exam (max {int(exam.max_attempts)}).', 'error')
        return redirect(url_for('student.exams'))

    questions = (
        ExamQuestion.query.filter_by(exam_id=exam.id)
        .order_by(ExamQuestion.order.asc())
        .all()
    )
    options_by_qid = {}
    if questions:
        qids = [q.id for q in questions]
        options = ExamOption.query.filter(ExamOption.question_id.in_(qids)).order_by(ExamOption.id.asc()).all()
        for opt in options:
            options_by_qid.setdefault(opt.question_id, []).append(opt)

    course = Course.query.get(exam.course_id)
    return render_template(
        'exam_take.html',
        user=user,
        course=course,
        exam=exam,
        questions=questions,
        options_by_qid=options_by_qid,
    )


@student_bp.route('/api/exams/<int:exam_id>/attempt/start', methods=['POST'])
def api_start_exam_attempt(exam_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    exam = Exam.query.get_or_404(exam_id)
    if not exam.is_published:
        return jsonify({"error": "Exam not published"}), 400

    # If an attempt is already in progress (and not expired), resume it.
    existing_in_progress = ExamAttempt.query.filter_by(exam_id=exam.id, student_id=user.id, status='in_progress').order_by(ExamAttempt.started_at.desc()).first()
    if existing_in_progress and (not existing_in_progress.expires_at or datetime.utcnow() <= existing_in_progress.expires_at):
        return jsonify({
            "attempt_id": existing_in_progress.id,
            "expires_at": _dt_to_iso_z(existing_in_progress.expires_at),
            "expires_at_ms": _dt_to_epoch_ms(existing_in_progress.expires_at),
            "server_now_ms": _dt_to_epoch_ms(datetime.utcnow()),
            "require_camera": bool(exam.require_camera),
            "require_fullscreen": bool(exam.require_fullscreen),
            "duration_minutes": int(exam.duration_minutes or 30),
            "resumed": True,
        })

    # Attempt limit enforcement (count only finalized attempts).
    attempt_count = ExamAttempt.query.filter(
        ExamAttempt.exam_id == exam.id,
        ExamAttempt.student_id == user.id,
        ExamAttempt.status.in_(['submitted', 'disqualified'])
    ).count()
    if exam.max_attempts and attempt_count >= exam.max_attempts:
        attempt_count = _effective_final_attempt_count(exam, user.id)
        if exam.max_attempts and attempt_count >= exam.max_attempts:
            return jsonify({
                "error": "Max attempts reached",
                "max_attempts": int(exam.max_attempts),
                "attempts_used": int(attempt_count),
                "attempts_left": 0,
            }), 400

    enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=exam.course_id).first()
    if not enrollment:
        return jsonify({"error": "Not enrolled"}), 400

    total_videos = Video.query.filter_by(course_id=exam.course_id).count()
    watched_videos = (
        UserVideoProgress.query.filter_by(user_id=user.id)
        .join(Video)
        .filter(Video.course_id == exam.course_id, UserVideoProgress.watched == True)
        .count()
    )
    progress = int((watched_videos / total_videos) * 100) if total_videos > 0 else 0
    if progress < 100:
        return jsonify({"error": "Course not completed"}), 400

    started_at = datetime.utcnow()
    try:
        expires_at = started_at + timedelta(minutes=int(exam.duration_minutes or 30))
    except Exception:
        expires_at = None

    attempt = ExamAttempt(
        exam_id=exam.id,
        student_id=user.id,
        status='in_progress',
        started_at=started_at,
        expires_at=expires_at,
    )
    db.session.add(attempt)
    db.session.commit()
    return jsonify({
        "attempt_id": attempt.id,
        "expires_at": _dt_to_iso_z(attempt.expires_at),
        "expires_at_ms": _dt_to_epoch_ms(attempt.expires_at),
        "server_now_ms": _dt_to_epoch_ms(datetime.utcnow()),
        "require_camera": bool(exam.require_camera),
        "require_fullscreen": bool(exam.require_fullscreen),
        "duration_minutes": int(exam.duration_minutes or 30),
        "resumed": False,
    })


@student_bp.route('/api/exam_attempts/<int:attempt_id>/answer', methods=['POST'])
def api_save_exam_answer(attempt_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400
    if attempt.expires_at and datetime.utcnow() > attempt.expires_at:
        attempt.status = 'submitted'
        attempt.submitted_at = datetime.utcnow()
        db.session.commit()
        return jsonify({"error": "Time expired"}), 400

    question_id = request.json.get('question_id') if request.is_json else request.form.get('question_id', type=int)
    option_id = request.json.get('option_id') if request.is_json else request.form.get('option_id', type=int)
    try:
        question_id = int(question_id)
        option_id = int(option_id)
    except Exception:
        return jsonify({"error": "Invalid payload"}), 400

    question = ExamQuestion.query.filter_by(id=question_id, exam_id=attempt.exam_id).first()
    if not question:
        return jsonify({"error": "Invalid question"}), 400
    option = ExamOption.query.filter_by(id=option_id, question_id=question.id).first()
    if not option:
        return jsonify({"error": "Invalid option"}), 400

    existing = ExamAnswer.query.filter_by(attempt_id=attempt.id, question_id=question.id).first()
    if existing:
        existing.option_id = option.id
        existing.answered_at = datetime.utcnow()
    else:
        db.session.add(ExamAnswer(attempt_id=attempt.id, question_id=question.id, option_id=option.id))
    db.session.commit()
    return jsonify({"ok": True})


@student_bp.route('/api/exam_attempts/<int:attempt_id>/events', methods=['POST'])
def api_add_proctor_events(attempt_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400

    payload = request.json if request.is_json else None
    if not payload:
        return jsonify({"error": "Invalid payload"}), 400
    items = payload.get('events') or []
    if not isinstance(items, list):
        return jsonify({"error": "Invalid payload"}), 400

    result = _process_proctor_events(attempt, items)
    db.session.commit()
    return jsonify(result)


def _process_proctor_events(attempt, items):
    created = 0
    risk = float(attempt.risk_score or 0.0)

    # Weighted risk scoring:
    # - low: +1
    # - medium: +3
    # - high: +7
    severity_points = {"low": 1.0, "medium": 3.0, "high": 7.0}

    # Backend cooldown (in seconds) to avoid repeated penalties for the same violation.
    cooldown_seconds = 12

    # Thresholds
    review_threshold = 18.0

    # Extreme confirmed cases: can auto-terminate.
    extreme_phone_conf = 0.8
    extreme_phone_duration_ms = 3000
    extreme_phone_area_ratio = 0.02

    closed = False
    closed_reason = None
    review_required = False

    # Build last-seen timestamps by type (efficient: small window).
    last_by_type = {}
    try:
        recent = (
            ProctorEvent.query.filter_by(attempt_id=attempt.id)
            .order_by(ProctorEvent.created_at.desc())
            .limit(200)
            .all()
        )
        for e in recent:
            if not e or not e.event_type or e.event_type in last_by_type:
                continue
            last_by_type[e.event_type] = e.created_at
    except Exception:
        last_by_type = {}

    def _parse_ts(ts):
        try:
            if not ts:
                return None
            # Expect ISO8601, possibly with 'Z'
            s = str(ts).strip()
            if s.endswith('Z'):
                s = s[:-1] + '+00:00'
            return datetime.fromisoformat(s).replace(tzinfo=None)
        except Exception:
            return None

    for ev in (items or [])[:50]:
        if not isinstance(ev, dict):
            continue
        et = (ev.get('type') or '').strip()
        if not et:
            continue

        sev_raw = (ev.get('severity') or 'low')
        sev = str(sev_raw).strip().lower()[:20]
        if sev not in ("low", "medium", "high"):
            # Backward compatibility with older clients
            if sev in ("critical", "severe"):
                sev = "high"
            elif sev in ("info", "warn", "warning"):
                sev = "low"
            else:
                sev = "low"

        score = ev.get('score')
        try:
            score_f = float(score) if score is not None else None
        except Exception:
            score_f = None

        reason = (ev.get('reason') or '')[:120] or None
        extra = ev.get('extra') if isinstance(ev.get('extra'), dict) else {}
        duration_ms = None
        try:
            duration_ms = int(extra.get('duration_ms')) if extra and extra.get('duration_ms') is not None else None
        except Exception:
            duration_ms = None

        # False positive reduction: ignore low-confidence or tiny-phone events (server-side safety net).
        if et in ("device_suspected", "device_detected"):
            if score_f is None or score_f < 0.35:
                continue
            try:
                area_ratio = float(extra.get("area_ratio")) if extra and extra.get("area_ratio") is not None else None
            except Exception:
                area_ratio = None
            if area_ratio is not None and area_ratio < 0.012:
                continue

        # Cooldown: skip scoring for same-type events arriving too soon.
        now_dt = datetime.utcnow()
        last_dt = last_by_type.get(et)
        if last_dt and (now_dt - last_dt).total_seconds() < float(cooldown_seconds):
            # Still log the event for timeline (marked as cooldown-skipped), but don't penalize again.
            ev2 = dict(ev)
            try:
                if isinstance(ev2.get("extra"), dict):
                    ev2["extra"]["cooldown_skipped"] = True
                else:
                    ev2["extra"] = {"cooldown_skipped": True}
            except Exception:
                pass
            ts_dt = _parse_ts(ev.get("ts")) or now_dt
            db.session.add(
                ProctorEvent(
                    attempt_id=attempt.id,
                    event_type=et[:60],
                    severity=sev,
                    score=score_f,
                    reason=reason,
                    payload=json.dumps(ev2)[:5000],
                    created_at=ts_dt,
                )
            )
            created += 1
            continue

        last_by_type[et] = now_dt

        # Score the event.
        risk += float(severity_points.get(sev, 1.0))

        # Mark review-required if risk crosses threshold (do not auto-disqualify on score alone).
        if risk >= review_threshold:
            review_required = True
            if not (attempt.disqualified_reason or "").startswith("REVIEW_REQUIRED:"):
                attempt.disqualified_reason = f"REVIEW_REQUIRED: Risk score {risk:.1f} exceeded threshold."

        # Auto-terminate only for extreme confirmed cases.
        is_extreme = False
        if et == "camera_stopped" and sev == "high":
            is_extreme = True
        if et == "device_detected" and sev == "high":
            try:
                area_ratio = float(extra.get("area_ratio")) if extra and extra.get("area_ratio") is not None else 0.0
            except Exception:
                area_ratio = 0.0
            if (score_f or 0.0) >= extreme_phone_conf and (duration_ms or 0) >= extreme_phone_duration_ms and area_ratio >= extreme_phone_area_ratio:
                is_extreme = True

        if is_extreme and attempt.status == 'in_progress' and not closed:
            _terminate_attempt(attempt, reason or f'Auto-terminated: {et}')
            closed = True
            closed_reason = attempt.disqualified_reason

        ts_dt = _parse_ts(ev.get("ts")) or now_dt
        db.session.add(
            ProctorEvent(
                attempt_id=attempt.id,
                event_type=et[:60],
                severity=sev,
                score=score_f,
                reason=reason,
                payload=json.dumps(ev)[:5000],
                created_at=ts_dt,
            )
        )
        created += 1

    attempt.risk_score = float(risk)
    attempt.proctor_violation_count = int((attempt.proctor_violation_count or 0) + created)

    return {
        "ok": True,
        "created": created,
        "risk_score": attempt.risk_score,
        "violation_count": attempt.proctor_violation_count or 0,
        "review_required": bool(review_required),
        "closed": closed or (attempt.status != 'in_progress'),
        "reason": closed_reason,
        "status": attempt.status,
    }


def _grade_attempt_mcq(attempt):
    questions = ExamQuestion.query.filter_by(exam_id=attempt.exam_id).order_by(ExamQuestion.order.asc()).all()
    total_points = sum(int(q.points or 1) for q in questions)
    answers = ExamAnswer.query.filter_by(attempt_id=attempt.id).all()
    answer_map = {a.question_id: a.option_id for a in answers}
    score = 0
    for q in questions:
        opt_id = answer_map.get(q.id)
        if not opt_id:
            continue
        opt = ExamOption.query.filter_by(id=opt_id, question_id=q.id).first()
        if opt and opt.is_correct:
            score += int(q.points or 1)
    attempt.score = int(score)
    attempt.total_points = int(total_points)
    return score, total_points


def _terminate_attempt(attempt, reason):
    attempt.status = 'disqualified'
    attempt.submitted_at = datetime.utcnow()
    attempt.disqualified_reason = (reason or 'Terminated by proctoring')[:800]
    _grade_attempt_mcq(attempt)


@student_bp.route('/api/exam_attempts/<int:attempt_id>/terminate', methods=['POST'])
def api_terminate_exam_attempt(attempt_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400

    reason = None
    if request.is_json:
        reason = request.json.get('reason')
    else:
        reason = request.form.get('reason')
    reason = (reason or 'Terminated by proctoring')[:500]

    _terminate_attempt(attempt, reason)
    db.session.commit()
    return jsonify({"ok": True, "status": attempt.status, "score": attempt.score, "total_points": attempt.total_points})


@student_bp.route('/api/exam_attempts/<int:attempt_id>/snapshot', methods=['POST'])
def api_add_proctor_snapshot(attempt_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400

    data_url = None
    reason = None
    score = None
    duration_ms = None
    extra = None
    if request.is_json:
        data_url = request.json.get('data_url')
        reason = request.json.get('reason')
        score = request.json.get('score')
        duration_ms = request.json.get('duration_ms')
        extra = request.json.get('extra')
    else:
        data_url = request.form.get('data_url')
        reason = request.form.get('reason')
        score = request.form.get('score', type=float)
        duration_ms = request.form.get('duration_ms')

    if not data_url or not isinstance(data_url, str) or 'base64,' not in data_url:
        return jsonify({"error": "Invalid snapshot"}), 400

    header, b64 = data_url.split('base64,', 1)
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return jsonify({"error": "Invalid snapshot"}), 400

    rel_dir = os.path.join('proctoring', 'snapshots')
    abs_dir = os.path.join(current_app.root_path, '..', current_app.config.get('UPLOAD_FOLDER', 'uploads'), rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    filename = f"attempt_{attempt.id}_{int(datetime.utcnow().timestamp())}.jpg"
    abs_path = os.path.join(abs_dir, filename)
    with open(abs_path, 'wb') as f:
        f.write(raw)

    file_path = os.path.join(rel_dir, filename).replace('\\', '/')
    try:
        score = float(score) if score is not None else None
    except Exception:
        score = None
    snap_reason = (reason or '')[:120] or None
    if duration_ms is not None:
        try:
            dms = int(duration_ms)
            if snap_reason:
                snap_reason = (snap_reason + f" ({max(0, dms)}ms)")[:120]
        except Exception:
            pass

    snap = ProctorSnapshot(attempt_id=attempt.id, file_path=file_path, score=score, reason=snap_reason)
    db.session.add(snap)
    db.session.commit()

    # Also log a timeline event that references this snapshot (context lives in ProctorEvent.payload).
    try:
        db.session.add(
            ProctorEvent(
                attempt_id=attempt.id,
                event_type="snapshot_capture",
                severity="info",
                score=score,
                reason=snap_reason,
                payload=json.dumps({
                    "snap_id": snap.id,
                    "file_path": file_path,
                    "duration_ms": duration_ms,
                    "extra": extra,
                })[:5000],
                created_at=datetime.utcnow(),
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()

    return jsonify({"ok": True, "snap_id": snap.id, "file_path": file_path})


@student_bp.route('/api/exam_attempts/<int:attempt_id>/submit', methods=['POST'])
def api_submit_exam_attempt(attempt_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400

    _grade_attempt_mcq(attempt)
    attempt.status = 'submitted'
    attempt.submitted_at = datetime.utcnow()
    db.session.commit()
    return jsonify({"ok": True, "score": attempt.score, "total_points": attempt.total_points})


@student_bp.route('/api/exam_attempts/<int:attempt_id>/report', methods=['GET'])
def api_exam_attempt_report(attempt_id):
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403

    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403

    events = ProctorEvent.query.filter_by(attempt_id=attempt.id).order_by(ProctorEvent.created_at.asc()).limit(1000).all()
    warnings = int(attempt.proctor_violation_count or 0)
    risk = float(attempt.risk_score or 0.0)
    if risk >= 6 or warnings >= 3 or attempt.status == 'disqualified':
        level = 'High'
    elif risk >= 3 or warnings >= 2:
        level = 'Medium'
    else:
        level = 'Low'

    return jsonify({
        "attempt_id": attempt.id,
        "status": attempt.status,
        "warnings": warnings,
        "max_warnings": 3,
        "risk_score": risk,
        "risk_level": level,
        "disqualified_reason": attempt.disqualified_reason,
        "violations": [
            {
                "ts": _dt_to_iso_z(e.created_at),
                "type": e.event_type,
                "severity": e.severity,
                "reason": e.reason,
                "score": e.score,
            }
            for e in events
        ],
    })


# Alias APIs requested by spec (thin wrappers around existing endpoints)
@student_bp.route('/start_exam', methods=['POST'])
def api_start_exam_alias():
    payload = request.json if request.is_json else request.form
    exam_id = int(payload.get('exam_id') or 0)
    return api_start_exam_attempt(exam_id)


@student_bp.route('/log_violation', methods=['POST'])
def api_log_violation_alias():
    payload = request.json if request.is_json else None
    if not payload:
        return jsonify({"error": "Invalid payload"}), 400
    attempt_id = int(payload.get('attempt_id') or 0)
    items = payload.get('events') or payload.get('event') or payload.get('violations') or []
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return jsonify({"error": "Invalid payload"}), 400

    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403
    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400

    result = _process_proctor_events(attempt, items)
    db.session.commit()
    return jsonify(result)


@student_bp.route('/terminate_exam', methods=['POST'])
def api_terminate_exam_alias():
    payload = request.json if request.is_json else request.form
    attempt_id = int(payload.get('attempt_id') or 0)
    reason = payload.get('reason') or payload.get('message')
    if 'user_id' not in session:
        return jsonify({"error": "Unauthorized"}), 401
    user = User.query.get(session['user_id'])
    if not user or user.role != 'student':
        return jsonify({"error": "Forbidden"}), 403
    attempt = ExamAttempt.query.get_or_404(attempt_id)
    if attempt.student_id != user.id:
        return jsonify({"error": "Forbidden"}), 403
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400
    _terminate_attempt(attempt, (reason or 'Terminated by proctoring')[:800])
    db.session.commit()
    return jsonify({"ok": True, "status": attempt.status, "score": attempt.score, "total_points": attempt.total_points})


@student_bp.route('/submit_exam', methods=['POST'])
def api_submit_exam_alias():
    payload = request.json if request.is_json else request.form
    attempt_id = int(payload.get('attempt_id') or 0)
    return api_submit_exam_attempt(attempt_id)


@student_bp.route('/generate_report', methods=['GET'])
def api_generate_report_alias():
    attempt_id = request.args.get('attempt_id', type=int) or 0
    return api_exam_attempt_report(attempt_id)

@student_bp.route('/gradebook')
def gradebook():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user=User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role!='student':
        if user.role=='instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))
    
    # Get all submissions for this student with assignment and course info
    submissions=db.session.query(
        Submission,
        Assignment.title,
        Course.title.label('course_title')
    ).select_from(Submission).join(
        Assignment,Submission.assignment_id==Assignment.id
    ).join(
        Course,Assignment.course_id==Course.id
    ).filter(
        Submission.student_id==user.id
    ).all()
    
    return render_template('gradebook.html',user=user,submissions=submissions)

@student_bp.route('/progress')
def progress():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user=User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role!='student':
        if user.role=='instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    enrollments=Enrollment.query.filter_by(student_id=user.id).options(joinedload(Enrollment.course)).all()
    course_ids = [e.course_id for e in enrollments]
    progress_data=[]

    if course_ids:
        rows = (
            db.session.query(
                Video.course_id,
                Video.id,
                UserVideoProgress.watched,
                UserVideoProgress.watch_duration,
                UserVideoProgress.duration_seconds,
                UserVideoProgress.last_position_seconds,
            )
            .outerjoin(
                UserVideoProgress,
                and_(UserVideoProgress.video_id == Video.id, UserVideoProgress.user_id == user.id),
            )
            .filter(Video.course_id.in_(course_ids))
            .all()
        )

        stats_by_course = {}
        for course_id, video_id, watched, watch_duration, duration_seconds, last_position_seconds in rows:
            st = stats_by_course.get(course_id)
            if not st:
                st = {
                    "total": 0,
                    "completed": 0,
                    "started": 0,
                    "sum_percent": 0.0,
                    "time_watched": 0,
                }
                stats_by_course[course_id] = st

            st["total"] += 1
            wd = int(watch_duration or 0)
            dur = int(duration_seconds or 0)
            lp = int(last_position_seconds or 0)

            if bool(watched):
                st["completed"] += 1
                st["sum_percent"] += 1.0
            else:
                if dur > 0 and wd > 0:
                    st["sum_percent"] += min(1.0, float(wd) / float(dur))

            if wd > 0 or lp > 0:
                st["started"] += 1

            st["time_watched"] += max(0, wd)

        for e in enrollments:
            c = e.course
            st = stats_by_course.get(c.id) or {"total": 0, "completed": 0, "started": 0, "sum_percent": 0.0, "time_watched": 0}
            total = int(st["total"] or 0)
            completed = int(st["completed"] or 0)
            started = int(st["started"] or 0)
            in_progress = max(0, started - completed)
            percent = int(round((st["sum_percent"] / float(total)) * 100.0)) if total > 0 else 0
            time_watched = int(st["time_watched"] or 0)

            progress_data.append({
                "course_id": c.id,
                "course_title": c.title,
                "total_videos": total,
                "completed_videos": completed,
                "in_progress_videos": in_progress,
                "time_watched_seconds": time_watched,
                "time_watched_human": _format_seconds_short(time_watched),
                "progress": percent,
            })

    return render_template('progress.html',user=user,progress_data=progress_data)   

@student_bp.route('/profile',methods=['GET','POST'])
def profile_student():
    user=User.query.get(session['user_id'])
    if request.method=='POST':
        user.fullname=request.form.get('fullname')
        user.email=request.form.get('email')
        new=request.form.get('new-password')
        cur=request.form.get('current-password')
        if new and check_password_hash(user.password_hash,cur):
            user.password_hash=generate_password_hash(new)

        interest_domains_raw = request.form.get('interest_domains')
        try:
            set_user_interest_domains(user.id, interest_domains_raw, weight=1.0, source="explicit")
        except (OperationalError, ProgrammingError):
            flash('Interests could not be saved (database not migrated yet).', 'error')
        db.session.commit()
        flash('Profile updated','success')

    try:
        interests = (
            UserInterestDomain.query.filter_by(user_id=user.id, source="explicit")
            .with_entities(UserInterestDomain.domain)
            .order_by(UserInterestDomain.domain.asc())
            .all()
        )
        interest_domains_text = ", ".join([r[0] for r in interests if r and r[0]])
    except (OperationalError, ProgrammingError):
        interest_domains_text = ""
    return render_template('profile_student.html',user=user,interest_domains_text=interest_domains_text)

@student_bp.route('/api/student/courses')
def api_student_courses():
    if 'user_id' not in session:
        return jsonify({"error":"Unauthorized"}),401
    user=User.query.get(session['user_id'])
    enrollments=Enrollment.query.filter_by(student_id=user.id).options(joinedload(Enrollment.course)).all()
    data=[]
    for e in enrollments:
        course=e.course
        total=Video.query.filter_by(course_id=course.id).count()
        watched=UserVideoProgress.query.filter_by(user_id=user.id).join(Video).filter(Video.course_id==course.id,UserVideoProgress.watched==True).count()
        progress=int((watched/total)*100) if total>0 else 0
        data.append({
            "id":course.id,
            "title":course.title,
            "thumbnail":course.thumbnail,
            "progress":progress,
            "watched":watched,
            "total":total
        })
    return jsonify(data)

@student_bp.route('/chatbot',methods=['GET','POST'])
def chatbot_route():

    if request.method == 'POST':
        if 'user_id' not in session:
            return jsonify({'response': 'Please log in to use JARVIS.'}), 401
        user = User.query.get(session['user_id'])
        if not user:
            session.clear()
            return jsonify({'response': 'Session expired. Please log in again.'}), 401
        if user.role != 'student':
            return jsonify({'response': 'JARVIS is available only for students.'}), 403
        msg = request.form.get('message') or ''
        msg = msg.strip()
        if not msg:
            return jsonify({'response': 'Please type a question.'}), 400

        try:
            response_text = agent_answer(user.id, msg)
        except (OperationalError, ProgrammingError):
            current_app.logger.exception("JARVIS database error")
            response_text = (
                "I’m having trouble accessing some LMS data right now, but I can still help.\n"
                "Try: \"Show my courses\", \"Show my assignments\", or \"Recommend courses\"."
            )
        except Exception:
            current_app.logger.exception("JARVIS unexpected error")
            response_text = "Sorry — I had trouble answering that. Please try again in a moment."

        # Final safety net: never return empty/technical responses to the UI.
        try:
            response_text = str(response_text or "").replace("\x00", "").strip()
        except Exception:
            response_text = ""
        if not response_text:
            response_text = "Something went wrong. Please try again."
        low = response_text.lower()
        if any(x in low for x in ("traceback", "sqlalchemy", "operationalerror", "programmingerror", "runtimeerror")):
            response_text = "Something went wrong. Please try again."
        return jsonify({'response': response_text})

    # GET: this path is reserved for the chatbot API (POST). Redirect page visits.
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))
    return redirect(url_for('student.dashboard'))
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400
    if attempt.status != 'in_progress':
        return jsonify({"error": "Attempt closed"}), 400


@student_bp.route('/jarvis', methods=['GET'])
def jarvis_page():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))
    return render_template('jarvis_page.html', user=user, active_page='jarvis')


@student_bp.route('/discussions', methods=['GET', 'POST'])
def discussions():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    enrollments = Enrollment.query.filter_by(student_id=user.id).all()
    course_ids = [e.course_id for e in enrollments if getattr(e, "course_id", None) is not None]
    courses = Course.query.filter(Course.id.in_(course_ids)).order_by(Course.title.asc()).all() if course_ids else []

    _ensure_discussion_tables()

    if request.method == 'POST':
        course_id = request.form.get('course_id', type=int)
        title = (request.form.get('title') or '').strip()
        content = (request.form.get('content') or '').strip()

        if not course_id or not title or not content:
            flash('Course, title, and message are required.', 'error')
            return redirect(url_for('student.discussions'))

        enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=course_id).first()
        if not enrollment:
            flash('You are not enrolled in that course.', 'error')
            return redirect(url_for('student.discussions'))

        try:
            thread = DiscussionThread(course_id=course_id, title=title, created_by_user_id=user.id)
            db.session.add(thread)
            db.session.flush()  # assign thread.id
            db.session.add(DiscussionPost(thread_id=thread.id, user_id=user.id, content=content))
            db.session.commit()
            flash('Discussion created.', 'success')
            return redirect(url_for('student.discussion_thread', thread_id=thread.id))
        except (OperationalError, ProgrammingError):
            db.session.rollback()
            flash('Discussions are unavailable (discussion tables missing). Run migrations for the new feature.', 'error')
            return redirect(url_for('student.discussions'))
        except Exception:
            db.session.rollback()
            flash('Could not create discussion.', 'error')
            return redirect(url_for('student.discussions'))

    threads = []
    try:
        if course_ids:
            threads = (
                DiscussionThread.query.filter(DiscussionThread.course_id.in_(course_ids))
                .order_by(DiscussionThread.updated_at.desc())
                .limit(60)
                .all()
            )
    except (OperationalError, ProgrammingError):
        threads = []

    return render_template(
        'discussions_student.html',
        user=user,
        courses=courses,
        threads=threads,
        active_page='discussions',
    )


@student_bp.route('/discussions/<int:thread_id>', methods=['GET', 'POST'])
def discussion_thread(thread_id):
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'student':
        if user.role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('admin.admin_dashboard'))

    _ensure_discussion_tables()

    try:
        thread = DiscussionThread.query.get_or_404(thread_id)
    except (OperationalError, ProgrammingError):
        flash('Discussions are unavailable (discussion tables missing). Run migrations for the new feature.', 'error')
        return redirect(url_for('student.dashboard'))

    enrollment = Enrollment.query.filter_by(student_id=user.id, course_id=thread.course_id).first()
    if not enrollment:
        flash('You do not have access to this discussion.', 'error')
        return redirect(url_for('student.discussions'))

    if request.method == 'POST':
        if thread.is_locked:
            flash('This discussion is locked.', 'error')
            return redirect(url_for('student.discussion_thread', thread_id=thread.id))

        content = (request.form.get('content') or '').strip()
        if not content:
            flash('Message cannot be empty.', 'error')
            return redirect(url_for('student.discussion_thread', thread_id=thread.id))

        try:
            db.session.add(DiscussionPost(thread_id=thread.id, user_id=user.id, content=content))
            thread.updated_at = datetime.utcnow()
            db.session.commit()
            return redirect(url_for('student.discussion_thread', thread_id=thread.id))
        except (OperationalError, ProgrammingError):
            db.session.rollback()
            flash('Reply could not be saved (database not migrated yet).', 'error')
            return redirect(url_for('student.discussion_thread', thread_id=thread.id))
        except Exception:
            db.session.rollback()
            flash('Could not post reply.', 'error')
            return redirect(url_for('student.discussion_thread', thread_id=thread.id))

    posts = []
    try:
        posts = DiscussionPost.query.filter_by(thread_id=thread.id).order_by(DiscussionPost.created_at.asc()).all()
    except (OperationalError, ProgrammingError):
        posts = []

    return render_template(
        'discussion_thread_student.html',
        user=user,
        thread=thread,
        posts=posts,
        active_page='discussions',
    )
