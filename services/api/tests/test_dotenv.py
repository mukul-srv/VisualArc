import sys
from pathlib import Path

from api.main import _load_dotenv


def test_skip_dotenv_flag_is_a_noop(monkeypatch):
    monkeypatch.delitem(sys.modules, "pytest")  # the pytest check alone must not be what skips
    monkeypatch.setenv("API_SKIP_DOTENV", "1")
    monkeypatch.setattr(Path, "is_file", lambda self: True)

    def boom(self, *a, **k):
        raise AssertionError(".env was read")

    monkeypatch.setattr(Path, "read_text", boom)
    _load_dotenv()
