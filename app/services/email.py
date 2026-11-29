import smtplib
from email.message import EmailMessage

from flask import current_app


def send_email(to_address: str, subject: str, body_text: str) -> bool:
    """
    Sends a plain-text email using SMTP settings from app config.

    If SMTP is not configured (or MAIL_SUPPRESS_SEND=True), it logs the email
    content to the server console and returns False.
    """
    smtp_host = (current_app.config.get("SMTP_HOST") or "").strip()
    smtp_port = int(current_app.config.get("SMTP_PORT") or 0)
    smtp_username = (current_app.config.get("SMTP_USERNAME") or "").strip()
    smtp_password = current_app.config.get("SMTP_PASSWORD") or ""
    smtp_from = (current_app.config.get("SMTP_FROM") or smtp_username).strip()
    use_tls = bool(current_app.config.get("SMTP_USE_TLS", True))
    use_ssl = bool(current_app.config.get("SMTP_USE_SSL", False))
    suppress = bool(current_app.config.get("MAIL_SUPPRESS_SEND", False))

    if suppress or not smtp_host or not smtp_from or smtp_port <= 0:
        print("=== SmartLearn email (suppressed / not configured) ===")
        print(f"To: {to_address}")
        print(f"Subject: {subject}")
        print(body_text)
        print("=== end ===")
        return False

    message = EmailMessage()
    message["From"] = smtp_from
    message["To"] = to_address
    message["Subject"] = subject
    message.set_content(body_text)

    if use_ssl:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as server:
            if smtp_username and smtp_password:
                server.login(smtp_username, smtp_password)
            server.send_message(message)
        return True

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.ehlo()
        if use_tls:
            server.starttls()
            server.ehlo()
        if smtp_username and smtp_password:
            server.login(smtp_username, smtp_password)
        server.send_message(message)
    return True


def send_password_reset_email(to_address: str, reset_url: str) -> bool:
    subject = "SmartLearn LMS - Password Reset"
    body = (
        "You requested a password reset for your SmartLearn account.\n\n"
        f"Reset your password using this link:\n{reset_url}\n\n"
        "If you did not request this, you can ignore this email.\n"
    )
    return send_email(to_address=to_address, subject=subject, body_text=body)

