"""Outgoing email. SMTP when `SMTP_HOST` is set (STARTTLS, optional login), else the message is
logged so local development works without a mail server."""

import logging
import os
import smtplib
from email.message import EmailMessage

log = logging.getLogger(__name__)


def configured() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


def send(to: str, subject: str, body: str) -> None:
    host = os.environ.get("SMTP_HOST")
    if not host:
        log.warning("mail not configured (SMTP_HOST); would send to %s: %s | %s", to, subject, body)
        return
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "Edifeye <no-reply@localhost>")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    port = int(os.environ.get("SMTP_PORT", "587"))
    # 465 = implicit TLS from the first byte; other ports start plain and upgrade
    with (smtplib.SMTP_SSL(host, port, timeout=15) if port == 465 else smtplib.SMTP(host, port, timeout=15)) as s:
        if port != 465 and os.environ.get("SMTP_STARTTLS", "1") != "0":
            s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)
