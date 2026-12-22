# Monitoring

- Liveness: `GET /health` (checks the DB); point an uptime monitor at it.
- Logs: JSON lines in `LOG_FILE` (rotating, 5 old files). Every 5xx and crash is an ERROR record with a `request_id` that matches the `X-Request-ID` response header.
- Daily digest: `deploy/error-digest.py` groups the last 24 h of ERROR records (5xx by route, job failures by message) and mails them. Silent when there are none.

```
0 7 * * * LOG_FILE=/data/logs/api.log DIGEST_TO=you@example.com SMTP_HOST=... python3 /app/deploy/error-digest.py
```

SMTP settings are the API's (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`). Check with `--dry-run` first. To trace one error, grep its `request_id` in the log.

## Retention sweep

`api sweep` is a dry run; `--apply` deletes orphan files, expired sessions and codes, purged projects, abandoned uploads (no model, over 30 days) and stale export cache files. Run it daily once a host exists (wrap in `ci-lock`-free cron, same user as the API so it sees `API_DATA_DIR`):

```
30 3 * * * cd /app/services/api && uv run api sweep --apply
```

Read the dry run once first; counts are logged as `sweep applied`.
