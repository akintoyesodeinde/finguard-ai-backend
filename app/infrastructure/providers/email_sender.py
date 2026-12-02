"""Sandbox email notification sender backed by Mailpit SMTP locally."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.telemetry import get_logger

logger = get_logger(__name__)


def send_sandbox_email(to_email: str, subject: str, body: str) -> bool:
    """Send an advisory notification email through the configured sandbox SMTP server (Mailpit)."""
    settings = get_settings()
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg["Subject"] = f"[FinGuard AI Sandbox] {subject}"
    msg.set_content(body)

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=5) as smtp:
            smtp.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("sandbox_email_delivery_failed", to=to_email, error=str(exc))
        return False
