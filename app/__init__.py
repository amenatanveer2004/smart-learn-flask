import os
from flask import Flask

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None


def _env_bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "y", "on"}


def _load_dotenv_fallback():
    """
    Minimal .env loader (KEY=VALUE per line) used if python-dotenv isn't installed.
    Only sets vars that are not already present in the environment.
    """
    try:
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        path = os.path.join(root, ".env")
        if not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        return

from .extensions import init_extensions
from .auth.routes import auth_bp
from .student.routes import student_bp
from .instructor.routes import instructor_bp
from .admin.routes import admin_bp
from .main.routes import main_bp

def create_app():
    if load_dotenv:
        load_dotenv()
    else:
        _load_dotenv_fallback()
    app = Flask(__name__, template_folder='../templates', static_folder='../static')
    app.config['SECRET_KEY'] = os.getenv("SECRET_KEY", "your-secret-key")
    app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv(
        "SQLALCHEMY_DATABASE_URI",
        "mysql+pymysql://root:root@localhost/smartlearn",
    )
    app.config['UPLOAD_FOLDER'] = 'uploads'

    # Password reset
    app.config["SECURITY_PASSWORD_SALT"] = os.getenv(
        "SECURITY_PASSWORD_SALT", "smartlearn-password-reset"
    )
    app.config["PASSWORD_RESET_TOKEN_MAX_AGE_SECONDS"] = int(
        os.getenv("PASSWORD_RESET_TOKEN_MAX_AGE_SECONDS", "3600")
    )

    # SMTP (optional) - used by forgot-password email
    app.config["SMTP_HOST"] = os.getenv("SMTP_HOST", "")
    app.config["SMTP_PORT"] = int(os.getenv("SMTP_PORT", "587"))
    app.config["SMTP_USERNAME"] = os.getenv("SMTP_USERNAME", "")
    app.config["SMTP_PASSWORD"] = os.getenv("SMTP_PASSWORD", "")
    app.config["SMTP_USE_TLS"] = _env_bool("SMTP_USE_TLS", True)
    app.config["SMTP_USE_SSL"] = _env_bool("SMTP_USE_SSL", False)
    app.config["SMTP_FROM"] = os.getenv("SMTP_FROM", app.config["SMTP_USERNAME"] or "")
    app.config["MAIL_SUPPRESS_SEND"] = _env_bool("MAIL_SUPPRESS_SEND", False)

    init_extensions(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(instructor_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(main_bp)

    return app
