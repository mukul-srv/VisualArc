"""One floor of a project as a 1200 x 630 picture for link previews: the model from above, roof off."""

import io
import math

import numpy as np
from PIL import Image, ImageDraw

from api.engine.canonical.model import Project
from api.engine.exporters.glb import build_scene

SIZE, SCALE, MARGIN = (1200, 630), 2, 48  # drawn at SCALE, then reduced: smooth edges
BACKGROUND = "#17181A"
FLOOR, WALL, OPENING = (92, 80, 70), (241, 239, 234), (240, 162, 133)  # the app's graphite theme
FLAT = {"slab", "floor_boundary"}
HIDDEN = {"ceiling", "roof", "roof_part", "facade_part"}
AZIMUTH, TILT = math.radians(32), math.radians(52)


def build_poster(floors: list[tuple[Project, tuple[float, float]]]) -> bytes:
    """PNG of the floor with the most walls (a basement or an attic says little about the home)."""
    project = max((p for p, _ in floors), key=lambda p: sum(len(f.walls) for b in p.buildings for f in b.floors))
    sin_a, cos_a, sin_t, cos_t = math.sin(AZIMUTH), math.cos(AZIMUTH), math.sin(TILT), math.cos(TILT)
    # rows: right, up, towards the camera (glTF axes: Y up, metres)
    view = np.array([[cos_a, 0, -sin_a], [-sin_a * sin_t, cos_t, -cos_a * sin_t], [sin_a * cos_t, sin_t, cos_a * cos_t]])
    light = np.array([0.35, 0.85, 0.4]) / np.linalg.norm([0.35, 0.85, 0.4])
    triangles, colours, layers = [], [], []
    for mesh in build_scene(project).geometry.values():
        kind = mesh.metadata.get("type")
        if kind in HIDDEN or not len(mesh.faces):
            continue
        seen = mesh.face_normals @ view[2] > 1e-6
        base = np.array(FLOOR if kind in FLAT else OPENING if kind == "opening_part" else WALL)
        shade = 0.5 + 0.5 * np.clip(mesh.face_normals[seen] @ light, 0, 1)
        triangles.append(mesh.triangles[seen] @ view.T)
        colours.append((base * shade[:, None]).astype(int))
        layers.append(np.full(seen.sum(), kind not in FLAT))
    image = Image.new("RGB", (SIZE[0] * SCALE, SIZE[1] * SCALE), BACKGROUND)
    if triangles:
        tri, col, layer = np.concatenate(triangles), np.concatenate(colours), np.concatenate(layers)
        low, high = tri[..., :2].min((0, 1)), tri[..., :2].max((0, 1))
        room = np.array(image.size) - 2 * MARGIN * SCALE
        k = float((room / np.maximum(high - low, 1e-6)).min())
        xy = (tri[..., :2] - (low + high) / 2) * [k, -k] + np.array(image.size) / 2
        draw = ImageDraw.Draw(image)
        # shortcut: triangles are painted back to front, no depth buffer; long crossing pieces can overlap wrongly
        for i in np.lexsort((tri[..., 2].mean(1), layer)):
            draw.polygon([tuple(p) for p in xy[i]], fill=tuple(int(c) for c in col[i]))
    out = io.BytesIO()
    image.resize(SIZE, Image.Resampling.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()
