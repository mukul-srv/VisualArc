import time

import pytest

from api.engine.adapters.dxf.reader import InputError
from api.engine.isolate import isolated


def test_the_child_returns_the_result_and_the_input_error():
    assert isolated(len, b"abc") == 3
    with pytest.raises(RuntimeError, match="ValueError"):
        isolated(int, "x")


def test_a_parser_over_the_time_limit_is_killed():
    start = time.monotonic()
    with pytest.raises(InputError, match="longer than 2 s"):
        isolated(time.sleep, 60, timeout=2)
    assert time.monotonic() - start < 30


@pytest.mark.skipif(__import__("sys").platform == "darwin", reason="macOS has only the time limit")
def test_a_parser_over_the_memory_limit_is_stopped():
    with pytest.raises(InputError, match="too much memory"):
        isolated(bytearray, 2 * 1024**3, memory=1024**3)
