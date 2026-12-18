import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location("error_digest", Path(__file__).parents[3] / "deploy" / "error-digest.py")
digest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(digest)


def rec(age_h, level, message):
    t = datetime.now(UTC) - timedelta(hours=age_h)
    return json.dumps({"time": t.isoformat(), "level": level, "message": message})


def test_digest_groups_recent_errors(tmp_path, monkeypatch, capsys):
    log = tmp_path / "api.log"
    log.write_text("\n".join([
        rec(1, "ERROR", "GET /projects -> 500"), rec(2, "ERROR", "GET /projects -> 500"),
        rec(1, "ERROR", "job 1234abcd failed: bad dxf"), rec(3, "ERROR", "job 99ffee00 failed: bad dxf"),
        rec(1, "INFO", "ignored"), rec(30, "ERROR", "too old"), "not json",
    ]))
    monkeypatch.setenv("LOG_FILE", str(log))
    assert digest.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "4 errors in 2 groups" in out
    assert "GET /projects -> 500" in out and "job # failed: bad dxf" in out
    assert "too old" not in out
