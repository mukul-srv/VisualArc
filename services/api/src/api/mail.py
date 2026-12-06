"""Outgoing email. SMTP when `SMTP_HOST` is set (STARTTLS, optional login), else the message is
logged so local development works without a mail server."""

import logging
import os
import smtplib
from email.message import EmailMessage

log = logging.getLogger(__name__)


def configured() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


def send(to: str, subject: str, body: str, html: str | None = None) -> None:
    host = os.environ.get("SMTP_HOST")
    if not host:
        log.warning("mail not configured (SMTP_HOST); would send to %s: %s | %s", to, subject, body)
        return
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "Edifeye <no-reply@localhost>")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    port = int(os.environ.get("SMTP_PORT", "587"))
    # 465 = implicit TLS from the first byte; other ports start plain and upgrade
    with (smtplib.SMTP_SSL(host, port, timeout=15) if port == 465 else smtplib.SMTP(host, port, timeout=15)) as s:
        if port != 465 and os.environ.get("SMTP_STARTTLS", "1") != "0":
            s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)


# Inline styles and tables only: mail clients ignore stylesheets. Colours and the serif wordmark
# follow the app's graphite theme (apps/web/src/styles/tokens.css).
def code_email(code: str, minutes: int) -> tuple[str, str]:
    """(plain text, HTML) for a sign-up code."""
    text = f"Your Edifeye verification code is {code}.\nIt expires in {minutes} minutes. If you did not ask for it, ignore this email."
    digits = "".join(
        f'<td style="width:44px;height:56px;margin:0 3px;background:#26282B;border:1px solid #3a3c40;border-radius:10px;'
        f'font:600 28px/56px Consolas,Menlo,monospace;color:#F0A285;text-align:center">{d}</td>'
        f'<td style="width:6px"></td>'
        for d in code
    )
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="dark"><meta name="supported-color-schemes" content="dark">
<title>Your Edifeye code</title></head>
<body style="margin:0;padding:0;background:#17181A" bgcolor="#17181A">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#17181A" style="background:#17181A"><tr><td align="center" style="padding:40px 16px">
<table role="presentation" width="480" cellpadding="0" cellspacing="0" style="max-width:480px;width:100%">
<tr><td style="padding:0 0 20px;font:300 30px/1 Georgia,'Times New Roman',serif;letter-spacing:3px;color:#F1EFEA">edifeye</td></tr>
<tr><td bgcolor="#1F2023" style="background:#1F2023;border:1px solid #2e3034;border-radius:16px;padding:36px 32px">
<p style="margin:0 0 6px;font:600 12px/1 Arial,Helvetica,sans-serif;letter-spacing:2px;text-transform:uppercase;color:#F0A285">Verify your email</p>
<h1 style="margin:0 0 14px;font:400 26px/1.25 Georgia,'Times New Roman',serif;color:#F1EFEA">Your code is ready</h1>
<p style="margin:0 0 26px;font:400 15px/1.6 Arial,Helvetica,sans-serif;color:#bdbbb6">Enter this code to finish creating your account.</p>
<table role="presentation" cellpadding="0" cellspacing="0" align="center" style="margin:0 auto 26px"><tr>{digits}</tr></table>
<p style="margin:0;font:400 13px/1.6 Arial,Helvetica,sans-serif;color:#8f8d89">It expires in {minutes} minutes. If you did not ask for it, you can ignore this email; nothing happens until the code is used.</p>
</td></tr>
<tr><td style="padding:20px 4px 0;font:400 12px/1.6 Arial,Helvetica,sans-serif;color:#6f6d69">Edifeye turns floor plans into walkable 3D homes.</td></tr>
</table></td></tr></table></body></html>"""
    return text, html
