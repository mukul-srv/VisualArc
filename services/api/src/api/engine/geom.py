"""Two plan-geometry tests several modules share."""


def axis_of(a, b, tol: float) -> int | None:
    """0 if a->b runs along x, 1 if along y (the other offset within `tol`), None if skewed or shorter than `tol`."""
    dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
    if dy <= tol < dx:
        return 0
    if dx <= tol < dy:
        return 1
    return None


def inside(rect, p, tol: float) -> bool:
    """Whether point `p` is in `rect` (x0, y0, x1, y1), widened by `tol`."""
    return rect[0] - tol <= p[0] <= rect[2] + tol and rect[1] - tol <= p[1] <= rect[3] + tol
