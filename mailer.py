"""
mailer.py - send an email (used for password-reset codes).

Settings come from .env (see .env.example):
    SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM
For Gmail: SMTP_HOST=smtp.gmail.com and an "app password"
(Google account -> Security -> App passwords), not your normal password.

Without SMTP_HOST the email is printed in the terminal where the app runs,
so the feature can be tried on a laptop without a mail account.
"""

import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv()


def email_configured():
    return bool(os.getenv("SMTP_HOST"))


def send_email(to, subject, body):
    """Send the email, or print it if SMTP is not configured. Raises on SMTP errors."""
    if not email_configured():
        print(f"\n[email - SMTP not configured, printed instead]\nTo: {to}\nSubject: {subject}\n\n{body}\n")
        return
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(os.getenv("SMTP_HOST"), int(os.getenv("SMTP_PORT", "587")), timeout=15) as server:
        server.starttls()
        if os.getenv("SMTP_USER"):
            server.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
        server.send_message(message)
