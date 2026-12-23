"""One union for the whole engine: it must not fail on edges that miss each other by rounding."""

from shapely import GEOSException, union_all

from api.engine.settings import DEFAULTS


def unary_union(shapes):
    """The union; edges of a turned plan that miss each other by rounding can defeat the exact one, so then on a 1 um grid."""
    shapes = list(shapes)
    try:
        return union_all(shapes)
    except GEOSException:
        return union_all(shapes, grid_size=DEFAULTS.role_face_tolerance_mm / 1000)
