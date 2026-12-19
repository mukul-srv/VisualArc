# Monitoring

- Liveness: `GET /health` (checks the DB); point an uptime monitor at it.
- Logs: JSON lines in `LOG_FILE` (rotating, 5 old files). Every 5xx and crash is an ERROR record with a `request_id` that matches the `X-Request-ID` response header.
- Daily digest: `deploy/error-digest.py` groups the last 24 h of ERROR records (5xx by route, job failures by message) and mails them. Silent when there are none.

```
0 7 * * * LOG_FILE=/data/logs/api.log DIGEST_TO=you@example.com SMTP_HOST=... python3 /app/deploy/error-digest.py
```

SMTP settings are the API's (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`). Check with `--dry-run` first. To trace one error, grep its `request_id` in the log.
