from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from flask import current_app


def _serializer() -> URLSafeTimedSerializer:
    secret_key = current_app.config.get("SECRET_KEY")
    salt = current_app.config.get("SECURITY_PASSWORD_SALT", "smartlearn-password-reset")
    return URLSafeTimedSerializer(secret_key=secret_key, salt=salt)


def generate_password_reset_token(user_id: int) -> str:
    return _serializer().dumps({"user_id": int(user_id)})


def verify_password_reset_token(token: str) -> int | None:
    max_age = int(current_app.config.get("PASSWORD_RESET_TOKEN_MAX_AGE_SECONDS", 3600))
    try:
        data = _serializer().loads(token, max_age=max_age)
    except (SignatureExpired, BadSignature, TypeError, ValueError):
        return None
    user_id = data.get("user_id")
    if not isinstance(user_id, int):
        return None
    return user_id

