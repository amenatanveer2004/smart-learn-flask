from datetime import datetime
from app.extensions import db

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), default='student')
    fullname = db.Column(db.String(100))
    instructor = db.relationship('Instructor', backref='user', uselist=False)

class Instructor(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    department = db.Column(db.String(100))
    bio = db.Column(db.Text)

class Course(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    thumbnail = db.Column(db.String(255))  # Path to thumbnail image
    instructor_id = db.Column(db.Integer, db.ForeignKey('instructor.id'), nullable=False)
    assignments = db.relationship('Assignment', backref='course', lazy=True)
    instructor = db.relationship('Instructor', backref='courses', lazy=True)

class Assignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    due_date = db.Column(db.DateTime)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)

class Submission(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey('assignment.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    submission_date = db.Column(db.DateTime, default=datetime.utcnow)
    file_path = db.Column(db.String(255), nullable=False)
    grade = db.Column(db.String(10))
    student = db.relationship('User', backref=db.backref('submissions', lazy=True))
    assignment = db.relationship('Assignment', backref=db.backref('submissions', lazy=True))

class Enrollment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    enrollment_date = db.Column(db.DateTime, default=db.func.current_timestamp())
    completed = db.Column(db.Boolean, default=False)
    student = db.relationship('User', backref='enrollments')
    course = db.relationship('Course', backref='enrollments')

class Video(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    url = db.Column(db.String(255), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    order = db.Column(db.Integer, default=0)
    course = db.relationship('Course', backref='videos')

class UserVideoProgress(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    video_id = db.Column(db.Integer, db.ForeignKey('video.id'), nullable=False)
    watched = db.Column(db.Boolean, default=False)
    watched_at = db.Column(db.DateTime, default=datetime.utcnow)
    watch_duration = db.Column(db.Integer, default=0)  # Total seconds watched
    last_watched_at = db.Column(db.DateTime, default=datetime.utcnow)
    duration_seconds = db.Column(db.Integer, default=0)
    last_position_seconds = db.Column(db.Integer, default=0)
    buckets_json = db.Column(db.Text)  # JSON array of watched bucket indexes (deduped)
    user = db.relationship('User', backref='video_progress')
    video = db.relationship('Video', backref='progress')


class Exam(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False, unique=True)
    instructor_id = db.Column(db.Integer, db.ForeignKey('instructor.id'), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    instructions = db.Column(db.Text)
    duration_minutes = db.Column(db.Integer, default=30)
    is_published = db.Column(db.Boolean, default=False)
    max_attempts = db.Column(db.Integer, default=1)
    require_camera = db.Column(db.Boolean, default=True)
    require_fullscreen = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course = db.relationship('Course', backref=db.backref('exam', uselist=False))
    instructor = db.relationship('Instructor', backref=db.backref('exams', lazy=True))
    questions = db.relationship('ExamQuestion', backref='exam', cascade='all, delete-orphan', order_by='ExamQuestion.order')


class ExamQuestion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey('exam.id'), nullable=False)
    prompt = db.Column(db.Text, nullable=False)
    points = db.Column(db.Integer, default=1)
    order = db.Column(db.Integer, default=1)

    options = db.relationship('ExamOption', backref='question', cascade='all, delete-orphan')


class ExamOption(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey('exam_question.id'), nullable=False)
    text = db.Column(db.Text, nullable=False)
    is_correct = db.Column(db.Boolean, default=False)


class ExamAttempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey('exam.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(30), default='in_progress')  # in_progress | submitted | disqualified
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime)
    submitted_at = db.Column(db.DateTime)
    score = db.Column(db.Integer)
    total_points = db.Column(db.Integer)
    risk_score = db.Column(db.Float, default=0.0)
    proctor_violation_count = db.Column(db.Integer, default=0)
    disqualified_reason = db.Column(db.Text)

    exam = db.relationship('Exam', backref=db.backref('attempts', lazy=True))
    student = db.relationship('User', backref=db.backref('exam_attempts', lazy=True))
    answers = db.relationship('ExamAnswer', backref='attempt', cascade='all, delete-orphan')
    proctor_events = db.relationship('ProctorEvent', backref='attempt', cascade='all, delete-orphan', order_by='ProctorEvent.created_at')
    proctor_snapshots = db.relationship('ProctorSnapshot', backref='attempt', cascade='all, delete-orphan', order_by='ProctorSnapshot.created_at')


class ExamAnswer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey('exam_attempt.id'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('exam_question.id'), nullable=False)
    option_id = db.Column(db.Integer, db.ForeignKey('exam_option.id'), nullable=False)
    answered_at = db.Column(db.DateTime, default=datetime.utcnow)


class ProctorEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey('exam_attempt.id'), nullable=False)
    event_type = db.Column(db.String(60), nullable=False)
    severity = db.Column(db.String(20), default='info')
    score = db.Column(db.Float)
    reason = db.Column(db.String(120))
    payload = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ProctorSnapshot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey('exam_attempt.id'), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    score = db.Column(db.Float)
    reason = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class WeeklyQuiz(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    instructor_id = db.Column(db.Integer, db.ForeignKey('instructor.id'), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    week_of = db.Column(db.Date, nullable=False)  # Monday (or chosen week start)
    instructions = db.Column(db.Text)
    is_published = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course = db.relationship('Course', backref=db.backref('weekly_quizzes', lazy=True, order_by='desc(WeeklyQuiz.week_of)'))
    instructor = db.relationship('Instructor', backref=db.backref('weekly_quizzes', lazy=True))
    questions = db.relationship('WeeklyQuizQuestion', backref='quiz', cascade='all, delete-orphan', order_by='WeeklyQuizQuestion.order')


class WeeklyQuizQuestion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey('weekly_quiz.id'), nullable=False)
    prompt = db.Column(db.Text, nullable=False)
    points = db.Column(db.Integer, default=1)
    order = db.Column(db.Integer, default=1)

    options = db.relationship('WeeklyQuizOption', backref='question', cascade='all, delete-orphan')


class WeeklyQuizOption(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey('weekly_quiz_question.id'), nullable=False)
    text = db.Column(db.Text, nullable=False)
    is_correct = db.Column(db.Boolean, default=False)


class WeeklyQuizAttempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey('weekly_quiz.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(30), default='submitted')  # submitted
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow)
    score = db.Column(db.Integer)
    total_points = db.Column(db.Integer)

    quiz = db.relationship('WeeklyQuiz', backref=db.backref('attempts', lazy=True))
    student = db.relationship('User', backref=db.backref('weekly_quiz_attempts', lazy=True))
    answers = db.relationship('WeeklyQuizAnswer', backref='attempt', cascade='all, delete-orphan')


class WeeklyQuizAnswer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey('weekly_quiz_attempt.id'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('weekly_quiz_question.id'), nullable=False)
    option_id = db.Column(db.Integer, db.ForeignKey('weekly_quiz_option.id'), nullable=False)
    answered_at = db.Column(db.DateTime, default=datetime.utcnow)


class CourseContentChunk(db.Model):
    __tablename__ = 'course_content_chunk'
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    source_type = db.Column(db.String(50))  # course | video | assignment | file | note
    chunk_index = db.Column(db.Integer)

    # Optional metadata for better retrieval (kept compatible with existing data/migrations)
    source_ref = db.Column(db.String(120))  # video_id, assignment_id, filename, etc.
    title = db.Column(db.String(255))
    embedding_json = db.Column(db.Text)  # JSON array of floats
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course = db.relationship('Course', backref=db.backref('content_chunks', lazy=True))


class ChatThread(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(160))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship('User', backref=db.backref('chat_threads', lazy=True))


class ChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    thread_id = db.Column(db.Integer, db.ForeignKey('chat_thread.id'), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # system | user | assistant
    content = db.Column(db.Text, nullable=False)
    meta_json = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    thread = db.relationship('ChatThread', backref=db.backref('messages', lazy=True, order_by='ChatMessage.created_at'))


class DiscussionThread(db.Model):
    __tablename__ = "discussion_thread"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_locked = db.Column(db.Boolean, default=False)

    course = db.relationship('Course', backref=db.backref('discussion_threads', lazy=True, order_by='DiscussionThread.updated_at.desc()'))
    created_by = db.relationship('User', backref=db.backref('discussion_threads', lazy=True))


class DiscussionPost(db.Model):
    __tablename__ = "discussion_post"

    id = db.Column(db.Integer, primary_key=True)
    thread_id = db.Column(db.Integer, db.ForeignKey('discussion_thread.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    thread = db.relationship('DiscussionThread', backref=db.backref('posts', lazy=True, order_by='DiscussionPost.created_at.asc()', cascade='all, delete-orphan'))
    user = db.relationship('User', backref=db.backref('discussion_posts', lazy=True))


class CourseDomain(db.Model):
    __tablename__ = 'course_domain'
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    domain = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('course_id', 'domain', name='uq_course_domain_course_id_domain'),
        db.Index('ix_course_domain_domain', 'domain'),
    )

    course = db.relationship('Course', backref=db.backref('domains', lazy=True, cascade='all, delete-orphan'))


class UserInterestDomain(db.Model):
    __tablename__ = 'user_interest_domain'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    domain = db.Column(db.String(80), nullable=False)
    weight = db.Column(db.Float, default=1.0)  # 0.0 to 1.0
    source = db.Column(db.String(20), default='explicit')  # explicit | implicit
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'domain', 'source', name='uq_user_interest_domain_user_id_domain_source'),
        db.Index('ix_user_interest_domain_user_id', 'user_id'),
        db.Index('ix_user_interest_domain_domain', 'domain'),
    )

    user = db.relationship('User', backref=db.backref('interest_domains', lazy=True, cascade='all, delete-orphan'))


class UserDomainWeight(db.Model):
    """
    Adaptive user interest model (domain-level) used by the recommendation engine.

    Weight accumulates from interactions and is decayed at read/update time based
    on last_updated (see app/services/recommendation.py).
    """

    __tablename__ = 'user_domain_weight'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    domain = db.Column(db.String(80), nullable=False)
    weight = db.Column(db.Float, default=0.0)
    last_updated = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'domain', name='uq_user_domain_weight_user_id_domain'),
        db.Index('ix_user_domain_weight_user_id', 'user_id'),
        db.Index('ix_user_domain_weight_domain', 'domain'),
        db.Index('ix_user_domain_weight_last_updated', 'last_updated'),
    )

    user = db.relationship('User', backref=db.backref('domain_weights', lazy=True, cascade='all, delete-orphan'))


class UserInteraction(db.Model):
    """
    Tracks user-course interactions for continuous profile updates.

    event_type examples: view | interested | enroll | not_interested
    """

    __tablename__ = 'user_interaction'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    event_type = db.Column(db.String(50), nullable=False)
    meta_json = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.Index('ix_user_interaction_user_id', 'user_id'),
        db.Index('ix_user_interaction_course_id', 'course_id'),
        db.Index('ix_user_interaction_event_type', 'event_type'),
        db.Index('ix_user_interaction_created_at', 'created_at'),
        db.Index('ix_user_interaction_user_id_created_at', 'user_id', 'created_at'),
    )

    user = db.relationship('User', backref=db.backref('interactions', lazy=True, cascade='all, delete-orphan'))
    course = db.relationship('Course', backref=db.backref('interactions', lazy=True, cascade='all, delete-orphan'))


class ActivityEvent(db.Model):
    __tablename__ = 'activity_event'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    event_type = db.Column(db.String(50), nullable=False)  # view_course | enroll | recommend_like | recommend_dislike
    entity_type = db.Column(db.String(50))  # course | video | assignment | quiz
    entity_id = db.Column(db.Integer)
    meta_json = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.Index('ix_activity_event_user_id', 'user_id'),
        db.Index('ix_activity_event_event_type', 'event_type'),
        db.Index('ix_activity_event_created_at', 'created_at'),
    )

    user = db.relationship('User', backref=db.backref('activity_events', lazy=True, cascade='all, delete-orphan'))
