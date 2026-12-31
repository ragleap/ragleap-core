"""Synthetic artifact geometry; no file or network access."""
import unittest

from core.court.locators import normalize_bounds, validate_locator


class LocatorTests(unittest.TestCase):
    def test_bounds_normalize_to_bounded_json_values(self):
        self.assertEqual(normalize_bounds({
            "kind": "disk_image", "members": frozenset({"b.txt", "a.txt"})
        }), {"ok": True, "bounds": {"kind": "disk_image", "members": ["a.txt", "b.txt"]}})
        self.assertEqual(normalize_bounds({"kind": "pdf", "lines_per_page": [2, 4]}),
                         {"ok": True, "bounds": {"kind": "pdf", "lines_per_page": [2, 4]}})
        for bounds in (
            {"kind": "pdf", "lines_per_page": [1, True]},
            {"kind": "pdf", "lines_per_page": [1], "extra": 1},
            {"kind": "disk_image", "members": ["../outside"]},
            {"kind": "image", "width": 2**53, "height": 10},
        ):
            with self.subTest(bounds=bounds):
                self.assertEqual(normalize_bounds(bounds), {"ok": False, "error": "bad_locator_bounds"})

    def test_normalized_disk_image_bounds_validate_as_json_arrays(self):
        normalized = normalize_bounds({"kind": "disk_image", "members": ["docs/report.txt"]})["bounds"]
        self.assertEqual(validate_locator({"kind": "disk_image", "path": "docs/report.txt"}, normalized),
                         {"ok": True, "locator": {"kind": "disk_image", "path": "docs/report.txt"}})

    def test_inclusive_extent_and_one_based_indices(self):
        examples = (
            (dict(kind="video", start_ms=0, end_ms=7), dict(kind="video", duration_ms=7)),
            (dict(kind="audio", start_ms=2, end_ms=7), dict(kind="audio", duration_ms=7)),
            (dict(kind="image", x=1, y=2, w=3, h=4), dict(kind="image", width=4, height=6)),
            (dict(kind="pdf", page=2, line=3), dict(kind="pdf", lines_per_page=[1, 3])),
            (dict(kind="table", row=2, column=1), dict(kind="table", columns_per_row=[4, 1])),
            (dict(kind="disk_image", path="doc/file.txt"), dict(kind="disk_image", members=frozenset({"doc/file.txt"}))),
        )
        for locator, bounds in examples:
            with self.subTest(kind=locator["kind"]):
                result = validate_locator(locator, bounds)
                self.assertEqual(result, {"ok": True, "locator": locator})
                self.assertIsNot(result["locator"], locator)

    def test_nonexistent_positions(self):
        examples = (
            (dict(kind="audio", start_ms=0, end_ms=8), dict(kind="audio", duration_ms=7)),
            (dict(kind="image", x=1, y=2, w=4, h=4), dict(kind="image", width=4, height=6)),
            (dict(kind="image", x=1, y=2, w=3, h=5), dict(kind="image", width=4, height=6)),
            (dict(kind="pdf", page=3, line=1), dict(kind="pdf", lines_per_page=[1, 3])),
            (dict(kind="pdf", page=1, line=2), dict(kind="pdf", lines_per_page=[1, 3])),
            (dict(kind="table", row=2, column=2), dict(kind="table", columns_per_row=[4, 1])),
            (dict(kind="disk_image", path="other.txt"), dict(kind="disk_image", members=frozenset({"doc/file.txt"}))),
        )
        for locator, bounds in examples:
            with self.subTest(locator=locator):
                self.assertEqual(validate_locator(locator, bounds)["error"], "locator_out_of_bounds")

    def test_invalid_positions(self):
        examples = (
            dict(kind="video", start_ms=False, end_ms=7),
            dict(kind="video", start_ms=7, end_ms=7),
            dict(kind="video", start_ms=0, end_ms=2**53),
            dict(kind="image", x=0, y=0, w=0, h=4),
            dict(kind="pdf", page=0, line=1),
            dict(kind="table", row=1, column=0),
            dict(kind="disk_image", path="../file.txt"),
            dict(kind="disk_image", path="/file.txt"),
            dict(kind="disk_image", path="a\\b"),
            dict(kind="disk_image", path="a//b"),
            dict(kind="disk_image", path="a", foo="ignored"),
        )
        for locator in examples:
            with self.subTest(locator=locator):
                self.assertEqual(validate_locator(locator, {})["error"], "bad_locator")

    def test_unknown_geometry_fails_closed(self):
        loc = dict(kind="pdf", page=1, line=1)
        for bounds in (None, {}, dict(kind="table"), dict(kind="pdf"), dict(kind="pdf", lines_per_page=[True])):
            with self.subTest(bounds=bounds):
                self.assertEqual(validate_locator(loc, bounds)["error"], "locator_bounds_unavailable")


def test_a_text_line_must_exist():
    check = validate_locator
    bounds = {"kind": "text", "lines": 3}
    assert check({"kind": "text", "line": 3}, bounds) == {"ok": True, "locator": {"kind": "text", "line": 3}}
    assert check({"kind": "text", "line": 4}, bounds)["ok"] is False
    for bad in (0, -1, True, "1", 1.0):
        assert check({"kind": "text", "line": bad}, bounds) == {"ok": False, "error": "bad_locator"}
    assert check({"kind": "text", "line": 1}, {"kind": "text"}) == {"ok": False, "error": "locator_bounds_unavailable"}
