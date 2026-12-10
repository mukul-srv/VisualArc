"""Where the bake puts its room lamps. Plain Python (no bpy), so it is tested without Blender."""

import math

CELL_M = 3.5  # one lamp lights about this much floor in each direction
MAX_CELLS = 4  # per direction: a huge room must not blow up the bake time


def lamp_height(ceiling_mm: float | None, elevation_m: float) -> float:
    """World height (m) of the room's ceiling, which the lamps hang just under: the floor's own ceiling height,
    or 2.7 m above its elevation when the model has none."""
    return elevation_m + (ceiling_mm / 1000 if ceiling_mm else 2.7)


def grid_spots(polygon):
    """Lamp positions for a room too big for one lamp: the cell centres of a grid over its bounds that lie
    on its floor (even-odd, so a wall slit through the outline counts as outside). Empty for a small room.

    A room outline can reach past a full-height wall (two spaces under one label), where a single lamp
    leaves one side black.
    shortcut: an arm narrower than half a cell can fall between centres; split by walls if that shows.
    """
    xs, ys = [x for x, _ in polygon], [y for _, y in polygon]
    nx, ny = (min(MAX_CELLS, max(1, math.ceil((max(v) - min(v)) / CELL_M))) for v in (xs, ys))
    if nx * ny == 1:
        return []
    edges = list(zip(polygon, polygon[1:] + polygon[:1]))
    spots = []
    for i in range(nx):
        for j in range(ny):
            x = min(xs) + (i + 0.5) * (max(xs) - min(xs)) / nx
            y = min(ys) + (j + 0.5) * (max(ys) - min(ys)) / ny
            if sum((y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0
                   for (x0, y0), (x1, y1) in edges) % 2:
                spots.append((x, y))
    return spots
