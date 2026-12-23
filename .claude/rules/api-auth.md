---
paths:
  - "services/api/src/api/auth.py"
  - "services/api/src/api/account.py"
  - "services/api/src/api/verification.py"
  - "services/api/src/api/mail.py"
  - "services/api/src/api/notify.py"
  - "services/api/src/api/access.py"
  - "services/api/src/api/main.py"
---
# API: Accounts, email and env
- Email verification (`verification.py`, `mail.py`, migration 0010): password `register` answers 202 `{verify, email}` and emails a 6-digit code (10 min, 5 tries, 60 s resend); `POST /auth/verify {email, code}` logs in and claims invites, `POST /auth/resend` always 204; login of an unverified account re-sends and answers 403 `email_not_verified`. On unless `REQUIRE_EMAIL_VERIFICATION=0` (instant login, used by tests/e2e); without `SMTP_HOST` the code is logged. An unverified password account may be re-registered only after its code expired (a live code blocks it, same 202). Startup refuses without `SESSION_SECRET` when `ENV=production`, verification is on or an OAuth provider is configured. Existing users and OAuth users count as verified.
- Optional emails (`notify.py`, migration 0014): invitation, new comment (owner and earlier commenters), a job over 2 minutes that ended. Only with `SMTP_HOST` set and `users.notify_email` on (profile switch). An invitation carries no project or display name and is the same for registered and unknown addresses; a comment mail never carries the comment. Limits are in-process.
- Env: `SMTP_HOST/PORT/USER/PASSWORD/FROM/STARTTLS`, `REQUIRE_EMAIL_VERIFICATION`, `ODA_CONVERTER_PATH`, `GITHUB_CLIENT_ID/SECRET`, `GOOGLE_CLIENT_ID/SECRET` (provider off = 503), `WEB_BASE_URL`, `AUTH_COOKIE_SECURE`, `SESSION_SECRET`, `AUTH_RATE_LIMIT_PER_MIN`, `UPLOAD_RATE_LIMIT_PER_MIN` (30 per user), `MAX_USER_JOBS` (3), `TRUSTED_PROXY_HOPS` (proxies in front, default 0 = ignore X-Forwarded-For; prod behind a proxy must set it, else all clients share the proxy IP). `python -m api.cli sweep [--apply]` removes orphan files and expired rows (dry run by default).
- Known limits (accepted for beta): registering an existing address answers 409 (email enumeration) and the failed-login lock (`_check_login_lock`, per email+IP and per email) is counted in-process, so each worker counts separately; bake keys are not tied to a server hash of the GLB (editors are trusted).
