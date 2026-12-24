"""How a roof's covering is laid: level courses that climb each slope at true size, whatever way the slope faces."""

import numpy as np
import pytest
from test_check_drawing import _draw, read  # noqa: F401 - `read` is a fixture

from api.engine.exporters.glb import build_scene


def _faces(mesh):
    return mesh.triangles, np.asarray(mesh.visual.uv).reshape(-1, 3, 2)


@pytest.mark.parametrize("roof", ["gable", "hip"])
def test_courses_run_level_and_keep_their_size(read, roof):  # noqa: F811
    mesh = build_scene(read(_draw(), params={"roof_type": roof})).geometry["roof-001"]
    p, uv = _faces(mesh)
    # true size: every edge is as long in the texture as on the roof
    for a, b in ((0, 1), (1, 2), (2, 0)):
        np.testing.assert_allclose(np.linalg.norm(uv[:, a] - uv[:, b], axis=1), np.linalg.norm(p[:, a] - p[:, b], axis=1), atol=1e-3)
    # level courses: the same height has the same place in the texture, on every slope, counted up from the eaves
    rise = p[:, :, 1] - p[:, :, 1].min()
    sine = np.sqrt(1 - mesh.face_normals[:, 1] ** 2)[:, None]
    np.testing.assert_allclose(-uv[:, :, 1] * sine, rise, atol=1e-3)


def test_ridge_tiles_run_along_the_ridge(read):  # noqa: F811
    mesh = build_scene(read(_draw(), params={"roof_type": "gable"})).geometry["roof-001-ridge"]
    p, uv = _faces(mesh)
    long = np.ptp(p[:, :, 0], axis=1) > 1
    assert long.any()  # the ridge of the 8 x 5 m plan runs along x
    np.testing.assert_allclose(np.ptp(uv[long][:, :, 0], axis=1), np.ptp(p[long][:, :, 0], axis=1), atol=0.02)
