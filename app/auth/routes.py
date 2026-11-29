from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from app.extensions import db
from models import User, Instructor
from app.services.password_reset import (
    generate_password_reset_token,
    verify_password_reset_token,
)
from app.services.email import send_password_reset_email

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('user_id'):
        role = session.get('role')
        if role == 'admin':
            return redirect(url_for('admin.admin_dashboard'))
        if role == 'instructor':
            return redirect(url_for('instructor.instructor_dashboard'))
        return redirect(url_for('student.dashboard'))
    
    if request.method == 'POST':
        login_identifier = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter((User.username == login_identifier) | (User.email == login_identifier)).first()
        if user and check_password_hash(user.password_hash, password):
            # Admins must use the dedicated admin login page.
            if user.role == 'admin':
                return render_template('login.html', error='Admins must log in using the Admin Login page.')

            session['user_id'] = user.id
            session['role'] = user.role
            session.permanent = True
            if user.role == 'instructor':
                return redirect(url_for('instructor.instructor_dashboard'))
            return redirect(url_for('student.dashboard'))
        else:
            return render_template('login.html', error='Invalid credentials')
    return render_template('login.html')

@auth_bp.route('/instructor_login', methods=['GET', 'POST'])
def instructor_login():
    if session.get('user_id') and session.get('role') == 'instructor':
        return redirect(url_for('instructor.instructor_dashboard'))
    if request.method == 'POST':
        login_identifier = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter(((User.username == login_identifier) | (User.email == login_identifier)) & (User.role == 'instructor')).first()
        if user and check_password_hash(user.password_hash, password):
            session['user_id'] = user.id
            session['role'] = user.role
            session.permanent = True
            return redirect(url_for('instructor.instructor_dashboard'))
        else:
            return render_template('instructor_login.html', error='Invalid instructor credentials')
    return render_template('instructor_login.html')

@auth_bp.route('/admin_login', methods=['GET', 'POST'])
@auth_bp.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if session.get('user_id') and session.get('role') == 'admin':
        return redirect(url_for('admin.admin_dashboard'))
    if request.method == 'POST':
        login_identifier = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter(((User.username == login_identifier) | (User.email == login_identifier)) & (User.role == 'admin')).first()
        if user and check_password_hash(user.password_hash, password):
            session['user_id'] = user.id
            session['role'] = user.role
            session.permanent = True
            return redirect(url_for('admin.admin_dashboard'))
        else:
            return render_template('admin_login.html', error='Invalid admin credentials')
    return render_template('admin_login.html')

@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if session.get('user_id'):
        return redirect(url_for('student.dashboard'))
    
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        fullname = request.form.get('fullname')
        password = request.form.get('password')
        role = request.form.get('role', 'student')
        if role == 'admin':
            return render_template('register.html', error='Admin registration not allowed')
        if User.query.filter_by(username=username).first():
            return render_template('register.html', error='Username already exists')
        if User.query.filter_by(email=email).first():
            return render_template('register.html', error='Email already registered')
        hashed_password = generate_password_hash(password)
        new_user = User(username=username, email=email, fullname=fullname, password_hash=hashed_password, role=role)
        db.session.add(new_user)
        db.session.commit()
        if role == 'instructor':
            department = request.form.get('department', '')
            new_instructor = Instructor(user_id=new_user.id, department=department)
            db.session.add(new_instructor)
            db.session.commit()
        return redirect(url_for('auth.login'))
    return render_template('register.html')

@auth_bp.route('/instructor_register', methods=['GET', 'POST'])
def instructor_register():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        fullname = request.form.get('fullname')
        password = request.form.get('password')
        department = request.form.get('department')
        if User.query.filter_by(username=username).first():
            return render_template('instructor_register.html', error='Username already exists')
        if User.query.filter_by(email=email).first():
            return render_template('instructor_register.html', error='Email already registered')
        hashed_password = generate_password_hash(password)
        new_user = User(username=username, email=email, fullname=fullname, password_hash=hashed_password, role='instructor')
        db.session.add(new_user)
        db.session.commit()
        new_instructor = Instructor(user_id=new_user.id, department=department)
        db.session.add(new_instructor)
        db.session.commit()
        return redirect(url_for('auth.instructor_login'))
    return render_template('instructor_register.html')

@auth_bp.route('/logout')
def logout():
    session.clear()
    session.modified = True
    return redirect(url_for('auth.login'))

@auth_bp.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not email:
            return render_template(
                "forgot_password.html", error="Email address is required."
            )

        user = User.query.filter_by(email=email).first()
        if user:
            token = generate_password_reset_token(user.id)
            reset_url = url_for("auth.reset_password", token=token, _external=True)
            send_password_reset_email(user.email, reset_url)

        return render_template(
            "forgot_password.html",
            success="If an account exists with this email, you will receive password reset instructions shortly.",
        )

    return render_template("forgot_password.html")


@auth_bp.route("/reset_password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user_id = verify_password_reset_token(token)
    if not user_id:
        return render_template(
            "reset_password.html",
            error="This password reset link is invalid or has expired. Please request a new one.",
            reset_complete=True,
        )

    user = db.session.get(User, user_id)
    if not user:
        return render_template(
            "reset_password.html",
            error="This password reset link is invalid or has expired. Please request a new one.",
            reset_complete=True,
        )

    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if len(password) < 6:
            return render_template(
                "reset_password.html",
                token=token,
                error="Password must be at least 6 characters long.",
            )
        if password != confirm_password:
            return render_template(
                "reset_password.html",
                token=token,
                error="Passwords do not match.",
            )

        user.password_hash = generate_password_hash(password)
        db.session.commit()

        return render_template(
            "reset_password.html",
            success="Your password has been updated. You can now log in.",
            reset_complete=True,
        )

    return render_template("reset_password.html", token=token)
