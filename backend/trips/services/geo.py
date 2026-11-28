"""
geo.py - small geometry helpers (no Django, no API calls)

A "path" everywhere in this project is a list of (lat, lon) tuples.
Distances are in miles because the whole assessment is in US units.
"""

import math
from bisect import bisect_right

EARTH_RADIUS_MILES = 3958.8


# ---------------------------------------------------------------------------
# Distances along a path
# ---------------------------------------------------------------------------
def haversine_miles(lat1, lon1, lat2, lon2):
    """Straight-line distance between two points on the globe, in miles."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_phi = p2 - p1
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def cumulative_miles(path):
    """
    For every point, how many miles from the start?
    path of N points -> list of N numbers, first one is 0.
    """
    cum = [0.0]
    for (lat1, lon1), (lat2, lon2) in zip(path, path[1:]):
        cum.append(cum[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    return cum


def point_at_mile(path, cum, target_mile):
    """
    The (lat, lon) that sits `target_mile` miles along the path.
    `cum` is the result of cumulative_miles(path) (passed in so we compute it once).
    """
    if target_mile <= 0:
        return path[0]
    if target_mile >= cum[-1]:
        return path[-1]

    # Binary search: find the segment (i -> i+1) that contains the target mile.
    i = bisect_right(cum, target_mile) - 1
    segment_length = cum[i + 1] - cum[i]
    if segment_length == 0:
        return path[i]

    # How far through that segment are we? 0.0 = start, 1.0 = end.
    t = (target_mile - cum[i]) / segment_length
    lat = path[i][0] + t * (path[i + 1][0] - path[i][0])
    lon = path[i][1] + t * (path[i + 1][1] - path[i][1])
    return (lat, lon)


def resample(path, step_miles):
    """Evenly spaced points along the path, one every `step_miles` (plus the end)."""
    cum = cumulative_miles(path)
    points = []
    mile = 0.0
    while mile < cum[-1]:
        points.append(point_at_mile(path, cum, mile))
        mile += step_miles
    points.append(path[-1])
    return points


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------
def checkpoint_miles(total_miles, interval_miles):
    """
    Mile markers where we sample weather: 0, interval, 2*interval ... and the
    destination. Example: 60 miles, every 25 -> [0, 25, 50, 60].
    """
    if total_miles <= 0:
        return [0.0]

    marks = []
    # I use k * interval (not "keep adding") so rounding errors can't pile up.
    for k in range(int(total_miles // interval_miles) + 1):
        mark = k * interval_miles
        if mark < total_miles:
            marks.append(float(mark))

    # Always finish at the destination. If the last mark is almost AT the
    # destination (< 1 mile), replace it instead of adding a near-duplicate.
    if len(marks) > 1 and total_miles - marks[-1] < 1.0:
        marks[-1] = total_miles
    else:
        marks.append(total_miles)
    return marks


def miles_covered(marks):
    """
    How many miles of road does each checkpoint "represent"?

    Each checkpoint covers half the gap to the previous one and half the gap
    to the next one. The first and last only cover one side. Added together
    they always equal the full trip length, so "Severe miles" is fair.
    """
    n = len(marks)
    covered = []
    for i in range(n):
        left = marks[i] - (marks[i] - marks[i - 1]) / 2 if i > 0 else marks[i]
        right = marks[i] + (marks[i + 1] - marks[i]) / 2 if i < n - 1 else marks[i]
        covered.append(right - left)
    return covered


# ---------------------------------------------------------------------------
# Comparing routes
# ---------------------------------------------------------------------------
def _cell(lat, lon, size):
    """Which square of a grid (size in degrees) is this point in?"""
    return (math.floor(lat / size), math.floor(lon / size))


def overlap_fraction(path_a, path_b, step_miles=1.0, cell_deg=0.03):
    """
    What share (0.0 - 1.0) of path_a runs along path_b?

    Trick: drop both paths onto a coarse grid (0.03 degrees is ~3 km). A point of
    A "overlaps" if its grid square, or a neighbouring one, contains a point of B.
    Much faster than measuring point-to-point distances.
    """
    a_points = resample(path_a, step_miles)
    b_cells = {_cell(lat, lon, cell_deg) for lat, lon in resample(path_b, step_miles)}

    shared = 0
    for lat, lon in a_points:
        row, col = _cell(lat, lon, cell_deg)
        if any((row + dr, col + dc) in b_cells for dr in (-1, 0, 1) for dc in (-1, 0, 1)):
            shared += 1
    return shared / len(a_points)


# ---------------------------------------------------------------------------
# Making a detour (used when a routing API gives us too few different routes)
# ---------------------------------------------------------------------------
def bearing_degrees(lat1, lon1, lat2, lon2):
    """Compass direction from point 1 to point 2 (0 = north, 90 = east)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_lambda = math.radians(lon2 - lon1)
    y = math.sin(d_lambda) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(d_lambda)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def destination_point(lat, lon, bearing, miles):
    """Walk `miles` from (lat, lon) in compass direction `bearing`. Returns (lat, lon)."""
    d = miles / EARTH_RADIUS_MILES
    b = math.radians(bearing)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(
        math.sin(b) * math.sin(d) * math.cos(p1),
        math.cos(d) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), ((math.degrees(l2) + 540) % 360) - 180


# ---------------------------------------------------------------------------
# Keeping the map fast
# ---------------------------------------------------------------------------
def simplify_path(path, tolerance_deg=0.0004):
    """
    Ramer-Douglas-Peucker line simplification.

    A 1000-mile route can have 30,000 points - far more than the eye can see.
    This keeps only the points that matter for the shape. 0.0004 degrees is
    ~45 metres, which is invisible on a map but shrinks the data a lot.
    I wrote it with a stack instead of recursion so long routes can't hit
    Python's recursion limit.
    """
    n = len(path)
    if n < 3:
        return list(path)

    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]

    while stack:
        start, end = stack.pop()
        ax, ay = path[start][1], path[start][0]     # x = lon, y = lat
        bx, by = path[end][1], path[end][0]
        dx, dy = bx - ax, by - ay
        line_length = math.hypot(dx, dy)

        # Find the point furthest from the straight line start -> end.
        furthest_distance, furthest_index = 0.0, None
        for i in range(start + 1, end):
            px, py = path[i][1], path[i][0]
            if line_length == 0:
                distance = math.hypot(px - ax, py - ay)
            else:
                distance = abs(dy * px - dx * py + bx * ay - by * ax) / line_length
            if distance > furthest_distance:
                furthest_distance, furthest_index = distance, i

        # If it's far enough, it matters: keep it and check both halves again.
        if furthest_index is not None and furthest_distance > tolerance_deg:
            keep[furthest_index] = True
            stack.append((start, furthest_index))
            stack.append((furthest_index, end))

    return [point for point, kept in zip(path, keep) if kept]


def corridor_points(paths, spacing_miles=15.0, max_points=70):
    """
    Grid of points along ALL routes - these are where the heatmap samples weather.

    Points from different routes that are close together are merged. If we still
    have too many, I widen the spacing and try again, because every point costs
    a weather lookup.
    """
    spacing = spacing_miles
    while True:
        cell = spacing / 69.0          # ~69 miles per degree of latitude
        seen = set()
        points = []
        for path in paths:
            for lat, lon in resample(path, spacing):
                key = (round(lat / cell), round(lon / cell))
                if key not in seen:
                    seen.add(key)
                    points.append((round(lat, 4), round(lon, 4)))
        if len(points) <= max_points:
            return points
        spacing *= 1.25
