# AI court mathematics: geometry, trigonometry and place calculations

Status: **library only, nothing calls it yet** (issue #1976, part of the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/geometry.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Cases are full of "where" and "could it be": could a person be at both places, does a point lie inside a boundary, where do two sightings meet, how large is a plot. This module answers such questions with arithmetic that can be checked, and says how exact each answer is.

## Exact and approximate results

Plane geometry (areas, crossings, containment, where lines meet) is exact: it is computed with fractions and nothing is rounded. A square root or a trigonometric function cannot be exact: distances, bearings and great circles are computed with 70 digits of precision by series written in this module (no floats) and are said to be approximate in the result. Coordinates and numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Every exact number has an exact form and a decimal form with 12 places; a fraction with more than 12000 bits in its numerator or denominator is shown as `too large to show` with only its decimal.

## The model of the Earth

The Earth is treated as a sphere of radius 6371008.8 metres. The true distance over the surface can differ from the distance on the sphere by up to half a percent, and the travel check allows for that: it says `unclear` when the answer depends on it. Latitude is in degrees from -90 to 90 and longitude from -180 to 180. Bearings are degrees clockwise from north.

## What it does not do

It does arithmetic on the numbers it is given. A speed limit is an assumption of the caller. It does not find a person, a place or a route, it does not know about roads or flight paths (the route cannot be shorter than the great circle, and that is all it assumes), and it says nothing about who was where. Every result carries its assumptions.

## Functions

## segments_intersect

`segments_intersect(a, b, c, d)` says how the segments a-b and c-d meet: `none`, `touch` (they meet in exactly one point that is an end of at least one segment), `cross` (their insides cross in one point) or `overlap` (they share a stretch). Exact.

## polygon_area

`polygon_area(points)` is the exact area of a simple polygon by the shoelace formula, with its orientation (`counterclockwise` or `clockwise`). A polygon that crosses or touches itself, repeats a corner or doubles back is refused with `not_simple` and the reason, because its signed area does not mean an area. At least 3 and at most 500 corners.

## point_in_polygon

`point_in_polygon(point, polygon)` says whether a point is `inside`, `outside` or on the `boundary` of a polygon. Exact.

## triangulate

`triangulate(p1, d1, p2, d2)` is where the line through p1 with direction d1 meets the line through p2 with direction d2. Directions are vectors, not angles, so the answer is exact. `ahead_of_both` says whether the meeting point lies in the direction of both vectors, as it must for two sightings. Parallel lines give `parallel` or `same_line`.

## distance

`distance(p, q)` is the straight-line distance in the plane: the exact square and the distance (a square root, approximate).

## great_circle

`great_circle(lat1, lon1, lat2, lon2)` is the distance along the surface of the sphere in metres and the initial bearing from the first place to the second.

## destination

`destination(lat, lon, bearing_degrees, distance_m)` is the place reached by going that distance along that bearing. The longitude is always in the range from -180 up to but not including 180.

## feasible_travel

`feasible_travel(from_lat, from_lon, to_lat, to_lon, seconds, max_speed_mps)` asks whether someone could be at the first place and then at the second that many seconds later, if they cannot move faster than the given speed (a caller's assumption). The answer is `impossible` only when even the shortest possible distance is too far, `possible` only when even the longest possible distance can be covered, and `unclear` otherwise. It also returns the distance, the shortest and longest possible distances, the reach and the speed needed.

It checks one journey with one elapsed time. It takes no statements, so it cannot name statements that conflict. When the times are windows, durations or gaps, when other statements must hold as well, or when the order of the two events is not known, use the timeline solver: see [When to use which travel check](court-timelines.md#when-to-use-which-travel-check). The solver takes its shortest and longest distances from this function, and the tests in `tests/test_court_timelines.py` compare the two.

## Error codes

`bad_point`, `bad_polygon`, `not_simple`, `bad_direction`, `bad_latitude`, `bad_longitude`, `bad_bearing`, `bad_distance`, `bad_seconds` and `bad_speed`.

## Limits

At most 500 corners in a polygon, coordinates of at most 1000000000000 in size, a distance of at most 41000000 metres, a bearing of at most 1000000 degrees in size, a time of at most 1000000000 seconds and a speed of at most 1000000 metres per second. Trigonometry is computed with 70 digits.
