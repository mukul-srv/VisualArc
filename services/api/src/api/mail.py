"""Outgoing email. SMTP when `SMTP_HOST` is set (STARTTLS, optional login), else the message is
logged so local development works without a mail server."""

import logging
import os
import smtplib
from email.message import EmailMessage
from html import escape
from pathlib import Path

log = logging.getLogger(__name__)


def configured() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


ASSETS = Path(__file__).parent / "assets"
# Images the HTML refers to as cid:<name>; sent inside the message so no public URL is needed.
INLINE = ("wordmark", "mark")


def send(to: str, subject: str, body: str, html: str | None = None) -> None:
    host = os.environ.get("SMTP_HOST")
    if not host:
        log.warning("mail not configured (SMTP_HOST); would send to %s: %s", to, subject)
        log.warning("body: %s", body)  # no mailer: the log is the only way to read the code
        return
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "Edifeye <no-reply@localhost>")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
        for name in INLINE:
            if f"cid:{name}" in html:
                msg.get_body(("html",)).add_related((ASSETS / f"{name}.png").read_bytes(), "image", "png", cid=f"<{name}>")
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
def _page(title: str, inner: str) -> str:
    """The branded page around a message; `inner` is HTML and must already be escaped."""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="dark"><meta name="supported-color-schemes" content="dark">
<title>{title}</title></head>
<body style="margin:0;padding:0;background:#17181A" bgcolor="#17181A">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#17181A" style="background:#17181A"><tr><td align="center" style="padding:40px 16px">
<table role="presentation" width="480" cellpadding="0" cellspacing="0" style="max-width:480px;width:100%">
<tr><td style="padding:0 0 22px"><table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td style="padding-right:12px;vertical-align:middle"><img src="cid:mark" width="32" height="32" alt="" style="display:block;border:0"></td>
<td style="vertical-align:middle"><img src="cid:wordmark" width="96" height="33" alt="Edifeye" style="display:block;border:0;color:#F1EFEA;font:300 24px Georgia,serif"></td>
</tr></table></td></tr>
<tr><td bgcolor="#1F2023" style="background:#1F2023;border:1px solid #2e3034;border-radius:16px;padding:36px 32px">
{inner}</td></tr>
<tr><td style="padding:20px 4px 0;font:400 12px/1.6 Arial,Helvetica,sans-serif;color:#6f6d69">Edifeye turns floor plans into walkable 3D homes.</td></tr>
</table></td></tr></table></body></html>"""


def code_email(code: str, minutes: int, purpose: str = "verify") -> tuple[str, str]:
    """(plain text, HTML) for a one-time code."""
    kind, eyebrow, action = {
        "reset": ("password reset", "Reset your password", "Enter this code to choose a new password."),
        "reauth": ("confirmation", "Confirm it is you", "Enter this code to confirm the change to your account."),
    }.get(purpose, ("verification", "Verify your email", "Enter this code to finish creating your account."))
    text = f"Your Edifeye {kind} code is {code}.\nIt expires in {minutes} minutes. If you did not ask for it, ignore this email."
    digits = "".join(
        f'<td style="width:44px;height:56px;margin:0 3px;background:#26282B;border:1px solid #3a3c40;border-radius:10px;'
        f'font:600 28px/56px Consolas,Menlo,monospace;color:#F0A285;text-align:center">{d}</td>'
        f'<td style="width:6px"></td>'
        for d in code
    )
    html = _page("Your Edifeye code", f"""<p style="margin:0 0 6px;font:600 12px/1 Arial,Helvetica,sans-serif;letter-spacing:2px;text-transform:uppercase;color:#F0A285">{eyebrow}</p>
<h1 style="margin:0 0 14px;font:400 26px/1.25 Georgia,'Times New Roman',serif;color:#F1EFEA">Your code is ready</h1>
<p style="margin:0 0 26px;font:400 15px/1.6 Arial,Helvetica,sans-serif;color:#bdbbb6">{action}</p>
<table role="presentation" cellpadding="0" cellspacing="0" align="center" style="margin:0 auto 26px"><tr>{digits}</tr></table>
<p style="margin:0;font:400 13px/1.6 Arial,Helvetica,sans-serif;color:#8f8d89">It expires in {minutes} minutes. If you did not ask for it, you can ignore this email; nothing happens until the code is used.</p>
""")
    return text, html


def note_email(title: str, message: str, action: str, url: str, small: str) -> tuple[str, str]:
    """(plain text, HTML) for a short message with one link."""
    e = [escape(x) for x in (title, message, action, url, small)]
    html = _page(e[0], f"""<h1 style="margin:0 0 14px;font:400 26px/1.25 Georgia,'Times New Roman',serif;color:#F1EFEA">{e[0]}</h1>
<p style="margin:0 0 26px;font:400 15px/1.6 Arial,Helvetica,sans-serif;color:#bdbbb6">{e[1]}</p>
<p style="margin:0 0 26px"><a href="{e[3]}" style="display:inline-block;padding:13px 24px;background:#F0A285;border-radius:10px;font:600 15px/1 Arial,Helvetica,sans-serif;color:#17181A;text-decoration:none">{e[2]}</a></p>
<p style="margin:0;font:400 13px/1.6 Arial,Helvetica,sans-serif;color:#8f8d89">{e[4]}</p>
""")
    return f"{message}\n\n{action}: {url}\n\n{small}", html
