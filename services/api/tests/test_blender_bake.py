import os
import shutil
import subprocess
from pathlib import Path

import pytest

from api import bakes

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "expected" / "fixture_b.canonical.json"


@pytest.mark.skipif(not os.environ.get("BAKE_BLENDER"), reason="opt-in: set BAKE_BLENDER to Blender or a Python with bpy")
def test_blender_bake_runs_on_fixture_b(tmp_path, monkeypatch):
    # real Blender run on the B fixture at low cost; catches Blender or bpy API breaks the stubbed tests cannot see
    monkeypatch.setenv("BAKE_RESOLUTION", "64")
    monkeypatch.setenv("BAKE_SAMPLES", "4")
    work = tmp_path / "work"
    work.mkdir()
    shutil.copyfile(FIXTURE, work / "canonical.json")
    run = subprocess.run(bakes.command(os.environ["BAKE_BLENDER"], work), capture_output=True, text=True, timeout=900, check=False)
    assert run.returncode == 0, run.stderr[-2000:]
    out = work / "out"
    for name in ("model.glb", "day.webp", "eve.webp", "bake.json"):
        assert (out / name).stat().st_size > 0
