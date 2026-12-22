"""R21: the split/draft path (resolve_scale) and the build path (read_dxf) share one units rule."""

import itertools

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import USER_UNITS, read_dxf, resolve_scale

BLOCKING = {"units_conflict", "units_missing", "units_unsupported"}


@pytest.mark.parametrize("header, user, override",
                         list(itertools.product([0, 1, 4, 5, 6, 21, 99], [None, *USER_UNITS], [False, True])))
def test_split_and_build_paths_agree(tmp_path, header, user, override):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = header
    doc.modelspace().add_line((0, 0), (10, 0), dxfattribs={"layer": "A-WALL"})
    p = tmp_path / "u.dxf"
    doc.saveas(p)
    codes = {i.code for i in read_dxf(p, 3000, ceiling_height=3000, user_units=user, units_override=override).issues}
    k = resolve_scale(ezdxf.readfile(p), user, override)
    assert (k is None) == bool(codes & BLOCKING)
    if k is not None:
        header = 0 if header in (21, 99) else header  # no unit that can be converted: the same as none
        assert ("units_overridden" in codes) == bool(header and user and USER_UNITS[user] != header and override)
        assert ("units_user_provided" in codes) == (not header)
