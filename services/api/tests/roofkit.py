"""Helpers shared by the roof tests (not tests themselves)."""

import numpy as np
import trimesh

SHEET = ("surface", "soffit", "fascia")  # one closed shell


def sheet(parts: dict) -> trimesh.Trimesh:
    """The sheet's three parts merged into one mesh (vertices welded, so watertightness is meaningful)."""
    m = trimesh.util.concatenate([parts[k] for k in SHEET])
    m.merge_vertices()
    return m


def z_at(mesh: trimesh.Trimesh, x: float, y: float, up: bool | None = None) -> float:
    """Height of the mesh surface above plan point (x, y) (highest hit; `up` limits to faces up/down)."""
    hits = []
    for tri, n in zip(mesh.triangles, mesh.face_normals, strict=True):
        if abs(n[2]) < 1e-9 or (up is not None and (n[2] > 0) != up):
            continue
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = tri
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        a = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / det
        b = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / det
        if min(a, b, 1 - a - b) >= -1e-9:
            hits.append(a * z0 + b * z1 + (1 - a - b) * z2)
    assert hits, f"nothing above ({x}, {y})"
    return max(hits)


def volume_of_overlap(a: trimesh.Trimesh, b: trimesh.Trimesh, n: int = 4000, seed: int = 0) -> float:
    """Monte-Carlo estimate (mm^3) of the volume two closed meshes share: points of `a`'s box tested
    against both (no ray engine needed: a point is inside when the +z ray crosses an odd number of faces)."""
    rng = np.random.default_rng(seed)
    lo, hi = np.maximum(a.bounds[0], b.bounds[0]), np.minimum(a.bounds[1], b.bounds[1])
    if np.any(hi <= lo):
        return 0.0
    pts = rng.uniform(lo, hi, size=(n, 3))
    return float(np.prod(hi - lo) * np.mean(_inside(a, pts) & _inside(b, pts)))


def _inside(mesh: trimesh.Trimesh, pts: np.ndarray) -> np.ndarray:
    tri = mesh.triangles
    out = np.zeros(len(pts), dtype=bool)
    for k, p in enumerate(pts):
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = tri[:, 0].T, tri[:, 1].T, tri[:, 2].T
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        ok = np.abs(det) > 1e-12
        det = np.where(ok, det, 1)
        a = ((y1 - y2) * (p[0] - x2) + (x2 - x1) * (p[1] - y2)) / det
        b = ((y2 - y0) * (p[0] - x2) + (x0 - x2) * (p[1] - y2)) / det
        c = 1 - a - b
        inside = ok & (a > 1e-9) & (b > 1e-9) & (c > 1e-9)  # strictly inside a face's projection
        z = a * z0 + b * z1 + c * z2
        out[k] = np.count_nonzero(inside & (z > p[2])) % 2 == 1
    return out
