import sys

from app import create_app
from app.extensions import db
from models import User
from werkzeug.security import generate_password_hash

def create_admin(username: str = "admin", email: str = "admin@smartlearn.com", password: str = "admin123", fullname: str = "System Administrator"):
    app = create_app()
    with app.app_context():
        # Check if admin already exists
        existing_admin = User.query.filter_by(role='admin').first()
        if existing_admin:
            print(f"Admin user already exists: {existing_admin.username}")
            return

        hashed_password = generate_password_hash(password)
        new_admin = User(
            username=username,
            email=email,
            fullname=fullname,
            password_hash=hashed_password,
            role='admin'
        )
        db.session.add(new_admin)
        db.session.commit()
        print("Admin user created successfully.")
        print(f"Username: {username}")
        print(f"Password: {password}")
        print("Admin login URL: /admin/login")

if __name__ == "__main__":
    # Optional CLI overrides: python add_admin.py <username> <email> <password> <fullname...>
    args = sys.argv[1:]
    if args:
        u = args[0] if len(args) > 0 else "admin"
        e = args[1] if len(args) > 1 else "admin@smartlearn.com"
        p = args[2] if len(args) > 2 else "admin123"
        fn = " ".join(args[3:]) if len(args) > 3 else "System Administrator"
        create_admin(username=u, email=e, password=p, fullname=fn)
    else:
        create_admin()
