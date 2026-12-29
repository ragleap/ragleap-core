"""docs/court-geometry.md says what core/court/geometry.py does: functions, error codes, limits, the model of the Earth, notes."""
import inspect
import pathlib
import re

from core.court import geometry as G

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-geometry.md").read_text()
SRC = inspect.getsource(G)
PUBLIC = sorted(n for n, f in inspect.getmembers(G, inspect.isfunction) if not n.startswith("_") and f.__module__ == G.__name__)
CODES = ["bad_point", "bad_polygon", "not_simple", "bad_direction", "bad_latitude", "bad_longitude", "bad_bearing", "bad_distance", "bad_seconds", "bad_speed"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["destination", "distance", "feasible_travel", "great_circle", "point_in_polygon", "polygon_area", "segments_intersect", "triangulate"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
    assert set(re.findall(r'_fail\("([a-z_]+)"', SRC)) == set(CODES)


def test_the_relations_and_verdicts_in_the_page_are_the_ones_in_the_code():
    for word in G.RELATIONS + ("inside", "outside", "boundary", "counterclockwise", "clockwise", "impossible", "possible", "unclear", "parallel", "same_line"):
        assert ("`%s`" % word) in DOC, word
        assert ('"%s"' % word) in SRC, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (G.MAX_POINTS, G.MAX_ABS, G.MAX_DISTANCE_M, G.MAX_ANGLE, G.PRECISION) == (500, 10 ** 12, 41_000_000, 10 ** 6, 70)
    assert str(G.EARTH_RADIUS_M) == "6371008.8" and str(G.MODEL_ERROR) == "1/200"
    assert ("At most 500 corners in a polygon, coordinates of at most 1000000000000 in size, a distance of at most 41000000 metres, a bearing of at most 1000000 degrees "
            "in size, a time of at most 1000000000 seconds and a speed of at most 1000000 metres per second. Trigonometry is computed with 70 digits.") in DOC
    for text in ("radius 6371008.8 metres", "up to half a percent", "from -90 to 90", "from -180 to 180", "clockwise from north", "70 digits of precision", "more than 12000 bits",
                 "At least 3 and at most 500 corners", "from -180 up to but not including 180"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC
    assert "a float is refused because it is not exact" in DOC
    assert "A speed limit is an assumption of the caller." in DOC
    assert "it says nothing about who was where" in DOC
    assert "It does not find a person, a place or a route" in DOC
    assert "Plane geometry (areas, crossings, containment, where lines meet) is exact: it is computed with fractions and nothing is rounded." in DOC


def test_the_travel_section_says_when_to_use_the_timeline_solver():
    section = DOC.split("\n## feasible_travel\n", 1)[1].split("\n## ", 1)[0]
    assert "(court-timelines.md#when-to-use-which-travel-check)" in section
    assert "it cannot name statements that conflict" in section
    assert "exact" not in section.lower()
    timelines = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-timelines.md").read_text()
    assert "## When to use which travel check" in timelines.splitlines()
    assert re.findall(r"\b(lied|liar|lying|guilty|innocent)\b", DOC.lower()) == []
