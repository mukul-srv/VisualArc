import json
import os
import pickle
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from api.engine import isolate
from api.engine.adapters.dxf.reader import InputError
from api.engine.adapters.ifc.reader import read_ifc, read_with_storeys
from api.engine.adapters.pdf.reader import convert_pdf, inspect_pdf, render_first_page
from api.engine.canonical.model import Project
from api.engine.exporters.ifc import build_ifc
from api.engine.isolate import isolated
from api.engine.settings import DEFAULTS
from api.uploads import _ifc_result, _issues, _pdf_info

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
PDF = FIXTURES / "input" / "fixture_plan.pdf"


class _Hostile:
    def __init__(self, marker):
        self.marker = str(marker)

    def __reduce__(self):
        return os.mkdir, (self.marker,)


def _child_writes(monkeypatch, files: dict[str, bytes]) -> None:
    """Stand in for the child process: it exits 0 after writing `files` into its temp dir."""
    def run(cmd, **_):
        for name, data in files.items():
            Path(cmd[-2], name).write_bytes(data)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(isolate, "_run", run)


def test_a_hostile_result_runs_no_code(monkeypatch, tmp_path):
    marker = tmp_path / "ran"
    payload = pickle.dumps(_Hostile(marker))
    for image, files in [(False, {"out": payload, "out.json": payload}),
                         (True, {"out.json": b'{"ok": null}', "out.png": payload})]:
        _child_writes(monkeypatch, files)
        with pytest.raises(InputError, match="could not be used"):
            isolated(len, b"", image=image)
    assert not marker.exists()


@pytest.mark.parametrize("out", [b"\x00garbage", b"5", b"[]", b"{}", b'{"kind": "other", "message": "x"}',
                                 b'{"ok": {"pages": 1}}', b"[" * 100_000],
                         ids=["bytes", "number", "list", "empty", "kind", "shape", "deep"])
def test_a_garbage_result_is_an_input_error(monkeypatch, out):
    _child_writes(monkeypatch, {"out.json": out})
    for decode in (_ifc_result, _issues, _pdf_info):
        with pytest.raises(InputError, match="could not be used"):
            isolated(len, b"", decode=decode)


def test_an_oversized_result_is_refused(monkeypatch):
    monkeypatch.setattr(isolate, "DEFAULTS",
                        replace(DEFAULTS, parser_result_max_bytes=20, underlay_max_side_px=4))
    _child_writes(monkeypatch, {"out.json": json.dumps({"ok": "x" * 20}).encode()})
    with pytest.raises(InputError, match="could not be used"):
        isolated(len, b"")
    _child_writes(monkeypatch, {"out.json": b'{"ok": null}', "out.png": bytes(65)})
    with pytest.raises(InputError) as e:
        isolated(len, b"", image=True)
    assert "over 64 bytes" in str(e.value.__cause__)


def _one_wall_ifc(path: Path) -> Path:
    """One wall and one opening: with more, two reads of the same IFC number the walls differently."""
    p = Project.model_validate_json((FIXTURES / "expected" / "fixture_openings.canonical.json").read_bytes())
    floor = p.buildings[0].floors[0]
    opening = floor.openings[0]
    wall = next(w for w in floor.walls if w.id == opening.wall_id)
    floor = floor.model_copy(update={"walls": [wall], "openings": [opening], "rooms": [], "junctions": []})
    one = p.model_copy(update={"buildings": [p.buildings[0].model_copy(update={"floors": [floor]})]})
    path.write_bytes(build_ifc([(one, (0, 0))])[0])
    return path


def test_each_parser_call_comes_back_as_it_left(tmp_path):
    ifc = _one_wall_ifc(tmp_path / "x.ifc")
    # issue sources are left out: read_ifc lists them in a different order on every read
    drop = {"issues": {"__all__": {"sources"}}}
    plain = lambda p: p.model_dump(exclude=drop)
    assert plain(isolated(read_ifc, ifc, decode=Project.model_validate)) == plain(read_ifc(ifc))
    project, storeys = isolated(read_with_storeys, ifc, decode=_ifc_result)
    want, want_storeys = read_with_storeys(ifc)
    assert (plain(project), storeys) == (plain(want), want_storeys)
    assert isolated(inspect_pdf, PDF, decode=_pdf_info) == json.loads(json.dumps(inspect_pdf(PDF)))
    assert (isolated(convert_pdf, PDF, tmp_path / "a.dxf", 1, 10.0, decode=_issues)
            == convert_pdf(PDF, tmp_path / "b.dxf", 1, 10.0))
    assert (tmp_path / "a.dxf").is_file()
    data = PDF.read_bytes()
    got, want = isolated(render_first_page, data, DEFAULTS, image=True), render_first_page(data)
    assert (got.mode, got.size, got.tobytes()) == (want.mode, want.size, want.tobytes())


def test_the_child_returns_the_result_and_the_input_error():
    assert isolated(len, b"abc") == 3
    with pytest.raises(RuntimeError, match="ValueError"):
        isolated(int, "x")


def test_a_parser_over_the_time_limit_is_killed():
    start = time.monotonic()
    with pytest.raises(InputError, match="longer than 2 s"):
        isolated(time.sleep, 60, timeout=2)
    assert time.monotonic() - start < 30


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS has only the time limit")
def test_a_parser_over_the_memory_limit_is_stopped():
    with pytest.raises(InputError, match="too much memory"):
        isolated(bytearray, 2 * 1024**3, memory=1024**3)


def test_a_result_that_is_not_a_regular_file_is_never_opened(tmp_path):
    with pytest.raises(ValueError, match="regular file"):  # a FIFO or symlink takes the same path
        isolate._read_capped(tmp_path, 10)


def test_the_child_pins_native_thread_pools():
    import os
    assert isolated(os.getenv, "OMP_NUM_THREADS") == "1"
