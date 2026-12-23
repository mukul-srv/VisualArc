#!/usr/bin/env python3
"""Daily error digest: groups the last 24 h of ERROR records in the API JSON log and mails them.

Env: LOG_FILE (required; rotated LOG_FILE.1.. are read too), DIGEST_TO (recipient),
SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD/SMTP_FROM/SMTP_STARTTLS (same as the API's mail.py).
Usage: error-digest.py [--dry-run] [--hours 24]   (cron: 0 7 * * *)
Stdlib only. Exit 0 with no mail when there were no errors.
"""

import argparse
import json
import os
import re
import smtplib
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

ID = re.compile(r"\b[0-9a-f]{8,}\b|\b\d+\b")


def group_key(message: str) -> str:
    """Route for 5xx records ('GET /x -> 500'), else the message with ids and numbers masked."""
    m = re.match(r"(\w+) (\S+) (?:-> (\d{3})|crashed)", message)
    if m:
        return f"{m[1]} {m[2]} -> {m[3] or 'crash'}"
    return ID.sub("#", message.splitlines()[0])[:160]


def collect(log_file: Path, since: datetime) -> Counter:
    counts: Counter = Counter()
    for f in [log_file, *(log_file.with_name(f"{log_file.name}.{i}") for i in range(1, 6))]:
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
                when = datetime.fromisoformat(r["time"])
            except (ValueError, KeyError, TypeError):
                continue  # not one of our records
            if r.get("level") in ("ERROR", "CRITICAL") and when >= since:
                counts[group_key(r.get("message", ""))] += 1
    return counts


def render(counts: Counter, hours: int) -> str:
    lines = [f"{sum(counts.values())} errors in {len(counts)} groups, last {hours} h:", ""]
    lines += [f"{n:>5}  {key}" for key, n in counts.most_common()]
    return "\n".join(lines)


def send(body: str) -> None:
    to, host = os.environ.get("DIGEST_TO"), os.environ.get("SMTP_HOST")
    if not (to and host):
        sys.exit("DIGEST_TO and SMTP_HOST must be set (or use --dry-run)")
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "Edifeye <no-reply@localhost>")
    msg["To"], msg["Subject"] = to, "Edifeye daily error digest"
    msg.set_content(body)
    port = int(os.environ.get("SMTP_PORT", "587"))
    with (smtplib.SMTP_SSL(host, port, timeout=15) if port == 465 else smtplib.SMTP(host, port, timeout=15)) as s:
        if port != 465 and os.environ.get("SMTP_STARTTLS", "1") != "0":
            s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)


def main(argv: list[str] | None = None) -> int:  # NOSONAR false positive: entry point returns the exit status; failures exit via sys.exit, so 0 is the only return value
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print the digest instead of mailing it")
    ap.add_argument("--hours", type=int, default=24)
    args = ap.parse_args(argv)
    if not os.environ.get("LOG_FILE"):
        sys.exit("LOG_FILE must be set")
    counts = collect(Path(os.environ["LOG_FILE"]), datetime.now(UTC) - timedelta(hours=args.hours))
    if not counts:
        if args.dry_run:
            print("no errors")
        return 0
    body = render(counts, args.hours)
    print(body) if args.dry_run else send(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
