from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from sqlalchemy import text, func
from werkzeug.security import generate_password_hash
from app.extensions import db
from models import User, Course, Instructor, Assignment, Submission, Enrollment, UserVideoProgress

admin_bp = Blueprint('admin', __name__)


def _require_admin():
    """Return (admin_user, redirect_response_or_none)."""
    if 'user_id' not in session or session.get('role') != 'admin':
        return None, redirect(url_for('auth.admin_login'))
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return None, redirect(url_for('auth.admin_login'))
    if user.role != 'admin':
        if user.role == 'instructor':
            return None, redirect(url_for('instructor.instructor_dashboard'))
        return None, redirect(url_for('student.dashboard'))
    return user, None

@admin_bp.route('/admin_dashboard')
def admin_dashboard():
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    total_users = User.query.count()
    total_instructors = Instructor.query.count()
    total_courses = Course.query.count()
    total_assignments = Assignment.query.count()
    total_students = User.query.filter_by(role='student').count()
    total_submissions = Submission.query.count()
    recent_users = User.query.order_by(User.id.desc()).limit(5).all()
    recent_courses = Course.query.order_by(Course.id.desc()).limit(5).all()
    return render_template('admin_dashboard.html', user=user, total_users=total_users, total_instructors=total_instructors, total_courses=total_courses, total_assignments=total_assignments, total_students=total_students, total_submissions=total_submissions, recent_users=recent_users, recent_courses=recent_courses)

@admin_bp.route('/manage_courses', methods=['GET'])
def manage_courses():
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    search = (request.args.get('q') or '').strip()
    instructor_id = request.args.get('instructor_id', type=int)

    query = Course.query
    if search:
        query = query.filter(Course.title.ilike(f'%{search}%'))
    if instructor_id:
        query = query.filter(Course.instructor_id == instructor_id)

    all_courses = query.order_by(Course.id.desc()).all()
    instructors = Instructor.query.order_by(Instructor.id.desc()).all()
    return render_template(
        'manage_courses.html',
        user=user,
        courses=all_courses,
        instructors=instructors,
        filters={'q': search, 'instructor_id': instructor_id}
    )

@admin_bp.route('/manage_users', methods=['GET'])
def manage_users():
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    search = (request.args.get('q') or '').strip()
    role = (request.args.get('role') or '').strip().lower()

    query = User.query
    if search:
        query = query.filter(
            (User.username.ilike(f'%{search}%')) |
            (User.email.ilike(f'%{search}%')) |
            (User.fullname.ilike(f'%{search}%'))
        )
    if role in {'student', 'instructor', 'admin'}:
        query = query.filter(User.role == role)

    all_users = query.order_by(User.id.desc()).all()
    return render_template(
        'manage_users.html',
        user=user,
        users=all_users,
        filters={'q': search, 'role': role}
    )

@admin_bp.route('/system_analytics')
def system_analytics():
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    user_counts_by_role = db.session.query(User.role, func.count(User.id)).group_by(User.role).all()
    role_counts = {'student': 0, 'instructor': 0, 'admin': 0}
    for role, count in user_counts_by_role:
        if role in role_counts:
            role_counts[role] = count
    student_count = role_counts['student']
    instructor_count = role_counts['instructor']
    admin_count = role_counts['admin']
    total_courses = Course.query.count()
    total_assignments = Assignment.query.count()
    analytics_data = {
        'total_users': User.query.count(),
        'student_count': student_count,
        'instructor_count': instructor_count,
        'admin_count': admin_count,
        'total_courses': total_courses,
        'total_assignments': total_assignments,
        'total_submissions': Submission.query.count()
    }
    return render_template('system_analytics.html', user=user, analytics_data=analytics_data)

@admin_bp.route('/users')
def users():
    # Keep backward compatibility, but use the main dynamic page.
    return redirect(url_for('admin.manage_users', **request.args))

@admin_bp.route('/add_course', methods=['GET', 'POST'])
def add_course():
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        instructor_id = request.form.get('instructor')

        if not title or not instructor_id:
            flash('Title and instructor are required.', 'error')
            return redirect(url_for('admin.add_course'))

        new_course = Course(title=title, description=description, instructor_id=instructor_id)
        db.session.add(new_course)
        db.session.commit()

        flash('Course added successfully!', 'success')
        return redirect(url_for('admin.manage_courses'))

    instructors = Instructor.query.all()
    return render_template('add_course.html', user=user, instructors=instructors)

@admin_bp.route('/edit_course/<int:course_id>', methods=['GET', 'POST'])
def edit_course(course_id):
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    instructors = Instructor.query.order_by(Instructor.id.desc()).all()

    if request.method == 'POST':
        title = (request.form.get('title') or '').strip()
        description = request.form.get('description')
        instructor_id = request.form.get('instructor_id', type=int)
        if not title:
            return render_template(
                'admin_edit_course.html',
                user=user,
                course=course,
                instructors=instructors,
                error='Course title is required'
            )
        if not instructor_id:
            return render_template(
                'admin_edit_course.html',
                user=user,
                course=course,
                instructors=instructors,
                error='Instructor is required'
            )
        course.title = title
        course.description = description
        course.instructor_id = instructor_id
        db.session.commit()
        flash('Course updated successfully.', 'success')
        return redirect(url_for('admin.manage_courses'))
    return render_template('admin_edit_course.html', user=user, course=course, instructors=instructors)

@admin_bp.route('/delete_course/<int:course_id>', methods=['POST'])
def delete_course(course_id):
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    course = Course.query.get_or_404(course_id)
    Enrollment.query.filter_by(course_id=course_id).delete()
    db.session.delete(course)
    db.session.commit()
    if Course.query.count() == 0:
        db.session.execute(text("ALTER TABLE course AUTO_INCREMENT = 1"))
        db.session.commit()
    flash('Course deleted successfully.', 'success')
    return redirect(url_for('admin.manage_courses'))


@admin_bp.route('/admin/users/add', methods=['POST'])
def add_user():
    user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    username = (request.form.get('username') or '').strip()
    email = (request.form.get('email') or '').strip().lower()
    fullname = (request.form.get('fullname') or '').strip()
    password = request.form.get('password') or ''
    role = (request.form.get('role') or 'student').strip().lower()
    department = (request.form.get('department') or '').strip()

    if role not in {'student', 'instructor', 'admin'}:
        flash('Invalid role selected.', 'error')
        return redirect(url_for('admin.manage_users'))
    if not username or not email or not password:
        flash('Username, email, and password are required.', 'error')
        return redirect(url_for('admin.manage_users'))
    if User.query.filter_by(username=username).first():
        flash('Username already exists.', 'error')
        return redirect(url_for('admin.manage_users'))
    if User.query.filter_by(email=email).first():
        flash('Email already exists.', 'error')
        return redirect(url_for('admin.manage_users'))

    new_user = User(
        username=username,
        email=email,
        fullname=fullname,
        password_hash=generate_password_hash(password),
        role=role
    )
    db.session.add(new_user)
    db.session.flush()

    if role == 'instructor':
        db.session.add(Instructor(user_id=new_user.id, department=department))

    db.session.commit()
    flash('User created successfully.', 'success')
    return redirect(url_for('admin.manage_users'))


@admin_bp.route('/admin/users/<int:user_id>/edit', methods=['GET', 'POST'])
def edit_user(user_id):
    admin_user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    target_user = User.query.get_or_404(user_id)
    instructor_profile = Instructor.query.filter_by(user_id=target_user.id).first()

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        email = (request.form.get('email') or '').strip().lower()
        fullname = (request.form.get('fullname') or '').strip()
        role = (request.form.get('role') or target_user.role).strip().lower()
        password = (request.form.get('password') or '').strip()
        department = (request.form.get('department') or '').strip()

        if role not in {'student', 'instructor', 'admin'}:
            flash('Invalid role selected.', 'error')
            return redirect(url_for('admin.edit_user', user_id=user_id))
        if admin_user.id == target_user.id and role != 'admin':
            flash('You cannot remove your own admin role.', 'error')
            return redirect(url_for('admin.edit_user', user_id=user_id))

        existing_username = User.query.filter(User.username == username, User.id != target_user.id).first()
        if existing_username:
            flash('Username already in use by another account.', 'error')
            return redirect(url_for('admin.edit_user', user_id=user_id))
        existing_email = User.query.filter(User.email == email, User.id != target_user.id).first()
        if existing_email:
            flash('Email already in use by another account.', 'error')
            return redirect(url_for('admin.edit_user', user_id=user_id))

        # Guard against destructive role changes for instructors with active courses.
        if target_user.role == 'instructor' and role != 'instructor' and instructor_profile:
            if Course.query.filter_by(instructor_id=instructor_profile.id).count() > 0:
                flash('Cannot change role. Reassign or remove instructor courses first.', 'error')
                return redirect(url_for('admin.edit_user', user_id=user_id))

        target_user.username = username
        target_user.email = email
        target_user.fullname = fullname
        target_user.role = role
        if password:
            target_user.password_hash = generate_password_hash(password)

        if role == 'instructor':
            if not instructor_profile:
                instructor_profile = Instructor(user_id=target_user.id, department=department)
                db.session.add(instructor_profile)
            else:
                instructor_profile.department = department
        elif instructor_profile:
            db.session.delete(instructor_profile)

        db.session.commit()
        flash('User updated successfully.', 'success')
        return redirect(url_for('admin.manage_users'))

    return render_template(
        'admin_edit_user.html',
        user=admin_user,
        target_user=target_user,
        instructor_profile=instructor_profile
    )


@admin_bp.route('/admin/users/<int:user_id>/delete', methods=['POST'])
def delete_user(user_id):
    admin_user, redirect_response = _require_admin()
    if redirect_response:
        return redirect_response

    target_user = User.query.get_or_404(user_id)
    if admin_user.id == target_user.id:
        flash('You cannot delete your own account.', 'error')
        return redirect(url_for('admin.manage_users'))

    instructor_profile = Instructor.query.filter_by(user_id=target_user.id).first()
    if instructor_profile and Course.query.filter_by(instructor_id=instructor_profile.id).count() > 0:
        flash('Cannot delete instructor with active courses.', 'error')
        return redirect(url_for('admin.manage_users'))

    Submission.query.filter_by(student_id=target_user.id).delete()
    Enrollment.query.filter_by(student_id=target_user.id).delete()
    UserVideoProgress.query.filter_by(user_id=target_user.id).delete()
    if instructor_profile:
        db.session.delete(instructor_profile)
    db.session.delete(target_user)
    db.session.commit()

    flash('User deleted successfully.', 'success')
    return redirect(url_for('admin.manage_users'))
